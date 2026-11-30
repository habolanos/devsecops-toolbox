#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azdo_cd_variable_audit.py

Auditoría de variables en pipelines CD + validación de tokenización
del manifiesto contra el último release efectivo:

  Fase 1 — Estática (por release definition):
    DEFINIDAS:
      - definition.variables              (scope: release)
      - environments[].variables          (scope: environment:<stage>)
      - variableGroups linkeados          (scope: group:<nombre>, global
                                           y por stage)
    USADAS:
      - $(var) en deployPhases[].workflowTasks[].inputs y
        deploymentInput.tasks[].inputs (todos los campos, recursivo)
      - #{var}# en inputs (tokens de Replace Tokens escritos por scripts)
      - variables['x'] / variables["x"] en condition de tasks
      - $(var) dentro de valores de otras variables (referencias anidadas)
    CLASIFICACIÓN:
      - used          definida y referenciada
      - unused        definida y nunca referenciada (candidata a remove)
      - group_unused  expuesta por variable group sin uso (sección aparte)
      - unresolved    referenciada pero no definida (queda literal en
                      runtime) — excluye built-ins (Release./System./…)

  Fase 2 — Último release efectivo del stage (default: production):
    - release.variables: valores realmente encolados
    - Logs de tasks de tokenización/manifiesto (regex --task-patterns):
        * tokens #{x}# / $(x) / {{x}} restantes → sin renderizar
        * "variable not found: X" de replacetokens → var ausente en deploy

Uso:
    python azdo_cd_variable_audit.py --definition-ids 3670
    python azdo_cd_variable_audit.py --definition-ids "wms" --stage-name QA
    python azdo_cd_variable_audit.py --definition-ids all --no-logs
    python azdo_cd_variable_audit.py --definition-ids 3670 --all-stages

Salidas por defecto en outcome/: JSON + HTML (azdo_default_export) +
.xlsx resumen + .csv detalle por variable. --output json|csv|html|excel|
both|all agrega formatos extra de la exportación detallada.

