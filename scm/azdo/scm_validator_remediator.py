#!/usr/bin/env python3
"""
SCM Validator Remediator — AzDO

Descubre los fallos del stage "Validador" (o "Validator") de un pipeline CD
leyendo los logs del último run del stage (tasks del deployStep más reciente;
si está limpio, retrocede a intentos fallidos anteriores), clasifica cada
fallo por firma conocida y genera templates de corrección en outcome/:

  - pipe_cd_validator_fix_<defId>_<ts>.yaml  → definición del pipeline
      update.variables  (action rules, motor opción 41 pipeline_updater)
      update.tasks      (inputs de tasks, p.ej. inputs.secureFile)
      update.variable_groups (vincular/desvincular grupos)

  - release_validator_fix_<relId>_<ts>.yaml  → instancia del release
      update.global_vars / env_vars / tasks / variable_groups
      (motor opción 42 pipeline_cd_update_release)

Tras aplicar al release puede dispararse el redeploy del stage (--redeploy).

Firmas soportadas (log del stage 'Validador'):
  - "Input required: secureFile"        → VAL_SECUREFILE → update.tasks
                                          inputs.secureFile (def + release)
  - "Input required: <x>"               → VAL_TASK_INPUT → manual
  - "VALIDADOR_REPO_URL no configurado" → VAL_REPO_URL   → vincular VG que la
                                          provee (p.ej. credenciales_validador)
  - "PAT_REPO no configurado"           → VAL_PAT_REPO   → idem
  - "Fallo al clonar"/fatal: git        → VAL_REPO_CLONE → manual
  - "Variable requerida vacía o nula"   → VAL_MISSING_VAR→ variable (pendiente/
                                          valor) o vincular el VG que la provee
  - "Imagen NO existe en Harbor/AR/GCR" → VAL_IMAGE      → manual
  - "deployments.apps ... not found"    → VAL_DEPLOY     → manual
  - "No se encontró Release rollback"   → VAL_ROLLBACK   → manual
  - "Credenciales GIT vencidas"         → VAL_GIT_CREDS  → manual
  - "No se encontraron commits"         → VAL_PROPS      → manual
  - "Aún existen cuentas autenticadas"  → VAL_GCLOUD     → manual
  - "Falta comando requerido"           → VAL_CMD        → manual
  - configmap no encontrado             → VAL_CONFIGMAP  → manual
  - ##vso[task.logissue type=error]     → (mismo pipeline de clasificación)
  - otras ##[error] no reconocidas      → VAL_GENERIC    → manual

Uso:
    python scm_validator_remediator.py --interactive
    python scm_validator_remediator.py --definition-id 3147 --dry-run
    python scm_validator_remediator.py --definition-id 3147 --apply
    python scm_validator_remediator.py --definition-id 3147 --apply --target both
    python scm_validator_remediator.py --definition-id 3147 --apply \
        --target release --release-id 64546 --redeploy
    python scm_validator_remediator.py --definition-id 3147 \
        --secure-file "ar-sa-csc(CSC)-prod-001.json"
    python scm_validator_remediator.py --definition-id 3147 --vg 904
    python scm_validator_remediator.py --definition-id 3147 --set region=us-central1
"""

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

from rich import box
from rich.panel import Panel
from rich.table import Table

BASE_DIR = Path(__file__).resolve().parent          # scm/azdo
SCM_ROOT = BASE_DIR.parent                          # scm/
REPO_ROOT = SCM_ROOT.parent                         # repo raíz

try:
    import scm_inspection_remediator as _ir          # ejecución como script
except ImportError:                                  # import como paquete
    from scm.azdo import scm_inspection_remediator as _ir

console = _ir.console
ICON_SECRET = _ir.ICON_SECRET
ICON_WARN = _ir.ICON_WARN
ICON_OK = _ir.ICON_OK
ICON_DOC = _ir.ICON_DOC
ICON_RUN = _ir.ICON_RUN
SEV_STYLE = _ir.SEV_STYLE
AzdoClient = _ir.AzdoClient
get_azdo_params = _ir.get_azdo_params
resolve_outcome_dir = _ir.resolve_outcome_dir
_rich_input = _ir._rich_input

__version__ = "1.0.1"
__author__ = "Harold Adrian"

DEFAULT_STAGE = "Validador"
STAGE_ALIASES = ("Validador", "Validator")
DEFAULT_PENDING_VALUE = _ir.DEFAULT_PENDING_VALUE

# Variable groups conocidos del stage Validador (fallback cuando la API no
# permite listar): nombre preferido primero.
KNOWN_VG_NAMES = ("credenciales_validador", "Validador")
# Variables que consume el script unificado del Validador y viven en VGs
VALIDATOR_VG_VARS = ("VALIDADOR_REPO_URL", "PAT_REPO", "PATS", "API_VERSION")


# ---------------------------------------------------------------------------
# Parser de logs del stage Validador
# ---------------------------------------------------------------------------

_LOG_TS = _ir._LOG_TS
_LOG_LINE = re.compile(r"^##\[(warning|error)\](.*)$")
_VSO_LINE = re.compile(
    r"##vso\[task\.logissue type=(warning|error);?\](.*)$")
_TAREA = re.compile(r"---\s*TAREA\s+(\d+):\s*(.*?)\s*---")
_FATAL = re.compile(r"^(ERROR:|fatal:|Error from server)", re.I)


def _cls(rule, sev, variable="", detail=""):
    return {"rule": rule, "severity": sev,
            "variable": variable, "detail": detail}


def classify_line(body: str):
    """Clasifica una línea de error/warning del log del Validador.
    Retorna dict {rule, severity, variable, detail} o None."""
    b = body.strip()
    if not b:
        return None
    m = re.search(r"Input required:\s*secureFile", b, re.I)
    if m:
        return _cls("VAL_SECUREFILE", "CRITICAL", "secureFile",
                    "Download secure file sin 'secureFile' configurado")
    m = re.search(r"Input required:\s*(\w+)", b, re.I)
    if m:
        return _cls("VAL_TASK_INPUT", "HIGH", m.group(1),
                    f"Task sin input requerido: {m.group(1)}")
    if re.search(r"VALIDADOR_REPO_URL|VALIDOR_REPO_URL", b, re.I):
        return _cls("VAL_REPO_URL", "HIGH", "VALIDADOR_REPO_URL",
                    "Repo del validador sin configurar")
    if re.search(r"PAT_REPO", b, re.I):
        return _cls("VAL_PAT_REPO", "HIGH", "PAT_REPO",
                    "PAT del repo del validador sin configurar")
    if re.search(r"Fallo al clonar|Ambos m.todos fallaron", b, re.I):
        return _cls("VAL_REPO_CLONE", "HIGH", "",
                    "No se pudo clonar VALIDADOR_REPO_URL (revisar "
                    "PAT_REPO/URL en el variable group)")
    if re.search(r"fatal:\s", b, re.I):
        if re.search(r"already exists and is not an empty directory",
                     b, re.I):
            return None  # checkout previo — el script continúa
        if re.search(r"Authentication|not found|could not read|"
                     r"unable to access|does not appear|Repository",
                     b, re.I):
            return _cls("VAL_REPO_CLONE", "HIGH", "",
                        "git fatal: " + b[:140])
        return _cls("VAL_GENERIC", "LOW", "", b[:200])
    m = re.search(r"Variables? requeridas? (?:vac[ií]as? o nulas?|"
                  r"faltantes?):\s*(.+)", b, re.I)
    if m:
        return _cls("VAL_MISSING_VAR", "HIGH", m.group(1),
                    "Variables requeridas por el validador sin valor")
    m = re.search(r"Imagen NO existe en ([^:]+):\s*(\S+)", b, re.I)
    if m:
        return _cls("VAL_IMAGE", "HIGH", m.group(2).strip(),
                    f"Imagen inexistente en {m.group(1).strip()}")
    m = re.search(r"Dominio no soportado:\s*(\S+)", b, re.I)
    if m:
        return _cls("VAL_IMAGE", "HIGH", m.group(1),
                    "Registro de imagen no soportado")
    m = re.search(r'deployments\.apps "([^"]+)" not found', b, re.I)
    if m:
        return _cls("VAL_DEPLOY", "HIGH", m.group(1),
                    "Deployment inexistente en el cluster (revisar "
                    "artifact.name / artifact.nameSpace)")
    if re.search(r"Error from server", b, re.I):
        return _cls("VAL_K8S", "HIGH", "", b[:160])
    m = re.search(r'configmaps? "([^"]+)" not found|'
                  r"Error obteniendo ConfigMap", b, re.I)
    if m:
        return _cls("VAL_CONFIGMAP", "HIGH",
                    (m.group(1) or "") if m.group(1) else "",
                    "ConfigMap no encontrado en el namespace")
    m = re.search(r"No se encontr. Release rollback para tag\s*(\S*)",
                  b, re.I)
    if m:
        return _cls("VAL_ROLLBACK", "HIGH", m.group(1),
                    "Sin release de rollback para el tag actual")
    if re.search(r"Credenciales GIT vencidas", b, re.I):
        return _cls("VAL_GIT_CREDS", "HIGH", "",
                    "El variable group 'Git' se modificó después del "
                    "release de rollback — rotar credenciales o "
                    "recrear el release de rollback")
    m = re.search(r"No se encontraron commits para (\S+)(?:\s+en rama\s+(\S+))?",
                  b, re.I)
    if m:
        return _cls("VAL_PROPS", "MEDIUM",
                    m.group(1), f"Sin commits en repo properties"
                                + (f" (rama {m.group(2)})" if m.group(2) else ""))
    if re.search(r"No se encontr. coincidencia exacta", b, re.I):
        return _cls("VAL_PROPS", "MEDIUM", "",
                    "ConfigMap en K8s no coincide con ningún commit "
                    "reciente del repo properties")
    if re.search(r"existen cuentas autenticadas|revoke", b, re.I):
        return _cls("VAL_GCLOUD", "MEDIUM", "",
                    "gcloud auth revoke incompleto (cuentas activas "
                    "tras el revoke)")
    m = re.search(r"Falta comando requerido:\s*(\S+)", b, re.I)
    if m:
        return _cls("VAL_CMD", "MEDIUM", m.group(1),
                    "Herramienta faltante en el agente")
    m = re.search(r"Error al actualizar variable '([^']+)'", b, re.I)
    if m:
        return _cls("VAL_API", "MEDIUM", m.group(1),
                    "La API rechazó la actualización de la variable "
                    "(¿variable 'settable at release time'?)")
    m = re.search(r"The process '([^']+)' failed with exit code (\d+)",
                  b, re.I)
    if m:
        return _cls("VAL_TASK_FAILED", "MEDIUM", "",
                    f"{m.group(1)} exit code {m.group(2)}")
    m = re.search(r"Bash exited with code '(\d+)'", b, re.I)
    if m:
        return _cls("VAL_TASK_FAILED", "MEDIUM", "",
                    f"script terminó con exit code {m.group(1)}")
    return _cls("VAL_GENERIC", "MEDIUM", "", b[:200])


def parse_validator_log(text: str, task_name: str,
                        attempt: int = None) -> list:
    """Convierte un task log del stage Validador en violaciones.

    Reconoce tres fuentes de error:
      - ##[error]/##[warning]      (infraestructura del task / agente)
      - ##vso[task.logissue type=error;]  (errores emitidos por dist/main)
      - líneas planas 'ERROR:'/'fatal:'   (echo del script unificado)
    """
    violations = []
    tarea = ""
    for raw in text.split("\n"):
        line = _LOG_TS.sub("", raw.rstrip("\r"))
        mt = _TAREA.search(line)
        if mt:
            tarea = f"TAREA {mt.group(1)}: {mt.group(2)}"
            continue
        sev_tag, body = None, None
        m = _LOG_LINE.match(line)
        if m:
            sev_tag, body = m.group(1), m.group(2)
        else:
            m = _VSO_LINE.search(line)
            if m:
                sev_tag, body = m.group(1), m.group(2)
            elif _FATAL.match(line.strip()):
                sev_tag, body = "error", line
        if sev_tag is None:
            continue
        v = classify_line(body)
        if not v:
            continue
        if sev_tag == "warning" and v["severity"] in ("CRITICAL", "HIGH"):
            v["severity"] = "MEDIUM"
        v["task"] = task_name
        v["tarea"] = tarea
        if attempt is not None:
            v["attempt"] = attempt
        violations.append(v)
    return violations


# ---------------------------------------------------------------------------
# Descubrimiento del stage + logs
# ---------------------------------------------------------------------------

_SKIP_STATUS = ("skipped", "pending", "notStarted")


def _env_tasks(env_json: dict, release_id: str, env_id,
               client: AzdoClient, attempt: int):
    """Itera (task_name, status, log_url) de un deployStep env."""
    for ph in env_json.get("releaseDeployPhases", []):
        for job in ph.get("deploymentJobs", []):
            for t in job.get("tasks", []):
                log_url = t.get("logUrl") or (
                    f"{client.base}/releases/{release_id}/environments/"
                    f"{env_id}/deployPhases/{ph.get('id')}/tasks/"
                    f"{t.get('id')}/logs?api-version=7.1")
                yield t, log_url


def _find_stage_env(definition: dict, stage_name: str):
    """Busca el env por nombre; si no existe y el nombre es el default,
    intenta con los aliases Validador/Validator."""
    envs = definition.get("environments", [])
    names = [stage_name] + [a for a in STAGE_ALIASES
                            if a.lower() != stage_name.lower()]
    for wanted in names:
        env = next((e for e in envs
                    if e.get("name", "").lower() == wanted.lower()), None)
        if env:
            return env
    return None