Autor: Harold Adrian
"""

import argparse
import html as _html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

BASE_DIR = Path(__file__).resolve().parent          # scm/azdo
SCM_ROOT = BASE_DIR.parent                          # scm/

__version__ = "1.0.0"

# Reuso del cliente/config del remediator (mismo directorio)
try:
    from scm.azdo.scm_inspection_remediator import (
        AzdoClient, get_azdo_params, resolve_outcome_dir, _env_token, _LOG_TS,
    )
except ImportError:
    sys.path.insert(0, str(BASE_DIR))
    from scm_inspection_remediator import (
        AzdoClient, get_azdo_params, resolve_outcome_dir, _env_token, _LOG_TS,
    )

# Reuso de helpers de release/logs del manifest drift (mismo directorio)
try:
    from scm.azdo.azdo_release_manifest_drift import (
        get_definition, list_release_definitions, fetch_definition_by_id,
        select_definitions, selector_all_numeric, missing_numeric_tokens,
        find_stage_env, find_effective_deployments, get_release,
        find_release_env, extract_stage_tasks,
    )
except ImportError:
    from azdo_release_manifest_drift import (
        get_definition, list_release_definitions, fetch_definition_by_id,
        select_definitions, selector_all_numeric, missing_numeric_tokens,
        find_stage_env, find_effective_deployments, get_release,
        find_release_env, extract_stage_tasks,
    )

try:
    from rich import box
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    RICH = True
except ImportError:
    RICH = False

console = Console() if RICH else None

SEV_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4,
             "NONE": 5}
SEV_STYLE = {"CRITICAL": "bold white on red", "HIGH": "bold red",
             "MEDIUM": "yellow", "LOW": "cyan", "INFO": "dim", "NONE": "green"}

DEFAULT_STAGE = "production"
DEFAULT_TASK_PATTERNS = (
    r"replacetoken|tokeniz|k8.?manifest|show.?manifest"
)

# ═══════════════════════════════════════════════════════════════════════════════
# CONSTANTES Y REGEX (puros → unit-testables)
# ═══════════════════════════════════════════════════════════════════════════════

# Referencias de variables reconocidas:
#   $(var)      macro AzDO expandida por el agente en inputs/scripts
#   #{var}#     token Octopus-style reemplazado por Replace Tokens task
#   {{var}}     Helm/Jinja (solo reportado en logs como leftover)
_MACRO_RE = re.compile(r"\$\(([^)]+)\)")
_TOKEN_RE = re.compile(r"#\{([^}]+)\}#")
_JINJA_RE = re.compile(r"\{\{\s*([A-Za-z_][\w.]*)\s*}}")
_COND_VAR_RE = re.compile(r"variables\[['\"]([^'\"]+)['\"]\]")
# "variable not found: X" / "not found: X" emitido por replacetokens
_VAR_NOT_FOUND_RE = re.compile(
    r"variable\s+not\s+found[:\s]+['\"]?([A-Za-z_][\w.]*)", re.IGNORECASE)

# Prefijos de variables built-in de Azure DevOps — se excluyen del análisis
# de "referencias sin definición" (no son definidas por el usuario).
BUILTIN_PREFIXES = (
    "release.", "system.", "agent.", "build.", "pipeline.", "environment.",
    "deployment.", "tf_build", "common.", "defaults.", "resource.",
    "strategy.", "variables.", "dependencies.", "requestedsfor",
)

MAX_USAGE_LOCATIONS = 8


def is_builtin_var(name: str) -> bool:
    """True si el nombre corresponde a una variable built-in de AzDO."""
    n = (name or "").strip().lower()
    return any(n.startswith(p) for p in BUILTIN_PREFIXES)


def scan_refs_in_value(value, out: Optional[Set[str]] = None) -> Set[str]:
    """Extraer referencias $(x), #{x}# y variables['x'] de un valor.

    Recorre strings, dicts y listas recursivamente (inputs de tasks son
    dicts planos de strings, pero se toleran estructuras anidadas).
    Retorna el set de nombres referenciados (sin normalizar).
    """
    refs = out if out is not None else set()
    if isinstance(value, str):
        for m in _MACRO_RE.finditer(value):
            refs.add(m.group(1).strip())
        for m in _TOKEN_RE.finditer(value):
            refs.add(m.group(1).strip())
        for m in _COND_VAR_RE.finditer(value):
            refs.add(m.group(1).strip())
    elif isinstance(value, dict):
        for v in value.values():
            scan_refs_in_value(v, refs)
    elif isinstance(value, (list, tuple)):
        for v in value:
            scan_refs_in_value(v, refs)
    return refs


def is_replacetokens_task(task: Dict) -> bool:
    """Detecta tasks de tokenización (Replace Tokens) por taskId, nombre
    de la definición de task o displayName."""
    tid = str(task.get("taskId") or "").lower()
    tdef = task.get("task") or {}
    tname = str(tdef.get("name") or "").lower()
    dname = str(task.get("name") or task.get("displayName") or "").lower()
    return ("replacetokens" in tid or "replacetokens" in tname
            or "replace" in dname and "token" in dname)


def iter_env_tasks(env: Dict) -> List[Tuple[Dict, str]]:
    """(task, origen) por cada task del environment — workflowTasks
    (formato actual) o deploymentInput.tasks (formato antiguo); se busca
    primero en workflowTasks y solo se usa deploymentInput.tasks si no hay."""
    out = []
    for phase in env.get("deployPhases", []) or []:
        di = phase.get("deploymentInput") or {}
        wf = phase.get("workflowTasks") or []
        di_tasks = di.get("tasks") or []
        for t in wf:
            out.append((t, "workflowTasks"))
        if not wf:
            for t in di_tasks:
                out.append((t, "deploymentInput.tasks"))
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# FASE 1 — EXTRACCIÓN ESTÁTICA (puros → unit-testables)
# ═══════════════════════════════════════════════════════════════════════════════

def collect_defined_vars(definition: Dict,
                         group_vars: Dict[int, Dict]) -> List[Dict]:
    """Variables definidas por scope.

    Retorna [{name, scope, value, isSecret}] donde scope es:
      'release'              definition.variables
      'environment:<stage>'  environments[].variables
      'group:<name>'         variableGroups a nivel global
      'group:<name>@<stage>' variableGroups linkeados a un stage
    """
    rows: List[Dict] = []

    for name, vd in (definition.get("variables") or {}).items():
        vd = vd if isinstance(vd, dict) else {"value": vd}
        rows.append({
            "name": name, "scope": "release",
            "value": vd.get("value"),
            "isSecret": bool(vd.get("isSecret")),
        })

    def _group_rows(group_ids, stage_name=None):
        for gid in group_ids or []:
            g = (group_vars or {}).get(gid, {})
            gname = g.get("name") or f"id:{gid}"
            scope = (f"group:{gname}@{stage_name}" if stage_name
                     else f"group:{gname}")
            for vname, vval in (g.get("vars") or {}).items():
                rows.append({
                    "name": vname, "scope": scope,
                    "value": vval,
                    "isSecret": vval is None,
                })

    _group_rows(definition.get("variableGroups"))

    for env in definition.get("environments", []) or []:
        stage = env.get("name", "?")
        for name, vd in (env.get("variables") or {}).items():
            vd = vd if isinstance(vd, dict) else {"value": vd}
            rows.append({
                "name": name, "scope": f"environment:{stage}",
                "value": vd.get("value"),
                "isSecret": bool(vd.get("isSecret")),
            })
        _group_rows(env.get("variableGroups"), stage)

    return rows


def collect_used_refs(definition: Dict) -> Dict[str, Dict]:
    """Referencias $(x)/#{x}#/variables['x'] usadas en la definición.

    Retorna {name_lower: {name, locations: [stage › task › campo]}}.
    Incluye refs dentro de valores de variables (referencias anidadas),
    inputs de tasks (todos los campos) y condition de tasks.
    """
    used: Dict[str, Dict] = {}

    def _add(ref: str, location: str):
        if not ref:
            return
        key = ref.lower()
        entry = used.setdefault(key, {"name": ref, "locations": []})
        if len(entry["locations"]) < MAX_USAGE_LOCATIONS \
                and location not in entry["locations"]:
            entry["locations"].append(location)

    # Refs anidadas en valores de variables (release + stages)
    for name, vd in (definition.get("variables") or {}).items():
        val = vd.get("value") if isinstance(vd, dict) else vd
        for ref in scan_refs_in_value(val):
            _add(ref, f"release › variable:{name}")
    for env in definition.get("environments", []) or []:
        stage = env.get("name", "?")
        for name, vd in (env.get("variables") or {}).items():
            val = vd.get("value") if isinstance(vd, dict) else vd
            for ref in scan_refs_in_value(val):
                _add(ref, f"{stage} › variable:{name}")

        for task, _kind in iter_env_tasks(env):
            tname = task.get("name") or task.get("displayName") or "task"
            for k, v in (task.get("inputs") or {}).items():
                for ref in scan_refs_in_value(v):
                    _add(ref, f"{stage} › {tname} › {k}")
            for ref in scan_refs_in_value(task.get("condition")):
                _add(ref, f"{stage} › {tname} › condition")

    return used


def classify_variables(defined: List[Dict],
                       used: Dict[str, Dict],
                       release_var_names: Set[str]) -> Dict:
    """Clasificar variables y referencias.

    Retorna {used_vars, unused_vars, group_unused_vars, unresolved_refs}
    con las filas de defined enriquecidas (used, usage, in_release).
    """
    used_vars, unused_vars, group_unused = [], [], []
    seen_used: Set[str] = set()

    for row in defined:
        key = row["name"].lower()
        u = used.get(key)
        row["used"] = u is not None
        row["usage"] = (u or {}).get("locations", [])
        row["in_release"] = key in release_var_names
        if u is not None:
            used_vars.append(row)
            seen_used.add(key)
        elif row["scope"].startswith("group:"):
            group_unused.append(row)
        else:
            unused_vars.append(row)

    defined_keys = {r["name"].lower() for r in defined}
    unresolved = [
        {"name": u["name"], "locations": u["locations"]}
        for key, u in used.items()
        if key not in defined_keys and not is_builtin_var(u["name"])
    ]
    unresolved.sort(key=lambda x: x["name"].lower())

    return {
        "used_vars": used_vars,
        "unused_vars": unused_vars,
        "group_unused_vars": group_unused,
        "unresolved_refs": unresolved,
        "used_ref_names": sorted(u["name"] for u in used.values()),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# FASE 2 — RELEASE + LOGS (puros los parsers)
# ═══════════════════════════════════════════════════════════════════════════════

def release_variable_names(release: Dict) -> Set[str]:
    """Nombres (lower) de release.variables del último release."""
    return {k.lower() for k in (release.get("variables") or {})}


def scan_logs_for_tokens(logs: Dict[str, str]) -> Dict[str, List[Dict]]:
    """Tokens sin renderizar y vars 'not found' en logs de tasks.

    Retorna {'unrendered': [{token, kind, log}], 'not_found': [{var, log}]}
    donde kind es 'token' (#{x}#), 'macro' ($(x)) o 'jinja' ({{x}}).
    Los built-ins ($(System.*) etc.) no se reportan como macro.
    """
    unrendered: List[Dict] = []
    not_found: List[Dict] = []
    seen_t: Set[Tuple[str, str]] = set()
    seen_v: Set[Tuple[str, str]] = set()

    for log_name, text in (logs or {}).items():
        if not text:
            continue
        clean = _LOG_TS.sub("", text)
        for m in _TOKEN_RE.finditer(clean):
            token = m.group(1).strip()
            k = (f"#{{{token}}}#", log_name)
            if k not in seen_t:
                seen_t.add(k)
                unrendered.append(
                    {"token": f"#{{{token}}}#", "kind": "token",
                     "log": log_name})
        for m in _MACRO_RE.finditer(clean):
            token = m.group(1).strip()
            if is_builtin_var(token):
                continue
            k = (f"$({token})", log_name)
            if k not in seen_t:
                seen_t.add(k)
                unrendered.append(
                    {"token": f"$({token})", "kind": "macro",
                     "log": log_name})
        for m in _JINJA_RE.finditer(clean):
            token = m.group(1).strip()
            k = (f"{{{{{token}}}}}", log_name)
            if k not in seen_t:
                seen_t.add(k)
                unrendered.append(
                    {"token": f"{{{{{token}}}}}", "kind": "jinja",
                     "log": log_name})
        for m in _VAR_NOT_FOUND_RE.finditer(clean):
            var = m.group(1).strip()
            k = (var, log_name)
            if k not in seen_v:
                seen_v.add(k)
                not_found.append({"var": var, "log": log_name})

    return {"unrendered": unrendered, "not_found": not_found}


def download_tokenization_logs(client: AzdoClient, release: Dict,
                               rel_env: Dict, pattern: str) -> Dict[str, str]:
    """Descarga logs de tasks del env del release que matchean el regex
    (replacetokens/manifest). Retorna {nombre: texto}."""
    rx = re.compile(pattern, re.IGNORECASE)
    logs: Dict[str, str] = {}
    for t in extract_stage_tasks(rel_env):
        name = t["name"]
        if not rx.search(name):
            continue
        url = t.get("log_url") or (
            f"{client.base}/releases/{release.get('id')}"
            f"/environments/{rel_env.get('id')}"
            f"/deployPhases/{t['phase_id']}/tasks/{t['task_id']}/logs")
        try:
            logs[name] = client.get(url, raw=True,
                                    params={"api-version": "7.1"})
        except SystemExit:
            raise
        except Exception as e:
            logs[name] = ""
            if console:
                console.print(f"  [yellow]⚠ log '{name}': {e}[/]")
    return logs


def last_release_overall(client: AzdoClient, def_id) -> Optional[Dict]:
    """Último release del pipeline (cualquier estado)."""
    data = client.get(
        f"{client.base}/releases",
        params={"api-version": "7.1", "definitionId": def_id, "$top": 1})
    values = data.get("value", []) if isinstance(data, dict) else []
    return values[0] if values else None


# ═══════════════════════════════════════════════════════════════════════════════
# VARIABLE GROUPS (endpoint dev.azure.com, 1 llamada por corrida)
# ═══════════════════════════════════════════════════════════════════════════════

def fetch_variable_groups(client: AzdoClient, org: str,
                          project: str) -> Dict[int, Dict]:
    """Mapa groupId → {name, vars:{var: value|None}}.

    GET {org}/{project}/_apis/distributedtask/variablegroups — el endpoint
    vive en dev.azure.com (no vsrm); la sesión del cliente lleva el PAT.
    Vars secretas llegan como isSecret → value None.
    """
    org_name = org.rstrip("/").split("/")[-1]
    url = (f"https://dev.azure.com/{org_name}/{project}"
           f"/_apis/distributedtask/variablegroups")
    try:
        data = client.get(url, params={"api-version": "7.1"})
    except SystemExit:
        raise
    except Exception:
        return {}
    out: Dict[int, Dict] = {}
    for g in (data or {}).get("value", []):
        gid = g.get("id")
        if gid is None:
            continue
        vals = {}
        for name, vd in (g.get("variables") or {}).items():
            if isinstance(vd, dict):
                vals[name] = None if vd.get("isSecret") \
                    else vd.get("value", "")
            else:
                vals[name] = vd
        out[gid] = {"name": g.get("name", f"id:{gid}"), "vars": vals}
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# PIPELINE PRINCIPAL POR DEFINITION
# ═══════════════════════════════════════════════════════════════════════════════

def analyze_definition(client: AzdoClient, summary: Dict, args,
                       group_vars: Dict[int, Dict]) -> Dict:
    """Pipeline completo para una release definition."""
    result: Dict = {
        "definition_id": summary.get("id"),
        "definition_name": summary.get("name", "?"),
        "release_id": None, "release_name": "", "release_created": "",
        "variables": [], "defined_count": 0, "used_count": 0,
        "unused_count": 0, "group_unused_count": 0,
        "unresolved_refs": [], "used_ref_names": [],
        "tokenization_tasks": [],
        "token_logs": [], "unrendered_tokens": [], "vars_not_found": [],
        "findings": [], "error": "",
    }

    try:
        definition = get_definition(client, summary["id"])
    except SystemExit:
        raise
    except Exception as e:
        result["error"] = f"definition: {e}"
        return result

    # ── Fase 1: estática ──
    defined = collect_defined_vars(definition, group_vars)
    used = collect_used_refs(definition)

    # Tasks de tokenización presentes en la definición
    for env in definition.get("environments", []) or []:
        stage = env.get("name", "?")
        for task, _kind in iter_env_tasks(env):
            if is_replacetokens_task(task):
                inputs = task.get("inputs") or {}
                result["tokenization_tasks"].append({
                    "stage": stage,
                    "task": task.get("name") or task.get("displayName") or "?",
                    "targetFiles": inputs.get("targetFiles", ""),
                    "tokenPattern": (inputs.get("tokenPattern")
                                     or inputs.get("tokenPrefix", "")),
                })

    # ── Fase 2: último release efectivo del stage + logs ──
    release_var_names: Set[str] = set()
    if not args.no_logs or True:
        # release.variables se usa siempre para 'in_release'; los logs solo
        # si no hay --no-logs
        try:
            if args.all_stages:
                rel = last_release_overall(client, summary["id"])
                effective_envs = [rel] if rel else []
            else:
                def_env = find_stage_env(definition, args.stage_name)
                if not def_env:
                    result["error"] = (
                        f"stage '{args.stage_name}' no existe en la "
                        f"definición")
                    rel = None
                    effective_envs = []
                else:
                    effective = find_effective_deployments(
                        client, summary["id"], def_env["id"], top=10, limit=1)
                    rel = None
                    effective_envs = []
                    if effective:
                        rid = effective[0].get("release", {}).get("id")
                        rel = get_release(client, rid)
                        effective_envs = [def_env]
        except SystemExit:
            raise
        except Exception as e:
            result["error"] = f"release: {e}"
            rel = None
            effective_envs = []

        if rel:
            result["release_id"] = rel.get("id")
            result["release_name"] = rel.get("name", "")
            result["release_created"] = rel.get("createdOn", "")
            release_var_names = release_variable_names(rel)

            if not args.no_logs:
                target_envs = (rel.get("environments", [])
                               if args.all_stages
                               else [find_release_env(rel, effective_envs[0])]
                               if effective_envs else [])
                for renv in target_envs:
                    if not renv:
                        continue
                    logs = download_tokenization_logs(
                        client, rel, renv, args.task_patterns)
                    result["token_logs"].extend(sorted(logs.keys()))
                    scan = scan_logs_for_tokens(logs)
                    result["unrendered_tokens"].extend(scan["unrendered"])
                    result["vars_not_found"].extend(scan["not_found"])
        else:
            if not result["error"]:
                result["error"] = ("sin release efectivo "
                                   f"en '{args.stage_name}'")

    # ── Clasificación ──
    cls = classify_variables(defined, used, release_var_names)
    result["variables"] = (cls["used_vars"] + cls["unused_vars"]
                           + cls["group_unused_vars"])
    result["defined_count"] = len(defined)
    result["used_count"] = len(cls["used_vars"])
    result["unused_count"] = len(cls["unused_vars"])
    result["group_unused_count"] = len(cls["group_unused_vars"])
    result["unresolved_refs"] = cls["unresolved_refs"]
    result["used_ref_names"] = cls["used_ref_names"]

    # ── Findings ──
    findings = result["findings"]

    if cls["unresolved_refs"]:
        names = ", ".join(x["name"] for x in cls["unresolved_refs"][:8])
        findings.append({
            "severity": "MEDIUM", "rule": "UNRESOLVED_REFS",
            "detail": f"{len(cls['unresolved_refs'])} referencia(s) usadas "
                      f"sin definición (render literal en runtime): {names}",
        })
    if cls["unused_vars"]:
        names = ", ".join(
            f"{x['name']} ({x['scope']})" for x in cls["unused_vars"][:8])
        findings.append({
            "severity": "LOW", "rule": "UNUSED_VARS",
            "detail": f"{len(cls['unused_vars'])} variable(s) definidas "
                      f"sin uso en la definición: {names}",
        })
    if result["unrendered_tokens"]:
        toks = ", ".join(t["token"] for t in result["unrendered_tokens"][:8])
        findings.append({
            "severity": "MEDIUM", "rule": "UNRENDERED_TOKENS",
            "detail": f"{len(result['unrendered_tokens'])} token(s) sin "
                      f"renderizar en logs del último release: {toks}",
        })
    if result["vars_not_found"]:
        names = ", ".join(v["var"] for v in result["vars_not_found"][:8])
        findings.append({
            "severity": "MEDIUM", "rule": "VAR_NOT_FOUND",
            "detail": f"Variable(s) no encontradas por tokenización en el "
                      f"último release: {names}",
        })
    if not result["tokenization_tasks"] and not args.no_logs:
        findings.append({
            "severity": "INFO", "rule": "NO_TOKENIZATION_TASK",
            "detail": "Sin task Replace Tokens en la definición (la "
                      "tokenización puede estar en scripts inline).",
        })
    if cls["group_unused_vars"]:
        findings.append({
            "severity": "INFO", "rule": "UNUSED_GROUP_VARS",
            "detail": f"{len(cls['group_unused_vars'])} variable(s) de "
                      f"groups linkeados sin uso (sección aparte).",
        })
    if not result["token_logs"] and not args.no_logs and rel:
        findings.append({
            "severity": "INFO", "rule": "NO_TOKENIZATION_LOGS",
            "detail": "Ninguna task del último release produjo log de "
                      "tokenización/manifiesto para el patrón dado.",
        })

    result["severity"] = min(
        (f["severity"] for f in findings),
        key=lambda s: SEV_ORDER.get(s, 9), default="NONE")
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# REPORTE CONSOLA
# ═══════════════════════════════════════════════════════════════════════════════

def _mask(row: Dict) -> str:
    """Valor para mostrar: (secret) si isSecret, truncado a 40 chars."""
    if row.get("isSecret"):
        return "(secret)"
    v = str(row.get("value") or "")
    return v[:37] + "..." if len(v) > 40 else v


def _print_line(*args):
    if console:
        console.print(*args)
    else:
        import re as _re
        print(_re.sub(r"\[/?[a-zA-Z][^\]]*\]", "", " ".join(
            str(a) for a in args)))


def print_result(r: Dict):
    """Panel Rich por pipeline (o texto plano sin rich)."""
    sev = r.get("severity", "NONE")
    style = SEV_STYLE.get(sev, "white")
    head = (f"[bold]{r['definition_name']}[/] (def {r['definition_id']})"
            f"  [{style}]{sev}[/]")
    if console:
        console.print(Panel(head, expand=False))
    else:
        print(f"\n{r['definition_name']} (def {r['definition_id']}) [{sev}]")

    if r.get("error"):
        _print_line(f"  [red]error: {r['error']}[/]")

    _print_line(
        f"  Definidas: {r['defined_count']}  ·  Usadas: {r['used_count']}  ·  "
        f"Sin uso: {r['unused_count']}  ·  Group sin uso: "
        f"{r['group_unused_count']}")
    if r.get("release_id"):
        _print_line(
            f"  Último release: #{r['release_id']} {r['release_name']} "
            f"({str(r.get('release_created') or '')[:10]})")

    unused = [v for v in r["variables"] if not v["used"]
              and not v["scope"].startswith("group:")]
    if unused and console:
        t = Table(box=box.SIMPLE, show_edge=False, pad_edge=False)
        t.add_column("Variable", style="bold")
        t.add_column("Scope", style="cyan")
        t.add_column("Valor", overflow="fold")
        t.add_column("En release", justify="center")
        for v in unused[:15]:
            t.add_row(v["name"], v["scope"], _mask(v),
                      "✓" if v.get("in_release") else "—")
        if len(unused) > 15:
            t.add_row(f"… +{len(unused) - 15}", "", "", "")
        console.print(t)
    elif unused:
        for v in unused:
            print(f"  - {v['name']} ({v['scope']}) = {_mask(v)}")

    for u in r["unresolved_refs"][:8]:
        loc = u["locations"][0] if u["locations"] else "?"
        _print_line(f"  [yellow]ref sin def:[/] {u['name']}  ({loc})")
    for t_ in r["unrendered_tokens"][:8]:
        _print_line(f"  [yellow]sin renderizar:[/] {t_['token']} "
                    f"({t_['log']})")
    for v_ in r["vars_not_found"][:8]:
        _print_line(f"  [yellow]not found:[/] {v_['var']} ({v_['log']})")

    for f_ in r["findings"]:
        st = SEV_STYLE.get(f_["severity"], "white")
        _print_line(f"  [{st}]{f_['severity']:<7}[/] {f_['rule']}: "
                    f"{f_['detail']}")


def _is_skip(r: Dict) -> bool:
    return bool(r.get("error")) and not r["variables"]


def print_summary(results: List[Dict], min_sev: str = "NONE"):
    if not results:
        return
    threshold = SEV_ORDER.get(min_sev, 5)
    rows = [r for r in results
            if SEV_ORDER.get(r.get("severity", "NONE"), 9) <= threshold]

    if console:
        t = Table(title="Resumen — CD Variable Audit", box=box.SIMPLE)
        t.add_column("Definition", style="bold")
        t.add_column("Sev", justify="center")
        t.add_column("Def", justify="right")
        t.add_column("Usadas", justify="right")
        t.add_column("SinUso", justify="right")
        t.add_column("GrpSinUso", justify="right")
        t.add_column("RefsRotas", justify="right")
        t.add_column("TokSinRender", justify="right")
        t.add_column("NotFound", justify="right")
        t.add_column("Release", justify="right")
        for r in rows:
            sev = r.get("severity", "NONE")
            t.add_row(
                f"{r['definition_name'][:40]} ({r['definition_id']})",
                f"[{SEV_STYLE.get(sev, 'white')}]{sev}[/]",
                str(r["defined_count"]), str(r["used_count"]),
                str(r["unused_count"]), str(r["group_unused_count"]),
                str(len(r["unresolved_refs"])),
                str(len(r["unrendered_tokens"])),
                str(len(r["vars_not_found"])),
                str(r.get("release_id") or "—"),
            )
        console.print(t)
    else:
        print("\n=== Resumen ===")
        for r in rows:
            print(f"  {r['definition_id']:>6} {r.get('severity', 'NONE'):<8} "
                  f"def={r['defined_count']} used={r['used_count']} "
                  f"unused={r['unused_count']} "
                  f"unresolved={len(r['unresolved_refs'])} "
                  f"unrendered={len(r['unrendered_tokens'])} "
                  f"{r['definition_name'][:40]}")


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORT (CSV extra; JSON+HTML siempre vía write_default_reports)
# ═══════════════════════════════════════════════════════════════════════════════

_CSV_HEADER = ["DEFINITION_ID", "PIPELINE", "RELEASE_ID",
               "VARIABLE", "SCOPE", "VALUE", "SECRET",
               "USED_IN_DEF", "USAGE_COUNT", "IN_RELEASE",
               "STATE", "NOTES"]


def export_row_tuples(results: List[Dict]) -> List[List]:
    """Filas planas (variables + refs rotas + tokens) para CSV/Excel."""
    rows: List[List] = []
    for r in results:
        for v in r["variables"]:
            if v["used"]:
                state = "OK"
            elif v["scope"].startswith("group:"):
                state = "GROUP_UNUSED"
            else:
                state = "UNUSED"
            rows.append([
                r["definition_id"], r["definition_name"],
                r.get("release_id") or "",
                v["name"], v["scope"], _mask(v),
                "1" if v["isSecret"] else "",
                "1" if v["used"] else "",
                len(v.get("usage", [])),
                "1" if v.get("in_release") else "",
                state, "; ".join(v.get("usage", [])[:3])])
        for u in r["unresolved_refs"]:
            rows.append([
                r["definition_id"], r["definition_name"],
                r.get("release_id") or "",
                u["name"], "REF", "", "", "1",
                len(u["locations"]), "", "UNRESOLVED",
                "; ".join(u["locations"][:3])])
        for t_ in r["unrendered_tokens"]:
            rows.append([
                r["definition_id"], r["definition_name"],
                r.get("release_id") or "",
                t_["token"], "TOKEN", "", "", "", "",
                "", "UNRENDERED", t_["log"]])
        for v_ in r["vars_not_found"]:
            rows.append([
                r["definition_id"], r["definition_name"],
                r.get("release_id") or "",
                v_["var"], "TOKEN", "", "", "", "",
                "", "NOT_FOUND", v_["log"]])
    return rows


def export_results(results: List[Dict], fmt: str,
                   org: str = "", project: str = "") -> List[Path]:
    out_dir = resolve_outcome_dir()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    paths: List[Path] = []

    if fmt in ("json", "both", "all"):
        p = out_dir / f"cd_variable_audit_{ts}.json"
        p.write_text(json.dumps(results, indent=2, ensure_ascii=False,
                                default=str), encoding="utf-8")
        paths.append(p)
    if fmt in ("csv", "both", "all"):
        import csv as _csv
        p = out_dir / f"cd_variable_audit_{ts}.csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = _csv.writer(f, delimiter=";")
            w.writerow(_CSV_HEADER)
            w.writerows(export_row_tuples(results))
        paths.append(p)
    if fmt in ("excel", "xlsx", "all"):
        try:
            import pandas as pd
            p = out_dir / f"cd_variable_audit_{ts}.xlsx"
            df = pd.DataFrame(export_row_tuples(results),
                              columns=_CSV_HEADER)
            df.to_excel(p, index=False, engine="openpyxl",
                        sheet_name="Variables")
            paths.append(p)
        except ImportError:
            if console:
                console.print("[yellow]⚠ pandas/openpyxl no instalados "
                              "— .xlsx omitido[/]")
    if fmt in ("html", "all"):
        p = out_dir / f"cd_variable_audit_{ts}.html"
        p.write_text(build_html_report(results, org=org, project=project),
                     encoding="utf-8")
        paths.append(p)
    return paths


# ═══════════════════════════════════════════════════════════════════════════════
# HTML REPORT
# ═══════════════════════════════════════════════════════════════════════════════

_SEV_CSS = {"CRITICAL": "#7f1d1d", "HIGH": "#b91c1c", "MEDIUM": "#b45309",
            "LOW": "#1d4ed8", "INFO": "#6b7280", "NONE": "#15803d"}


def _esc(s) -> str:
    return _html.escape(str(s if s is not None else ""))


def build_html_report(results: List[Dict], org: str = "",
                      project: str = "") -> str:
    total_vars = sum(r["defined_count"] for r in results)
    total_used = sum(r["used_count"] for r in results)
    total_unused = sum(r["unused_count"] for r in results)
    total_unres = sum(len(r["unresolved_refs"]) for r in results)
    total_unren = sum(len(r["unrendered_tokens"]) for r in results)
    total_nf = sum(len(r["vars_not_found"]) for r in results)

    cards = (
        f"<div class='card'><h3>Pipelines</h3><div class='value'>{len(results)}</div></div>"
        f"<div class='card'><h3>Variables</h3><div class='value'>{total_vars}</div></div>"
        f"<div class='card'><h3>Usadas</h3><div class='value'>{total_used}</div></div>"
        f"<div class='card'><h3>Sin uso</h3><div class='value warn'>{total_unused}</div></div>"
        f"<div class='card'><h3>Refs rotas</h3><div class='value warn'>{total_unres}</div></div>"
        f"<div class='card'><h3>Tokens s/render</h3><div class='value warn'>{total_unren}</div></div>"
        f"<div class='card'><h3>Vars not found</h3><div class='value warn'>{total_nf}</div></div>"
    )

    sections = []
    for r in results:
        sev = r.get("severity", "NONE")
        color = _SEV_CSS.get(sev, "#374151")
        parts = [
            f"<details {'open' if sev in ('CRITICAL', 'HIGH', 'MEDIUM') else ''}>",
            f"<summary><b>{_esc(r['definition_name'])}</b> "
            f"(def {r['definition_id']}) "
            f"<span class='sev' style='background:{color}'>{sev}</span> "
            f"<span class='small'>def={r['defined_count']} "
            f"usadas={r['used_count']} sinuso={r['unused_count']} "
            f"refs={len(r['unresolved_refs'])} "
            f"tokens={len(r['unrendered_tokens'])}"
            + (f" · release #{r['release_id']}" if r.get("release_id") else "")
            + "</span></summary>",
        ]
        if r.get("error"):
            parts.append(f"<p class='err'>error: {_esc(r['error'])}</p>")

        if r["variables"]:
            rows = []
            for v in sorted(r["variables"],
                            key=lambda x: (x["used"], x["scope"], x["name"].lower())):
                state = ("OK" if v["used"] else
                         "GROUP_UNUSED" if v["scope"].startswith("group:")
                         else "UNUSED")
                css = {"OK": "#15803d", "UNUSED": "#b45309",
                       "GROUP_UNUSED": "#6b7280"}[state]
                usage = _esc("; ".join(v.get("usage", [])[:2]))
                rows.append(
                    f"<tr><td>{_esc(v['name'])}</td>"
                    f"<td>{_esc(v['scope'])}</td>"
                    f"<td class='mono'>{_esc(_mask(v))}</td>"
                    f"<td style='color:{css}'>{state}</td>"
                    f"<td>{'✓' if v.get('in_release') else ''}</td>"
                    f"<td class='small'>{usage}</td></tr>")
            parts.append(
                "<h4>Variables</h4><table><tr><th>Nombre</th><th>Scope</th>"
                "<th>Valor</th><th>Estado</th><th>Rel</th><th>Uso</th></tr>"
                + "".join(rows) + "</table>")

        if r["unresolved_refs"]:
            items = "".join(
                f"<li><b>{_esc(u['name'])}</b> — "
                f"{_esc('; '.join(u['locations'][:2]))}</li>"
                for u in r["unresolved_refs"])
            parts.append(f"<h4>Referencias sin definición</h4><ul>{items}</ul>")
        if r["unrendered_tokens"]:
            items = "".join(
                f"<li><b>{_esc(t_['token'])}</b> ({_esc(t_['kind'])}) "
                f"en <i>{_esc(t_['log'])}</i></li>"
                for t_ in r["unrendered_tokens"])
            parts.append(f"<h4>Tokens sin renderizar</h4><ul>{items}</ul>")
        if r["vars_not_found"]:
            items = "".join(
                f"<li><b>{_esc(v_['var'])}</b> en "
                f"<i>{_esc(v_['log'])}</i></li>"
                for v_ in r["vars_not_found"])
            parts.append(f"<h4>Variables not found (tokenización)</h4>"
                         f"<ul>{items}</ul>")
        if r["findings"]:
            items = "".join(
                f"<li><span class='sev' style='background:"
                f"{_SEV_CSS.get(f_['severity'], '#374151')}'>"
                f"{f_['severity']}</span> {_esc(f_['rule'])}: "
                f"{_esc(f_['detail'])}</li>"
                for f_ in r["findings"])
            parts.append(f"<h4>Findings</h4><ul>{items}</ul>")
        parts.append("</details>")
        sections.append("".join(parts))

    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<title>CD Variable Audit</title>
<style>
 body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#111827}}
 .card{{display:inline-block;background:#f3f4f6;border-radius:8px;
   padding:12px 20px;margin:4px;min-width:110px;text-align:center}}
 .card h3{{margin:0;font-size:12px;color:#6b7280;text-transform:uppercase}}
 .value{{font-size:26px;font-weight:700}}
 .value.warn{{color:#b45309}}
 .sev{{color:#fff;border-radius:4px;padding:1px 7px;font-size:11px}}
 table{{border-collapse:collapse;width:100%;margin:8px 0;font-size:12px}}
 th,td{{border:1px solid #e5e7eb;padding:4px 8px;text-align:left;
   vertical-align:top}}
 th{{background:#f9fafb}}
 .mono{{font-family:Consolas,monospace}}
 .small{{color:#6b7280;font-size:11px}}
 .err{{color:#b91c1c}}
 details{{margin:10px 0;border:1px solid #e5e7eb;border-radius:6px;
   padding:8px 12px}}
 summary{{cursor:pointer}}
</style></head><body>
<h1>CD Variable Audit — uso y tokenización</h1>
<p class="small">{_esc(org)}/{_esc(project)} · generado {datetime.now():%Y-%m-%d %H:%M}</p>
<div>{cards}</div>
{''.join(sections)}
</body></html>"""


# ═══════════════════════════════════════════════════════════════════════════════
# ARGUMENTOS + MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def get_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Auditoría de variables en pipelines CD: definidas vs "
                    "usadas vs tokenización del manifiesto (último release).")
    p.add_argument("--pat", default="", help="Azure DevOps PAT (o azdo.pat en config.json)")
    p.add_argument("--org", default="", help="Organización AzDO")
    p.add_argument("--project", default="", help="Proyecto AzDO")
    p.add_argument(
        "--definition-ids", default="all",
        help="'all' | un ID | lista 'id1,id2' | substring de nombre "
             "(coma-separados, mezclables)")
    p.add_argument("--stage-name", default=DEFAULT_STAGE,
                   help=f"Stage cuyos logs se auditan (default: {DEFAULT_STAGE})")
    p.add_argument("--all-stages", action="store_true",
                   help="Auditar logs de TODOS los environments del último "
                        "release (ignora --stage-name)")
    p.add_argument("--task-patterns", default=DEFAULT_TASK_PATTERNS,
                   help="Regex (|) para matchear tasks cuyos logs se "
                        f"analizan. Default: {DEFAULT_TASK_PATTERNS}")
    p.add_argument("--no-logs", action="store_true",
                   help="Solo análisis estático de la definición (sin "
                        "descargar logs del release)")
    p.add_argument("--output",
                   choices=["json", "csv", "html", "excel", "xlsx",
                            "both", "all"], default="",
                   help="Exportar a outcome/ (both=json+csv, "
                        "all=json+csv+html+excel)")
    p.add_argument("--threads", type=int, default=4,
                   help="Pipelines en paralelo (default: 4)")
    p.add_argument("--severity", choices=list(SEV_ORDER), default="NONE",
                   help="Solo mostrar pipelines con severidad >= N en el "
                        "resumen")
    p.add_argument("--show-skipped", action="store_true",
                   help="Muestra panel por pipeline omitido (error sin "
                        "variables); por defecto se resumen en conteos")
    p.add_argument("--debug", action="store_true")
    return p.parse_args()