def discover(client: AzdoClient, definition_id: str, stage_name: str,
             release_id: str = "") -> dict:
    """Devuelve {definition, release, env, violations, attempts_scanned}.

    Escanea los tasks del último deployStep; si no produce violaciones de
    severidad CRITICAL/HIGH, retrocede a intentos anteriores fallidos."""
    definition = client.get(f"{client.base}/definitions/{definition_id}",
                            params={"api-version": "7.1"})
    stage_env = _find_stage_env(definition, stage_name)
    if not stage_env:
        stages = ", ".join(e.get("name", "?")
                           for e in definition.get("environments", []))
        sys.exit(f"ERROR: el pipeline no tiene stage '{stage_name}' "
                 f"(ni alias {STAGE_ALIASES}). Stages: {stages}")
    stage_name = stage_env.get("name", stage_name)

    if not release_id:
        deployments = client.get(
            f"{client.base}/deployments",
            params={"api-version": "7.1", "definitionId": definition_id,
                    "definitionEnvironmentId": stage_env["id"],
                    "queryOrder": "descending", "$top": 10})
        for d in deployments.get("value", []):
            if d.get("deploymentStatus") != "notDeployed":
                release_id = str(d.get("release", {}).get("id", ""))
                break
        if not release_id:
            sys.exit(f"El stage '{stage_name}' nunca corrió en este pipeline.")

    release = client.get(f"{client.base}/releases/{release_id}",
                         params={"api-version": "7.1"})
    env_json = next(
        (e for e in release.get("environments", [])
         if e.get("name", "").lower() == stage_name.lower()), None)
    if not env_json:
        sys.exit(f"ERROR: el release {release_id} no tiene stage "
                 f"'{stage_name}'.")

    violations, scanned = [], []
    steps = sorted(env_json.get("deploySteps") or [],
                   key=lambda s: s.get("attempt", 0), reverse=True)
    for step in steps:
        attempt = step.get("attempt", 0)
        step_v = []
        for t, log_url in _env_tasks(step, release_id, env_json["id"],
                                     client, attempt):
            status = t.get("status", "")
            name = t.get("name", "task")
            if status in _SKIP_STATUS:
                continue
            try:
                step_v.extend(parse_validator_log(
                    client.get(log_url, raw=True), name, attempt))
            except SystemExit:
                raise
            except Exception as e:
                console.print(f"  [yellow]{ICON_WARN} No se pudo leer log "
                              f"de '{name}': {e}[/]")
            if status == "failed" and not any(
                    v.get("task") == name for v in step_v):
                step_v.append({
                    "rule": "VAL_TASK_FAILED", "severity": "MEDIUM",
                    "variable": "", "detail":
                        "task falló sin error reconocible en el log",
                    "task": name, "tarea": "", "attempt": attempt})
        violations.extend(step_v)
        scanned.append(attempt)
        if any(v["severity"] in ("CRITICAL", "HIGH") for v in step_v):
            break

    rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
    seen, unique = set(), []
    for v in sorted(violations,
                    key=lambda v: (rank.get(v["severity"], 5), v["rule"],
                                   v.get("variable", ""))):
        key = (v["severity"], v["rule"], v.get("task"),
               v.get("variable"), v.get("detail"))
        if key not in seen:
            seen.add(key)
            unique.append(v)

    return {"definition": definition, "release": release,
            "env": env_json, "stage_name": stage_name,
            "violations": unique, "attempts_scanned": scanned}


# ---------------------------------------------------------------------------
# API complementaria (secure files + variable groups)
# ---------------------------------------------------------------------------

def _core_base(org: str, project: str) -> str:
    org_name = org.rstrip("/").split("/")[-1]
    return f"https://dev.azure.com/{org_name}/{project}/_apis"


def list_secure_files(client: AzdoClient, org: str, project: str) -> list:
    """Lista secure files del proyecto: [{id, name}]."""
    try:
        data = client.get(f"{_core_base(org, project)}/distributedtask/"
                          f"securefiles", params={"api-version": "7.1"})
        return [{"id": f.get("id"), "name": f.get("name", "")}
                for f in data.get("value", [])]
    except SystemExit:
        raise
    except Exception as e:
        console.print(f"  [yellow]{ICON_WARN} No se pudieron listar "
                      f"secure files: {e}[/]")
        return []


def list_variable_groups(client: AzdoClient, org: str, project: str) -> list:
    """Lista variable groups: [{id, name, variables:{...}}]."""
    try:
        data = client.get(f"{_core_base(org, project)}/distributedtask/"
                          f"variablegroups", params={"api-version": "7.1"})
        return [{"id": g.get("id"), "name": g.get("name", ""),
                 "variables": g.get("variables") or {},
                 "raw": g}
                for g in data.get("value", [])]
    except SystemExit:
        raise
    except Exception as e:
        console.print(f"  [yellow]{ICON_WARN} No se pudieron listar "
                      f"variable groups: {e}[/]")
        return []


def _vg_provides(vg: dict, var_names) -> set:
    """Variables de var_names que el VG provee."""
    keys = set((vg.get("variables") or {}).keys())
    return {v for v in var_names if v in keys}


def find_vg_for_vars(vgs: list, var_names, prefer_names=KNOWN_VG_NAMES):
    """Primer VG que cubre TODAS las variables pedidas; prioriza los
    grupos cuyo nombre contiene 'validador'."""
    candidates = [vg for vg in vgs
                  if set(var_names) <= set((vg.get("variables") or {}))]
    if not candidates:
        return None
    candidates.sort(
        key=lambda vg: (0 if "validador" in vg.get("name", "").lower()
                        else 1, vg.get("name", "")))
    return candidates[0]


def _linked_vg_ids(definition: dict, stage_name: str = "") -> set:
    """IDs de VGs ya vinculados (global + stage indicado)."""
    ids = set(definition.get("variableGroups") or [])
    if stage_name:
        env = next((e for e in definition.get("environments", [])
                    if e.get("name", "").lower() == stage_name.lower()),
                   None)
        ids.update((env or {}).get("variableGroups") or [])
    return {int(i.get("id") if isinstance(i, dict) else i) for i in ids}


def find_task(obj_env: dict, name_pat: str = r"secure file",
              ref_name: str = "", task_id_prefix: str = "") -> dict:
    """Busca una workflowTask dentro de un env (definición o release).

    Recorre deployPhases[].workflowTasks (definición) y
    deployPhasesSnapshot[].workflowTasks / workflowTasks (release)."""
    phases = (obj_env.get("deployPhases") or
              obj_env.get("deployPhasesSnapshot") or [])
    tasks = []
    for ph in phases:
        tasks.extend(ph.get("workflowTasks", []))
    tasks.extend(obj_env.get("workflowTasks", []) or [])
    rx = re.compile(name_pat, re.I)
    for t in tasks:
        name = t.get("name", "") or t.get("displayName", "")
        if ref_name and t.get("refName") == ref_name:
            return t
        if task_id_prefix and str(t.get("taskId", "")).startswith(
                task_id_prefix):
            return t
        if rx.search(name):
            return t
    return {}


_GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                      r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def resolve_secure_file(ctx: dict, definition: dict, stage_name: str,
                        release: dict = None) -> tuple:
    """Resuelve el GUID del secure file a configurar.

    Orden: --secure-file (guid|nombre) → SECURE_FILE_NAME (var pipeline/
    release) → sugerencia por namespace del artifact → None.
    Retorna (guid, nombre_archivo, nota)."""
    files = ctx.get("secure_files") or []
    arg = (ctx.get("secure_file_arg") or "").strip()
    if arg:
        if _GUID_RE.match(arg):
            name = next((f["name"] for f in files if f["id"] == arg), "")
            return arg, name, "GUID especificado por --secure-file"
        hit = next((f for f in files
                    if f["name"].lower() == arg.lower()), None)
        if hit:
            return hit["id"], hit["name"], "nombre especificado por --secure-file"
        return None, arg, (f"--secure-file '{arg}' no coincide con ningún "
                           f"secure file del proyecto")

    def _var(d, k):
        v = (d.get("variables") or {}).get(k) or {}
        return v.get("value") or ""

    wanted = (_var(definition, "SECURE_FILE_NAME")
              or _var(release or {}, "SECURE_FILE_NAME")).strip()
    if wanted:
        hit = next((f for f in files
                    if f["name"].lower() == wanted.lower()), None)
        if hit:
            return hit["id"], hit["name"], \
                "resuelto desde variable SECURE_FILE_NAME"

    # GUID ya configurado en la definición o en el release — el otro lado
    # es el que quedó sin el input
    stage_env = next(
        (e for e in definition.get("environments", [])
         if e.get("name", "").lower() == stage_name.lower()), {})
    for src, env in (("definición", stage_env),
                     ("release", next(
                         (e for e in (release or {}).get("environments", [])
                          if e.get("name", "").lower() == stage_name.lower()),
                         {}))):
        cur = ((find_task(env, r"secure file", ref_name="sa",
                          task_id_prefix="2a6ca863").get("inputs") or {})
               .get("secureFile") or "")
        if _GUID_RE.match(cur):
            name = next((f["name"] for f in files if f["id"] == cur), "")
            return cur, name, f"GUID ya configurado en la {src}"

    ns = _var(definition, "artifact.nameSpace").lower()
    if ns:
        hits = [f for f in files if ns in f["name"].lower()]
        if len(hits) == 1:
            return hits[0]["id"], hits[0]["name"], \
                f"sugerido por namespace '{ns}'"
        ctx["_sf_candidates"] = hits
    return None, "", ""


# ---------------------------------------------------------------------------
# Violaciones → reglas del template
# ---------------------------------------------------------------------------

def build_actionables(definition: dict, violations: list,
                      values: dict = None, removes: set = None,
                      release: dict = None, ctx: dict = None) -> dict:
    """Convierte violaciones del Validador en reglas del template.

    Returns {"rules", "task_rules", "vg_rules", "manual", "pending",
             "summary"} — 'rules' usa el formato de variables del motor
    (opción 41/42); 'task_rules' {name, fields:[{path,new_value}]};
    'vg_rules' {id, name, action, scope, stage?}.
    """
    values = values or {}
    removes = set(removes or ())
    ctx = ctx or {}
    stage_name = ctx.get("stage", DEFAULT_STAGE)
    vgs = ctx.get("variable_groups") or []
    linked = _linked_vg_ids(definition, stage_name)
    rel_envs = {e.get("name", ""): e
                for e in (release or {}).get("environments", [])}
    rel_vars = (release or {}).get("variables") or {}
    def_vars = definition.get("variables") or {}
    stage_env = next(
        (e for e in definition.get("environments", [])
         if e.get("name", "").lower() == stage_name.lower()), {})

    rules, task_rules, vg_rules, manual, pending, summary = \
        [], [], [], [], {}, []

    def need_value(var, scope="release"):
        p = pending.setdefault(var, {"scope": scope, "stages": []})

    def add_var(var, scope, stage, action, value=None, secret=False,
                note=""):
        vars_map = (stage_env.get("variables") or {}
                    if scope == "environment" else def_vars)
        exists = var in vars_map
        cur = vars_map.get(var) or {}
        loc = stage or "pipeline"
        if action == "remove" and not exists:
            if var in rel_vars or \
                    var in ((rel_envs.get(stage, {})
                             .get("variables") or {})):
                note = ((note + " | ") if note else "") + \
                    "existe solo en el release — se elimina ahí"
            else:
                manual.append(f"{var} @ {loc}: ya ausente — nada que "
                              f"eliminar")
                return
        rule = {"name": var, "action": action, "scope": scope}
        if action != "remove":
            rule["value"] = value
            rule["allowOverride"] = False
        if scope == "environment":
            rule["stage"] = stage
        if secret:
            rule["isSecret"] = True
        if note:
            rule["note"] = note
        rules.append(rule)
        summary.append(f"  [{action}] {var} @ {scope}:{loc}"
                       + (f" — {note}" if note else ""))

    def add_vg(vg, scope="release", stage="", note=""):
        if vg["id"] in linked:
            manual.append(f"VG '{vg.get('name')}' ({vg['id']}): ya "
                          f"vinculado — sin cambio")
            return
        rule = {"id": vg["id"], "name": vg.get("name", ""),
                "action": "add", "scope": scope}
        if scope == "environment":
            rule["stage"] = stage or stage_name
        grp = vg.get("raw")
        if grp:
            rule["group"] = grp  # objeto completo (referencia/documentación)
        note = ((note + " | ") if note else "") + \
            "solo definición — el release existente no admite VGs; " \
            "crear un release nuevo tras aplicar"
        rule["note"] = note
        vg_rules.append(rule)
        linked.add(vg["id"])
        summary.append(f"  [vg+] {vg.get('name')} ({vg['id']}) @ "
                       f"{scope}:{stage or 'pipeline'} — {note}")

    def var_rule_for(var, note=""):
        """Variable plana del validador: remove | value | pending."""
        if var in removes:
            add_var(var, "release", "", "remove", note="eliminada a petición")
            return
        cur = def_vars.get(var) or {}
        rel_cur = rel_vars.get(var) or {}
        if values.get(var) is not None:
            act = "update" if (cur or rel_cur) else "add"
            add_var(var, "release", "", act, values[var],
                    secret=bool((cur or rel_cur).get("isSecret")),
                    note=note or "valor definido por usuario")
            return
        # ¿La provee un VG? primero uno vinculado, luego uno suelto
        prov_linked = [g for g in vgs
                       if g["id"] in linked and var in _vg_provides(g, [var])]
        if prov_linked:
            manual.append(f"{var}: la provee el VG '{prov_linked[0]['name']}' "
                          f"pero llega vacía — revisar el grupo")
            return
        prov = find_vg_for_vars(vgs, [var])
        if prov:
            add_vg(prov, note=f"provee '{var}'")
            return
        if (cur.get("value") or rel_cur.get("value")) not in (None, ""):
            manual.append(f"{var}: ya existe con valor — sin cambio")
            return
        need_value(var, "release")
        manual.append(f"{var} @ pipeline: definir valor o eliminarla")

    for v in violations:
        rule_id, var_field = v["rule"], v.get("variable", "")
        task, detail = v.get("task", ""), v.get("detail", "")

        if rule_id == "VAL_SECUREFILE":
            guid, fname, note = resolve_secure_file(
                ctx, definition, stage_name, release)
            if not guid:
                manual.append(
                    f"secureFile @ {task}: {note or 'sin GUID resoluble'} "
                    f"— indicar con --secure-file <guid|nombre>")
                continue
            def_task = find_task(stage_env, r"secure file",
                                 ref_name="sa", task_id_prefix="2a6ca863")
            rel_task = find_task(rel_envs.get(stage_name, {}),
                                 r"secure file",
                                 ref_name="sa", task_id_prefix="2a6ca863")
            cur_def = (def_task.get("inputs") or {}).get("secureFile") or ""
            cur_rel = (rel_task.get("inputs") or {}).get("secureFile") or ""
            if cur_def == guid and cur_rel == guid:
                manual.append(f"secureFile ({fname}): ya configurado en "
                              f"definición y release — sin cambio")
                continue
            locs = []
            if cur_def != guid:
                locs.append("definición")
            if rel_task and cur_rel != guid:
                locs.append("release")
            task_rules.append({
                "name": def_task.get("name") or rel_task.get("name")
                        or "Download secure file",
                "fields": [{"path": "inputs.secureFile",
                            "new_value": guid}],
                "note": f"{fname} ({'+'.join(locs) or 'release'})"
                        + (f" | {note}" if note else "")})
            summary.append(f"  [task] secureFile → {fname} @ "
                           f"{'+'.join(locs) or 'release'}")
            continue

        if rule_id in ("VAL_REPO_URL", "VAL_PAT_REPO"):
            needed = {v["variable"] for v in violations
                      if v["rule"] in ("VAL_REPO_URL", "VAL_PAT_REPO")}
            vg = find_vg_for_vars(vgs, needed | {"PATS"})
            if not vg:
                manual.append(
                    f"{var_field}: ningún variable group conocido la "
                    f"provee — vincular el grupo correcto con --vg "
                    f"<id|nombre> o editar a mano")
                continue
            if vg["id"] in linked:
                manual.append(
                    f"{var_field}: el VG '{vg['name']}' ya está vinculado "
                    f"— la variable debe estar vacía dentro del grupo")
                continue
            add_vg(vg, note=f"provee {sorted(needed)}")
            continue

        if rule_id == "VAL_MISSING_VAR":
            for var in [x.strip() for x in re.split(r"[,\s]+", var_field)
                        if x.strip()]:
                var_rule_for(var, note="requerida por el validador")
            continue

        # Resto: no remediales automáticas — manual con contexto
        manual.append(
            f"{rule_id} [{task or 'Validador'}]"
            + (f" {v.get('tarea')}" if v.get("tarea") else "")
            + (f" [{var_field}]" if var_field else "")
            + f": {detail or 'sin detalle'}")

    return {"rules": rules, "task_rules": task_rules,
            "vg_rules": vg_rules, "manual": manual,
            "pending": pending, "summary": summary}


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