def main() -> int:
    args = get_args()
    org, project, pat = get_azdo_params(args)
    client = AzdoClient(org, project, pat)

    try:
        re.compile(args.task_patterns, re.IGNORECASE)
    except re.error as e:
        print(f"ERROR: --task-patterns inválido: {e}")
        return 1

    if console:
        console.print(f"[bold cyan]CD Variable Audit[/] — {org}/{project} "
                      f"— stage '{args.stage_name}'"
                      + (" — all-stages" if args.all_stages else "")
                      + (" — sin logs" if args.no_logs else ""))

    numeric = selector_all_numeric(args.definition_ids)
    if numeric:
        defs = []
        for tid in numeric:
            d = fetch_definition_by_id(client, tid)
            if d:
                defs.append(d)
            else:
                (console.print if console else print)(
                    f"  [yellow]definition {tid} no encontrada en AzDO[/]")
        selected = defs
    else:
        defs = list_release_definitions(client, args.debug)
        selected = select_definitions(defs, args.definition_ids)
    for tid in missing_numeric_tokens(args.definition_ids, defs):
        d = fetch_definition_by_id(client, tid)
        if d:
            selected.append(d)
            if console:
                console.print(
                    f"  [dim]definition {tid} recuperada por GET directo[/]")
        else:
            (console.print if console else print)(
                f"  [yellow]definition {tid} no encontrada en AzDO[/]")
    if not selected:
        (console.print if console else print)(
            f"Sin definitions que matcheen '{args.definition_ids}'.")
        return 1

    group_vars = fetch_variable_groups(client, org, project)
    if console:
        console.print(f"[dim]{len(selected)} pipeline(s) a analizar · "
                      f"{len(group_vars)} variable groups[/]")

    results: List[Dict] = []
    skipped: List[Dict] = []
    with ThreadPoolExecutor(max_workers=max(1, args.threads)) as ex:
        futs = {ex.submit(analyze_definition, client, d, args, group_vars): d
                for d in selected}
        for fut in as_completed(futs):
            r = fut.result()
            results.append(r)
            if not args.show_skipped and _is_skip(r):
                skipped.append(r)
            else:
                print_result(r)

    if skipped:
        (console.print if console else print)(
            f"Omitidos: {len(skipped)} pipeline(s) con error "
            f"(--show-skipped para detalle)")

    results.sort(key=lambda r: (SEV_ORDER.get(r.get("severity", "NONE"), 9),
                                -r["unused_count"]))
    print_summary(results, args.severity)

    # ── Salida por defecto: JSON + HTML en outcome/ ──
    try:
        from azdo_default_export import write_default_reports
        rows = []
        for r in results:
            rows.append({
                "definition_id": r["definition_id"],
                "pipeline": r["definition_name"],
                "severity": r.get("severity", "NONE"),
                "release_id": r.get("release_id") or "",
                "defined": r["defined_count"], "used": r["used_count"],
                "unused": r["unused_count"],
                "group_unused": r["group_unused_count"],
                "unresolved_refs": len(r["unresolved_refs"]),
                "unrendered_tokens": len(r["unrendered_tokens"]),
                "vars_not_found": len(r["vars_not_found"]),
                "error": r.get("error", ""),
            })
        write_default_reports(
            "cd_variable_audit", __version__, rows,
            metadata={"full_results": results},
            summary={
                "Pipelines": len(results),
                "Variables": sum(r["defined_count"] for r in results),
                "Sin uso": sum(r["unused_count"] for r in results),
                "Refs rotas": sum(len(r["unresolved_refs"]) for r in results),
                "Tokens s/render": sum(len(r["unrendered_tokens"])
                                       for r in results),
            },
            organization=args.org or org, project=args.project or project,
            title="CD Variable Audit", excel=True)
    except Exception:
        pass

    # CSV siempre por defecto en outcome/ (detalle por variable)
    for p in export_results(results, "csv", org, project):
        (console.print if console else print)(f"Exportado: {p}")

    if args.output:
        paths = export_results(results, args.output, org, project)
        for p in paths:
            (console.print if console else print)(f"Exportado: {p}")

    worst = min((SEV_ORDER.get(r.get("severity", "NONE"), 9) for r in results),
                default=9)
    return 2 if worst <= SEV_ORDER["MEDIUM"] else 0


if __name__ == "__main__":
    sys.exit(main())