_VAR_KEYS = {"name", "action", "scope", "stage", "value",
             "allowOverride", "isSecret"}
_TASK_KEYS = {"name", "fields"}
_VG_KEYS = {"id", "action", "scope", "stage", "group"}


def _clean(rules: list, keys: set) -> list:
    return [{k: v for k, v in r.items() if k in keys} for r in rules]


def _all_summary(var_rules, task_rules, vg_rules) -> str:
    parts = []
    for r in var_rules:
        glyph = {"add": "+", "update": "~", "remove": "-"}.get(
            r.get("action"), "?")
        loc = r.get("stage") if r.get("scope") == "environment" else "release"
        s = f"{glyph}{r.get('name')}@{loc}"
        if r.get("action") != "remove":
            s += f"={_ir.mask_value(r, r.get('value'))}"
        parts.append(s)
    for r in task_rules:
        for f in r.get("fields", []):
            parts.append(f"~{r['name']}.{f['path'].split('.')[-1]}"
                         f"={f.get('new_value')}")
    for r in vg_rules:
        parts.append(f"+vg:{r.get('name') or r.get('id')}@"
                     f"{r.get('scope')}")
    if not parts:
        return "sin cambios"
    return f"{len(parts)} cambio(s): " + ", ".join(parts)


def generate_template(var_rules: list, task_rules: list, vg_rules: list,
                      definition_id: str, pipeline_name: str,
                      stage_name: str, out_dir: Path = None) -> Path:
    out_dir = out_dir or resolve_outcome_dir()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"pipe_cd_validator_fix_{definition_id}_{ts}.yaml"
    clean_vars = _clean(var_rules, _VAR_KEYS)
    clean_tasks = _clean(task_rules, _TASK_KEYS)
    clean_vgs = _clean(vg_rules, _VG_KEYS - {"group"})
    comment = _all_summary(clean_vars, clean_tasks, clean_vgs)
    search = {"stages": [stage_name]}
    if clean_tasks:
        search["tasks"] = [{"name": r["name"], "stage": stage_name}
                           for r in clean_tasks]
    update = {}
    if clean_vars:
        update["variables"] = clean_vars
    if clean_tasks:
        update["tasks"] = clean_tasks
    if clean_vgs:
        update["variable_groups"] = clean_vgs
    template = {
        "metadata": {
            "name": f"Validador Fix — {pipeline_name} ({definition_id})",
            "version": "1.0",
            "description": "Corrige fallos del stage Validador del pipeline "
                           "CD: inputs de tasks (secureFile), variables "
                           "requeridas y variable groups. Generado por "
                           "scm_validator_remediator.",
            "comment": comment,
            "created_at": ts,
        },
        "search": search,
        "update": update,
        "options": {"dry_run": False, "rollback_on_error": True,
                    "parallel_workers": 5},
    }
    return _ir._write_template(path, template, comment)


def generate_release_template(var_rules: list, task_rules: list,
                              vg_rules: list, release_id: str,
                              stage_name: str, pipeline_name: str = "",
                              out_dir: Path = None) -> Path:
    """Template formato pipeline_cd_update_release (opción 42).

    scope=release → update.global_vars; scope=environment → update.env_vars
    (scoped por search.stages); task rules → update.tasks.

    Las reglas `variable_groups` NO se emiten: la API no permite agregar/
    quitar variable groups en un release ya creado (VS403015/16/23) —
    aplican solo a la definición (template pipe_cd_validator_fix_*)."""
    out_dir = out_dir or resolve_outcome_dir()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"release_validator_fix_{release_id}_{ts}.yaml"
    gvars, evars, svars = [], [], []
    for r in var_rules:
        if r.get("scope") == "environment":
            v = {"name": r["name"]}
            svars.append({"name": r["name"], "scope": "env"})
            if r["action"] == "remove":
                v["action"] = "remove"
            else:
                v["value"] = r.get("value")
                v["allowOverride"] = r.get("allowOverride", False)
            if "isSecret" in r:
                v["isSecret"] = r["isSecret"]
            evars.append(v)
        else:
            v = {"name": r["name"]}
            if r["action"] == "remove":
                v["action"] = "remove"
            else:
                v["value"] = r.get("value")
                v["allowOverride"] = r.get("allowOverride", False)
            if "isSecret" in r:
                v["isSecret"] = r["isSecret"]
            gvars.append(v)
    clean_tasks = _clean(task_rules, _TASK_KEYS)
    update = {}
    if gvars:
        update["global_vars"] = gvars
    if evars:
        update["env_vars"] = evars
    if clean_tasks:
        update["tasks"] = clean_tasks
    comment = _all_summary(
        _clean(var_rules, _VAR_KEYS), clean_tasks,
        _clean(vg_rules, _VG_KEYS - {"group"}))
    template = {
        "metadata": {
            "name": f"Validador Fix — Release #{release_id} "
                    f"({pipeline_name})",
            "version": "1.0",
            "description": "Corrige fallos del stage Validador sobre el "
                           "snapshot del release. Generado por "
                           "scm_validator_remediator.",
            "comment": comment,
            "created_at": ts,
        },
        "search": {"stages": [{"name": stage_name}]} | (
            {"variables": svars} if svars else {}),
        "release": {"ids": [str(release_id)]},
        "update": update,
        "options": {"dry_run": False},
    }
    return _ir._write_template(path, template, comment)


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def extra_rules_table(task_rules: list, vg_rules: list, title: str) -> Table:
    table = Table(title=title, box=box.SIMPLE_HEAD, header_style="bold cyan")
    table.add_column("Tipo", no_wrap=True)
    table.add_column("Nombre", style="bold")
    table.add_column("Scope")
    table.add_column("Cambio")
    table.add_column("Nota", style="dim")
    for r in task_rules:
        for f in r.get("fields", []):
            table.add_row("task", r["name"], "inputs",
                          f"{f['path'].split('.')[-1]} = "
                          f"{f.get('new_value')}", r.get("note", ""))
    for r in vg_rules:
        verb = "vincular" if r.get("action") == "add" else "desvincular"
        table.add_row("var-group", f"{r.get('name') or ''} "
                      f"({r.get('id')})",
                      r.get("stage") or r.get("scope", "release"),
                      verb, r.get("note", ""))
    return table


def edit_extra_rules(task_rules: list, vg_rules: list,
                     prompt_fn=None) -> tuple:
    """Editor simple para reglas no-variables: Enter conserva, texto
    reemplaza el valor destino (new_value del 1er field / id del VG),
    'e'/'i' descarta la regla."""
    prompt_fn = prompt_fn or _rich_input
    drop = _ir._REMOVE_CMDS + _ir._IGNORE_CMDS
    out_tasks, out_vgs = [], []
    for r in task_rules:
        fields = r.get("fields", [])
        if not fields:
            out_tasks.append(r)
            continue
        f = fields[0]
        val = prompt_fn(
            f"  [cyan]task[/] [bold white]{r['name']}[/] "
            f"[dim]{f['path']}[/] = [bold]{f.get('new_value', '')}[/] "
            f"\\[Enter=conservar | texto=nuevo | e/i=descartar]: "
        ).strip()
        if val.lower() in drop:
            continue
        if val:
            f["new_value"] = val
        out_tasks.append(r)
    for r in vg_rules:
        val = prompt_fn(
            f"  [cyan]vg[/] [bold white]{r.get('name') or r.get('id')}[/] "
            f"({r.get('id')}) @ {r.get('scope')} "
            f"\\[Enter=conservar | texto=nuevo id | e/i=descartar]: "
        ).strip()
        if val.lower() in drop:
            continue
        if val:
            try:
                r["id"] = int(val)
            except ValueError:
                console.print(f"    [yellow]'{val}' no es id — "
                              f"se conserva {r.get('id')}[/]")
        out_vgs.append(r)
    return out_tasks, out_vgs


def show_plan(discovery: dict, actionables: dict, definition_id: str):
    definition, release = discovery["definition"], discovery["release"]
    console.print(Panel(
        f"[bold]Pipeline :[/] {definition.get('name')} (ID {definition_id})\n"
        f"[bold]Release  :[/] {release.get('name')} "
        f"(ID {release.get('id')})\n"
        f"[bold]Stage    :[/] {discovery.get('stage_name')} — "
        f"status: {discovery['env'].get('status', '-')} | "
        f"attempts escaneados: "
        f"{', '.join(str(a) for a in discovery.get('attempts_scanned', []))}",
        title="Descubrimiento", border_style="blue"))

    violations = discovery["violations"]
    if not violations:
        console.print(f"[bold green]{ICON_OK} Sin errores ni warnings en "
                      f"los runs escaneados del stage.[/]")
        return

    table = Table(title=f"Hallazgos: {len(violations)}",
                  box=box.SIMPLE_HEAD, header_style="bold")
    table.add_column("Sev", no_wrap=True)
    table.add_column("Regla")
    table.add_column("Task / Tarea", style="dim", max_width=38)
    table.add_column("Detalle", max_width=64)
    for v in violations:
        sev = v["severity"]
        loc = v.get("task", "")
        if v.get("tarea"):
            loc += f" · {v['tarea']}" if loc else v["tarea"]
        det = (v.get("variable") or "")
        if v.get("detail"):
            det = (det + " — " if det else "") + v["detail"]
        table.add_row(f"[{SEV_STYLE.get(sev, '')}]{sev}[/]",
                      v["rule"], loc[:38], det[:120])
    console.print(table)
    console.print(
        "[dim]Los hallazgos provienen de los logs de los intentos "
        "escaneados — si ya se aplicó la corrección al release, seguirán "
        "apareciendo hasta que el stage vuelva a correr (redeploy).[/]")

    if actionables["rules"]:
        console.print("\n[bold]Ajustes de variables[/] [dim](template "
                      "pipe_cd_validator_fix_*.yaml — opción 41)[/]")
        console.print(_ir.rules_table(actionables["rules"],
                                      "Ajustes de variables"))
    if actionables["task_rules"] or actionables["vg_rules"]:
        console.print(extra_rules_table(
            actionables["task_rules"], actionables["vg_rules"],
            "Ajustes de tasks / variable groups"))
    if actionables["manual"]:
        console.print(f"\n[yellow]{ICON_WARN} Requieren intervención "
                      f"manual:[/]")
        for m in actionables["manual"]:
            console.print(f"  [yellow]-[/] {m}")


def _pick_secure_file(ctx: dict, prompt_fn=None) -> tuple:
    """Selector interactivo de secure file (nombre → guid)."""
    files = ctx.get("secure_files") or []
    cand = ctx.get("_sf_candidates") or files
    if not files or not prompt_fn:
        return None, ""
    show = cand[:15]
    console.print("[bold]Secure files del proyecto:[/]")
    for i, f in enumerate(show, 1):
        console.print(f"  [cyan]{i:>2}[/] {f['name']}")
    ans = prompt_fn(
        "  [bold]Secure file[/] [número/nombre, Enter=omitir]: ").strip()
    if not ans:
        return None, ""
    if ans.isdigit() and 1 <= int(ans) <= len(show):
        return show[int(ans) - 1]["id"], show[int(ans) - 1]["name"]
    hit = next((f for f in files if f["name"].lower() == ans.lower()),
               None)
    return (hit["id"], hit["name"]) if hit else (None, "")


def _pick_vg(ctx: dict, prompt_fn=None) -> list:
    """Selector interactivo de variable groups a vincular."""
    vgs = ctx.get("variable_groups") or []
    if not vgs or not prompt_fn:
        return []
    console.print("[bold]Variable groups del proyecto:[/]")
    for i, g in enumerate(vgs[:25], 1):
        keys = ", ".join(sorted((g.get("variables") or {}).keys())[:6])
        console.print(f"  [cyan]{i:>2}[/] {g['name']} ({g['id']}) — {keys}")
    ans = prompt_fn(
        "  [bold]VG a vincular[/] [número/nombre/id, Enter=omitir]: "
    ).strip()
    if not ans:
        return []
    if ans.isdigit() and 1 <= int(ans) <= min(25, len(vgs)):
        return [vgs[int(ans) - 1]]
    for g in vgs:
        if str(g["id"]) == ans or g["name"].lower() == ans.lower():
            return [g]
    return []


def _resolve_vg_arg(ctx: dict, arg: str):
    """--vg <id|nombre> → dict del VG."""
    for g in ctx.get("variable_groups") or []:
        if str(g.get("id")) == arg or g.get("name", "").lower() == arg.lower():
            return g
    return None


def run_flow(args, interactive: bool) -> int:
    org, project, pat = get_azdo_params(args)
    client = AzdoClient(org, project, pat)

    definition_id = args.definition_id
    if not definition_id:
        definition_id = _rich_input(
            "[bold]Definition ID del pipeline CD:[/] ").strip()
        if not definition_id:
            console.print("[red]Se requiere el definition ID.[/]")
            return 1

    if interactive and not args.release_id:
        rel = _rich_input(
            "[bold]Release ID a inspeccionar[/] "
            "[dim]\\[Enter = último run del stage][/]: ").strip()
        if rel and not rel.isdigit():
            console.print(f"[yellow]{ICON_WARN} '{rel}' no es numérico — "
                          f"se usa el último run.[/]")
            rel = ""
        args.release_id = rel

    values = {}
    removes = set(args.remove or [])
    for item in args.set or []:
        if "=" in item:
            k, _, val = item.partition("=")
            values[k.strip()] = val

    console.print(f"\n[cyan]Descubriendo fallos del stage "
                  f"'{args.stage}'...[/]")
    discovery = discover(client, definition_id, args.stage, args.release_id)
    stage_name = discovery["stage_name"]

    ctx = {"stage": stage_name, "secure_file_arg": args.secure_file}
    if any(v["rule"] in ("VAL_SECUREFILE", "VAL_REPO_URL", "VAL_PAT_REPO",
                         "VAL_MISSING_VAR") or args.vg
           for v in discovery["violations"]) or args.secure_file:
        console.print("[dim]Consultando secure files y variable "
                      "groups...[/]")
        ctx["secure_files"] = list_secure_files(client, org, project)
        ctx["variable_groups"] = list_variable_groups(client, org, project)

    actionables = build_actionables(
        discovery["definition"], discovery["violations"], values, removes,
        release=discovery["release"], ctx=ctx)
    show_plan(discovery, actionables, definition_id)

    try:
        from azdo_default_export import write_default_reports
        write_default_reports(
            "scm_validator_remediator", __version__,
            discovery["violations"],
            summary={"violations": len(discovery["violations"]),
                     "definition_id": definition_id},
            organization=org, project=project,
            title="SCM Validator Remediator")
    except Exception:
        pass

    # secureFile sin resolver → selector interactivo
    if (interactive and any(v["rule"] == "VAL_SECUREFILE"
                            for v in discovery["violations"])
            and not actionables["task_rules"]):
        guid, fname = _pick_secure_file(ctx, _rich_input)
        if guid:
            ctx["secure_file_arg"] = guid
            actionables = build_actionables(
                discovery["definition"], discovery["violations"],
                values, removes, release=discovery["release"], ctx=ctx)

    # VGs forzados por --vg
    for arg in args.vg or []:
        g = _resolve_vg_arg(ctx, arg)
        if not g:
            console.print(f"[yellow]{ICON_WARN} --vg '{arg}' no coincide "
                          f"con ningún variable group.[/]")
            continue
        actionables["vg_rules"].append(
            {"id": g["id"], "name": g["name"], "action": "add",
             "scope": "release", "group": g.get("raw"),
             "note": "vinculado a petición (--vg)"})

    if not actionables["rules"] and not actionables["task_rules"] \
            and not actionables["vg_rules"]:
        if not actionables["manual"]:
            return 0
        # pendientes capturables
        pending_vars = set(actionables["pending"])
        if not pending_vars:
            console.print("\n[yellow]No hay acciones automáticas — solo "
                          "pendientes manuales.[/]")
            return 0

    pending_vars = set(actionables["pending"])
    if pending_vars:
        if args.tbd:
            values = _ir.fill_pending_default(actionables, values)
        elif interactive:
            values, removes = _ir.collect_pending_values(
                actionables, values, removes)
        if values or removes:
            actionables = build_actionables(
                discovery["definition"], discovery["violations"],
                values, removes, release=discovery["release"], ctx=ctx)

    if not actionables["rules"] and not actionables["task_rules"] \
            and not actionables["vg_rules"]:
        console.print("\n[yellow]No hay acciones automáticas — solo "
                      "pendientes manuales.[/]")
        return 0

    while True:
        if actionables["rules"]:
            _ir.show_rules(actionables["rules"])
        if actionables["task_rules"] or actionables["vg_rules"]:
            console.print(extra_rules_table(
                actionables["task_rules"], actionables["vg_rules"],
                "Resumen FINAL tasks / variable groups"))
        if actionables["manual"]:
            console.print(f"\n[yellow]{ICON_WARN} Quedarán manuales:[/]")
            for m in actionables["manual"]:
                console.print(f"  [yellow]-[/] {m}")
        if not interactive:
            break
        opts = "[bold cyan][Enter][/] Generar template"
        if pending_vars:
            opts += " [dim]|[/] [bold cyan]\\[c][/] Corregir valores pendientes"
        opts += (" [dim]|[/] [bold cyan]\\[e][/] Editar variables una a una"
                 " [dim]|[/] [bold cyan]\\[t][/] Editar ajustes task/VG"
                 " [dim]|[/] [bold cyan]\\[v][/] Editar variable puntual"
                 " [dim]|[/] [bold cyan]\\[r][/] Recargar ajustes"
                 " [dim]|[/] [bold cyan]\\[0][/] Salir")
        console.print("\n" + opts)
        choice = _rich_input("[bold cyan]Seleccione:[/] ").strip().lower()
        if choice == "0":
            return 0
        if choice == "r":
            actionables = build_actionables(
                discovery["definition"], discovery["violations"],
                values, removes, release=discovery["release"], ctx=ctx)
            console.print("[cyan]Ajustes recargados desde los "
                          "hallazgos.[/]")
            continue
        if choice == "v":
            target = _rich_input(
                "[bold]Variable a editar[/] ([white]nombre[/] o "
                "[white]nombre@stage[/]): ").strip()
            if not target:
                continue
            name, _, stg = target.partition("@")
            name, stg = name.strip(), stg.strip()

            def _mt(r, _n=name, _s=stg):
                return r["name"] == _n and (not _s or r.get("stage") == _s)
            if not any(_mt(r) for r in actionables["rules"]):
                console.print(f"[yellow]Sin ajustes para '{target}'.[/]")
                continue
            actionables["rules"] = _ir.edit_rules(
                actionables["rules"], match=_mt)
            continue
        if choice == "e":
            actionables["rules"] = _ir.edit_rules(actionables["rules"])
            continue
        if choice == "t":
            actionables["task_rules"], actionables["vg_rules"] = \
                edit_extra_rules(actionables["task_rules"],
                                 actionables["vg_rules"])
            continue
        if choice == "c" and pending_vars:
            values, removes = _ir.review_values(values, pending_vars,
                                              removes)
            actionables = build_actionables(
                discovery["definition"], discovery["violations"],
                values, removes, release=discovery["release"], ctx=ctx)
            continue
        break

    template = generate_template(
        actionables["rules"], actionables["task_rules"],
        actionables["vg_rules"], definition_id,
        discovery["definition"].get("name", ""), stage_name)
    console.print(f"\n[green]{ICON_DOC} Template generado:[/] "
                  f"[bold]{template}[/]")

    release_target = args.release_id or \
        str(discovery["release"].get("id", ""))

    def _release_tpl(rel_id):
        tpl = generate_release_template(
            actionables["rules"], actionables["task_rules"],
            actionables["vg_rules"], rel_id, stage_name,
            discovery["definition"].get("name", ""))
        console.print(f"[green]{ICON_DOC} Template release:[/] "
                      f"[bold]{tpl}[/]")
        if actionables["vg_rules"]:
            console.print(
                f"[yellow]{ICON_WARN} Los variable groups "
                f"({', '.join(str(r.get('name') or r.get('id')) for r in actionables['vg_rules'])}) "
                f"solo aplican a la DEFINICIÓN — el release existente "
                f"no admite cambios de grupos. Tras aplicar la "
                f"definición, crear un release nuevo.[/]")
        return tpl

    if args.apply or args.dry_run:
        dry = args.dry_run and not args.apply
        target = getattr(args, "target", None) or "definition"
        rc = 0
        if target in ("definition", "both"):
            rc = _ir.apply_template(template, definition_id, org, project,
                                    pat, dry_run=dry)
            console.print(f"\n[bold green]{ICON_OK} Definición "
                          f"actualizada.[/]" if rc == 0 else
                          f"\n[bold red]X Definición falló (exit {rc}).[/]")
        if target in ("release", "both"):
            if rc != 0:
                console.print(f"[yellow]{ICON_WARN} Release omitido — "
                              f"falló la definición.[/]")
            else:
                rel_tpl = _release_tpl(release_target)
                rc = _ir.apply_release_template(
                    rel_tpl, release_target, org, project, pat, dry_run=dry)
                if rc == 0 and not dry and getattr(args, "redeploy", False):
                    _ir._offer_redeploy(client, release_target, stage_name,
                                        auto=True)
        return rc

    console.print("\n[dim]Definición: template pipe_cd_validator_fix_*.yaml "
                  "(opción 41); Release: release_validator_fix_*.yaml "
                  "(opción 42).[/]")
    while True:
        console.print("\n[bold][1][/] Solo template (aplicar luego con "
                      "opción 41)")
        console.print("[bold][2][/] Definición: dry-run")
        console.print("[bold][3][/] Definición: aplicar")
        console.print(f"[bold][4][/] Release: dry-run "
                      f"(default #{release_target})")
        console.print(f"[bold][5][/] Release: aplicar "
                      f"(default #{release_target})")
        console.print("[bold][6][/] Ambos: definición + release")
        console.print("[bold][0][/] Salir")
        choice = _rich_input("[bold]Seleccione:[/] ").strip()
        if choice in ("0", "1"):
            return 0
        if choice == "2":
            _ir.apply_template(template, definition_id, org, project, pat,
                               dry_run=True)
            continue
        if choice == "3":
            rc = _ir.apply_template(template, definition_id, org, project,
                                    pat, dry_run=False)
            console.print(f"\n[bold green]{ICON_OK} Aplicado.[/]"
                          if rc == 0
                          else f"\n[bold red]X Falló (exit {rc}).[/]")
            continue
        if choice in ("4", "5", "6"):
            rel = _rich_input(
                f"  [bold]Release ID[/] "
                f"\\[[cyan]{release_target}[/]]: ").strip() or release_target
            rel_tpl = _release_tpl(rel)
            if choice == "4":
                _ir.apply_release_template(rel_tpl, rel, org, project, pat,
                                           dry_run=True)
                continue
            if choice == "5":
                rc = _ir.apply_release_template(rel_tpl, rel, org, project,
                                                pat, dry_run=False)
                if rc == 0:
                    _ir._offer_redeploy(client, rel, stage_name,
                                        prompt_fn=_rich_input)
                continue
            rc = _ir.apply_template(template, definition_id, org, project,
                                    pat, dry_run=False)
            if rc != 0:
                console.print(f"\n[bold red]X Definición falló "
                              f"(exit {rc}) — release omitido.[/]")
                continue
            rc = _ir.apply_release_template(rel_tpl, rel, org, project,
                                            pat, dry_run=False)
            if rc == 0:
                _ir._offer_redeploy(client, rel, stage_name,
                                    prompt_fn=_rich_input)
            continue
        console.print("[red]Opción no válida.[/]")


def main():
    parser = argparse.ArgumentParser(
        description="SCM Validator Remediator — descubre fallos del stage "
                    "Validador y genera/aplica templates de corrección")
    parser.add_argument("--interactive", action="store_true",
                        help="Menú interactivo (pregunta valores pendientes)")
    parser.add_argument("--definition-id", default="",
                        help="ID de la definición del pipeline CD")
    parser.add_argument("--stage", default=DEFAULT_STAGE,
                        help=f"Stage a inspeccionar (default: "
                             f"{DEFAULT_STAGE}; alias: Validator)")
    parser.add_argument("--release-id", default="",
                        help="Release específico (default: último run del "
                             "stage; también es el release destino por "
                             "defecto con --target release|both)")
    parser.add_argument("--secure-file", default="",
                        help="Secure file a configurar en 'Download secure "
                             "file': GUID o nombre exacto del archivo")
    parser.add_argument("--vg", action="append",
                        help="Variable group a vincular: id o nombre "
                             "(repetible)")
    parser.add_argument("--target",
                        choices=["definition", "release", "both"],
                        default="definition",
                        help="Destino de --apply/--dry-run: definición del "
                             "pipeline, release (instancia) o ambos")
    parser.add_argument("--redeploy", action="store_true",
                        help="Tras aplicar al release (--target release|both "
                             "--apply), dispara el deploy del stage "
                             "inspeccionado en ese release")
    parser.add_argument("--org", default=None)
    parser.add_argument("--project", default=None)
    parser.add_argument("--pat", default=None)
    parser.add_argument("--set", action="append",
                        help="Valor para variable pendiente: NAME=VALUE "
                             "(repetible)")
    parser.add_argument("--remove", action="append",
                        help="Eliminar variable: NAME (repetible)")
    parser.add_argument("--tbd", action="store_true",
                        help="Rellenar todas las pendientes con 'TBD' "
                             "(no interactivo)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Generar template y ejecutar en modo simulación")
    parser.add_argument("--apply", action="store_true",
                        help="Generar template y aplicar cambios")
    args = parser.parse_args()

    interactive = args.interactive or (
        sys.stdin.isatty() and not args.apply and not args.dry_run)
    sys.exit(run_flow(args, interactive))


if __name__ == "__main__":
    main()
