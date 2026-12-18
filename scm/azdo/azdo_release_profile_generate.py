# -*- coding: utf-8 -*-
"""Release Profile Generator — opción 56 azdo.

Genera un ``profile_<app>.yaml`` (formato docs/checking_nota/profile_api_
template.yaml) a partir de un Release ID real: analiza variables, stages,
tasks, artifacts, stage Validator y estructura de properties del release
"golden" y emite el perfil DevSecOps que luego evalúa la opción 57
(`azdo_release_profile_check.py`).

Uso:
    python azdo_release_profile_generate.py --release-id 65385
    python azdo_release_profile_generate.py --release-id 65385 \
        --profile-id oms-api --title "OMS API" \
        --out scm/azdo/profiles/oms-api.yaml
    python azdo_release_profile_generate.py --interactive

Salida: outcome/profile_<slug>_<ts>.yaml con el perfil inferido y un
resumen en consola (checks por sección, fixes automatizables, warnings
de ambigüedad que requieren decisión humana).
"""

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

import yaml
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

BASE_DIR = Path(__file__).resolve().parent          # scm/azdo
SCM_ROOT = BASE_DIR.parent                          # scm/

# Reuso del cliente/config del remediator (mismo directorio)
try:
    from scm.azdo.scm_inspection_remediator import (
        AzdoClient, get_azdo_params, resolve_outcome_dir,
        EXCLUDED_RELEASE_SCOPE_STAGES,
    )
except ImportError:
    sys.path.insert(0, str(BASE_DIR))
    from scm_inspection_remediator import (
        AzdoClient, get_azdo_params, resolve_outcome_dir,
        EXCLUDED_RELEASE_SCOPE_STAGES,
    )

# Reuso de extractores de release del diagnóstico (opción 50)
try:
    from scm.azdo.azdo_release_diagnostic import (
        extract_artifacts, classify_git_artifacts, is_properties_artifact,
        stage_env_any,
    )
except ImportError:
    from azdo_release_diagnostic import (
        extract_artifacts, classify_git_artifacts, is_properties_artifact,
        stage_env_any,
    )

__version__ = "1.0.0"
__author__ = "Harold Adrian"

console = Console()

_UTF8 = "utf" in ((getattr(sys.stdout, "encoding", "") or "").lower())
ICON_OK = "✅" if _UTF8 else "[OK]"
ICON_WARN = "⚠" if _UTF8 else "!"
ICON_DOC = "📄" if _UTF8 else ">>"

SEV_STYLE = {"HIGH": "bold red", "MEDIUM": "yellow", "LOW": "cyan"}

# ---------------------------------------------------------------------------
# Heurísticas de inferencia
# ---------------------------------------------------------------------------

# Nombres de variable que sugieren secreto (mismo patrón de la opción 54 +
# 'secret' del remediator)
_SECRET_NAME_RX = re.compile(
    r"PASS|PASSWORD|PWD|TOKEN|API|KEY|USER|GSA|KSA|SECRET|CRED", re.I)

# Variables "distintivas" que identifican la familia del pipeline
_DISTINCTIVE_VAR_RX = re.compile(
    r"gke|ksa|secret|artifact\.|secure_file|nameSpace", re.I)

# Stages de infraestructura: los exentos del remediator + rollback/dispatcher
# por nombre (los funcionales son los que despliegan la app)
def _is_infra_stage(name: str) -> bool:
    n = (name or "").strip().lower()
    return (n in EXCLUDED_RELEASE_SCOPE_STAGES
            or "rollback" in n
            or n.startswith(("dispach", "dispatch", "rollback")))


# Tokens "distintivos" del nombre del pipeline → id/regex del perfil
_RUNTIME_RX = re.compile(
    r"springboot|java|dotnet|netcore|node|angular|react|python|php|golang|"
    r"api|ms|microservice|function|lambda", re.I)
_CLOUD_RX = re.compile(r"^(gcp|aws|azure|azdo)$", re.I)
_CD_RX = re.compile(r"^(cd|ci|pipeline|release|deploy)$", re.I)


def pipeline_name(rel: dict) -> str:
    """Nombre del pipeline CD desde el release."""
    return ((rel.get("releaseDefinition") or {}).get("name")
            or rel.get("releaseDefinitionName")
            or rel.get("name") or "unknown")


def profile_slug(pipe_name: str) -> tuple:
    """(profile_id, regex de match) a partir del nombre del pipeline.

    Toma los tokens "distintivos" (runtime/team/cloud) del nombre — p.ej.
    'di-com-…-springboot-java-21-OMS-GCP-CD' → ('springboot-java-21-oms-gcp',
    '(?i)springboot.*java.21.*OMS.*GCP')."""
    tokens = [t for t in re.split(r"[^A-Za-z0-9.]+", pipe_name) if t]
    distinctive = []
    for t in tokens:
        if _CD_RX.match(t):
            continue
        if t.isdigit() and distinctive:
            # número de versión que sigue a un token distintivo (java-21 → 21)
            distinctive.append(t)
        elif (_RUNTIME_RX.search(t) or _CLOUD_RX.match(t)
                or t.isupper() and len(t) >= 3):
            distinctive.append(t)
    if not distinctive:
        distinctive = tokens[-4:] or ["app"]
    profile_id = "-".join(distinctive).lower().replace(".", "-")
    regex = "(?i)" + ".*".join(re.escape(t) for t in distinctive)
    return profile_id, regex


def _secret_names(names):
    """Vars cuyo nombre sugiere secreto."""
    return [n for n in names if _SECRET_NAME_RX.search(n)]


def _var_entry_value(v):
    """Valor de un entry de variable AzDO (dict {value} o str)."""
    if isinstance(v, dict):
        return v.get("value")
    return v


def _var_is_secret(v) -> bool:
    return bool(isinstance(v, dict) and v.get("isSecret"))


def collect_context(rel: dict, validator_names=("Validator", "Validador")):
    """Normaliza el release en el contexto que consume la inferencia."""
    envs = rel.get("environments") or []
    all_names = [e.get("name", "") for e in envs]
    functional = [n for n in all_names if not _is_infra_stage(n)]

    # Variables por stage (solo funcionales)
    env_vars = {}
    for e in envs:
        name = e.get("name", "")
        if _is_infra_stage(name):
            continue
        env_vars[name] = e.get("variables") or {}

    # Tasks por stage funcional (deployPhasesSnapshot)
    stage_tasks = {}
    for e in envs:
        name = e.get("name", "")
        if _is_infra_stage(name):
            continue
        tasks = []
        for ph in e.get("deployPhasesSnapshot", []) or []:
            for wt in ph.get("workflowTasks", []) or []:
                inputs = wt.get("inputs") or {}
                tasks.append({
                    "name": wt.get("name") or wt.get("taskId", ""),
                    "enabled": wt.get("enabled", True),
                    "script": inputs.get("script") or "",
                    "inputs": inputs,
                })
        stage_tasks[name] = tasks

    _, git_arts = extract_artifacts(rel)
    classified = classify_git_artifacts(git_arts)
    props_art = next((a for a in git_arts if is_properties_artifact(a)), None)
    validator_env, _ = stage_env_any(rel, list(validator_names))
    validator_stage = (validator_env or {}).get("name")

    return {
        "release": rel,
        "pipeline_name": pipeline_name(rel),
        "definition_id": (rel.get("releaseDefinition") or {}).get("id"),
        "release_id": rel.get("id"),
        "rel_vars": rel.get("variables") or {},
        "env_vars": env_vars,
        "functional": functional,
        "stage_tasks": stage_tasks,
        "validator_stage": validator_stage,
        "validator_names": list(validator_names),
        "has_properties_art": bool(props_art),
        "git_arts": git_arts,
        "classified_arts": classified,
    }


# ---------------------------------------------------------------------------
# Inferencia de checks
# ---------------------------------------------------------------------------

HIGH_VAR_RX = re.compile(
    r"secure|cluster|project|namespace|serviceaccount|db_|baseurl", re.I)
_INLINE_LIMIT = 1000
_EXTERNAL_CMD_RX = re.compile(
    r"\b(curl|wget|iwr|Invoke-WebRequest|Invoke-RestMethod)\b")
_TASK_BEFORE_RX = r"(?i)valid|properties"
_TASK_AFTER_RX = r"(?i)deploy|apply|kubectl"


def _check(cid, title, severity, category, rule, source, args,
           assert_, fix):
    return {"id": cid, "title": title, "severity": severity,
            "category": category, "rule": rule, "source": source,
            "args": args, "assert": assert_, "fix": fix}


def infer_checks(ctx):
    """Genera checks[] + warnings[] a partir del contexto del release."""
    checks, warnings = [], []
    functional = ctx["functional"]
    rel_vars = ctx["rel_vars"]
    env_vars = ctx["env_vars"]
    n = {"var": 0, "env": 0, "sec": 0, "val": 0, "art": 0,
         "prop": 0, "tsk": 0, "ins": 0, "cmp": 0, "fol": 0}

    def _nid(prefix):
        n[prefix] += 1
        return f"GEN-{prefix.upper()}-{n[prefix]:03d}"

    # ── A. Variables a nivel release ──
    for name, v in sorted(rel_vars.items()):
        val = _var_entry_value(v)
        sev = "HIGH" if HIGH_VAR_RX.search(name) else "MEDIUM"
        if val in (None, ""):
            warnings.append(f"{name}: vacía en el release origen — "
                            "no generada (definir si el perfil debe exigirla)")
            continue
        checks.append(_check(
            _nid("var"), f"{name} definida y no vacía", sev,
            "variables", "STAGE_VARIABLES", "release_variable",
            {"name": name}, {"operator": "not_empty"},
            {"action": "set_variable", "scope": "release"}))
    if rel_vars:
        checks.append(_check(
            _nid("var"), "Ninguna variable 'settable at release time'",
            "MEDIUM", "variables", "RULE_5_OVERRIDE", "release_variable",
            {"flag": "allowOverride"}, {"operator": "none_true"},
            {"action": "block_override"}))

    # ── B. Variables por environment ──
    union = {}
    for stg, vars_ in env_vars.items():
        for name, v in (vars_ or {}).items():
            union.setdefault(name, {})[stg] = v
    for name, by_stage in sorted(union.items()):
        missing = [s for s in functional if s not in by_stage]
        if missing:
            warnings.append(
                f"{name}: presente solo en "
                f"{sorted(by_stage)} — falta en {missing}; no generada "
                "(¿paridad esperada o per-env?)")
            continue
        vals = {_var_entry_value(v) for v in by_stage.values()}
        is_secret_var = bool(_SECRET_NAME_RX.search(name))
        sev = "HIGH" if HIGH_VAR_RX.search(name) or is_secret_var \
            else "MEDIUM"
        if is_secret_var:
            checks.append(_check(
                _nid("sec"), f"{name} marcada isSecret en los stages",
                "HIGH", "secrets", "RULE_1_SECRET", "env_variable",
                {"name": name, "stages": "functional"},
                {"operator": "is_secret_all"},
                {"action": "mark_secret"}))
            continue
        args = {"name": name, "stages": "functional"}
        if len(vals) == 1 and "" not in vals and None not in vals:
            op = "same_across_stages"
            title = f"{name} con el mismo valor en todos los stages"
        else:
            op = "not_empty_all"
            title = f"{name} presente en todos los stages funcionales"
        checks.append(_check(
            _nid("env"), title, sev, "env_variables", "STAGE_VARIABLES",
            "env_variable", args, {"operator": op},
            {"action": "parity_variable"}))

    # ── C. Stage Validator ──
    if ctx["validator_stage"]:
        checks.append(_check(
            _nid("val"), "Stage Validator presente en el release",
            "HIGH", "validator", "VAL_STAGE", "stage",
            {"names": ctx["validator_names"]},
            {"operator": "exists_any"},
            {"action": "manual",
             "hint": "La definición debe incluir stage de validación"}))
        for field, title, op, val in [
                ("validator_ran", "Validator ejecutado en el último deploy",
                 "equals", True),
                ("validator_errors", "Validator sin errores",
                 "empty", None),
                (["install_image", "prod_image"],
                 "install_image y prod_image presentes", "all_present", None)]:
            checks.append(_check(
                _nid("val"), title,
                "HIGH" if field != ["install_image", "prod_image"]
                else "MEDIUM",
                "validator", "VAL_STAGE", "validator_log",
                ({"field": field} if isinstance(field, str)
                 else {"fields": field}),
                ({"operator": op} if val is None
                 else {"operator": op, "value": val}),
                {"action": "redeploy_stage", "stage": ctx["validator_stage"]}
                if field == "validator_ran" else {"action": "manual"}))

    # ── D. Artifacts / PR ──
    if ctx["has_properties_art"]:
        checks.append(_check(
            _nid("art"), "Artifact de properties (repo git) presente",
            "HIGH", "artifacts", "STAGE_VARIABLES", "artifact",
            {"kind": "properties_git"}, {"operator": "exists"},
            {"action": "manual",
             "hint": "Agregar artifact alias del repo properties"}))
    checks.append(_check(
        _nid("art"), "Artifact build presente con PR mergeado a master",
        "HIGH", "artifacts", "BRANCH_CONFIG", "pr",
        {"field": "pr_matches"}, {"operator": "equals", "value": True},
        {"action": "manual",
         "hint": "El release debe venir de un merge a master"}))

    # ── E. Properties repo ──
    if ctx["has_properties_art"]:
        checks.append(_check(
            _nid("prop"), "Properties repo apunta a rama master",
            "MEDIUM", "properties", "PROPERTIES_REPO", "properties_repo",
            {"field": "props_branch"}, {"operator": "equals", "value": "master"},
            {"action": "manual"}))
        checks.append(_check(
            _nid("prop"), "Folder del componente con RELEASE_ID evaluable",
            "LOW", "properties", "PROPERTIES_REPO", "properties_repo",
            {"field": "props_evaluable"}, {"operator": "equals", "value": True},
            {"action": "manual"}))

    # ── F. Tasks del release (anomalías estructurales) ──
    task_sets = {s: {t["name"] for t in ts if t["enabled"] is not False}
                 for s, ts in ctx["stage_tasks"].items()}
    if task_sets and functional:
        common = set.intersection(*task_sets.values()) if task_sets else set()
        required = sorted(common)
        for tname in required[:8]:
            checks.append(_check(
                _nid("tsk"), f"Task '{tname}' presente en todos los stages",
                "MEDIUM", "tasks", "PIPELINE_TASK_REQUIRED", "stage_tasks",
                {"task_name": tname, "stages": "functional"},
                {"operator": "present_in_all"}, {"action": "manual"}))
        if len(required) > 8:
            warnings.append(
                f"{len(required) - 8} tasks comunes más no incluidas como "
                "check (cap 8) — revisar si deben exigirse")

        scripts = [len(t["script"]) for ts in ctx["stage_tasks"].values()
                   for t in ts if t["script"]]
        if scripts:
            checks.append(_check(
                _nid("tsk"), "Sin scripts inline grandes en tasks",
                "MEDIUM", "tasks", "SECURITY_SCAN", "stage_tasks",
                {"stages": "functional", "field": "inline_script_chars"},
                {"operator": "max", "value": max(_INLINE_LIMIT, max(scripts))},
                {"action": "manual",
                 "hint": "Mover el script inline a un archivo del repo"}))

        external = [t["name"] for ts in ctx["stage_tasks"].values()
                    for t in ts if _EXTERNAL_CMD_RX.search(t["script"])]
        checks.append(_check(
            _nid("tsk"), "Sin comandos externos (curl/wget/iwr) en tasks",
            "HIGH", "tasks", "SECURITY_SCAN", "stage_tasks",
            {"stages": "all", "field": "external_commands"},
            {"operator": "empty"},
            {"action": "manual",
             "hint": "curl/wget detectado — usar task nativa o secure file"}))
        if external:
            warnings.append(f"comandos externos detectados en: {external}")

        # secureFile input = variable
        for tname, stg in (
            (t["name"], s) for s, ts in ctx["stage_tasks"].items()
            for t in ts if (t["inputs"] or {}).get("secureFile")):
            sf = str(next(t for t in ctx["stage_tasks"][stg]
                          if t["name"] == tname)["inputs"]["secureFile"])
            m = re.fullmatch(r"\$\((\w+)\)", sf.strip())
            if m:
                checks.append(_check(
                    _nid("tsk"),
                    f"Tasks de descarga usan secureFile = $({m.group(1)})",
                    "HIGH", "tasks", "VAL_SECUREFILE", "stage_tasks",
                    {"task_name_regex": "(?i)secure.?file|download",
                     "input": "secureFile", "stages": "functional"},
                    {"operator": "input_equals_var", "value": m.group(1)},
                    {"action": "manual"}))
                break

        # orden validación < deploy
        if all(re.search(_TASK_BEFORE_RX, n2)
               and re.search(_TASK_AFTER_RX, n2)
               for n2 in [" ".join(t["name"] for t in ts)
                          for ts in ctx["stage_tasks"].values()]):
            checks.append(_check(
                _nid("tsk"),
                "Orden de tasks: validación ANTES del deploy",
                "LOW", "tasks", "PIPELINE_TASK_ORDER", "stage_tasks",
                {"before": _TASK_BEFORE_RX, "after": _TASK_AFTER_RX,
                 "stages": "functional"},
                {"operator": "ordered_before"}, {"action": "manual"}))

    # ── G. Alineación con reglas del inspector ──
    for rules_, title in [
            (["STAGE_VARIABLES"], "Sin violaciones STAGE_VARIABLES"),
            (["RULE_1_SECRET", "RULE_5_OVERRIDE"],
             "Sin violaciones de secretos ni overrides"),
            (["SECURITY_SCAN"], "Sin hallazgos SECURITY_SCAN")]:
        checks.append(_check(
            _nid("ins"), title, "HIGH", "inspection", rules_[0],
            "inspection_rules",
            {"rules": rules_, "stages": "functional"},
            {"operator": "no_violations"},
            {"action": "parity_variable"
             if rules_[0] == "STAGE_VARIABLES" else "manual"}))

    # ── H. Comparativo install↔rollback ──
    checks.append(_check(
        _nid("cmp"), "Tasks install y rollback idénticas",
        "MEDIUM", "comparativo", "INSTALL_ROLLBACK_PARITY", "comparativo",
        {"compare": "tasks"}, {"operator": "equals", "value": True},
        {"action": "manual"}))

    # ── I. Folio ──
    checks.append(_check(
        _nid("fol"), "Folio generable (campos requeridos presentes)",
        "LOW", "folio", "FOLIO", "folio",
        {"required": ["install_image", "prod_image", "props_repo_name"]},
        {"operator": "all_present"}, {"action": "manual"}))

    return checks, warnings


def infer_profile(ctx, profile_id=None, title=None):
    """Construye el dict del perfil YAML a partir del contexto."""
    slug, regex = profile_slug(ctx["pipeline_name"])
    pid = profile_id or slug
    checks, warnings = infer_checks(ctx)

    # match: rasgos distintivos
    match = [{"pipeline_name_regex": regex, "weight": 5,
              "reason": "tokens distintivos del nombre del pipeline"}]
    distinctive_vars = [n for n in ctx["rel_vars"]
                        if _DISTINCTIVE_VAR_RX.search(n)]
    for name in distinctive_vars[:4]:
        match.append({"variable_present": name, "weight": 2})
    if ctx["validator_stage"]:
        match.append({"has_stage_any": ctx["validator_names"], "weight": 2})
    if ctx["has_properties_art"]:
        match.append({"artifact_kind": "properties_git", "weight": 3})
    if "RELEASE_ID" in ctx["rel_vars"]:
        match.append({"release_variable_present": "RELEASE_ID", "weight": 1})

    require_stages = {}
    if ctx["validator_stage"]:
        require_stages["any_of"] = [ctx["validator_names"]]
    if ctx["functional"]:
        require_stages["functional_min"] = len(ctx["functional"])

    profile = {
        "profile": {
            "id": pid,
            "title": title or ctx["pipeline_name"],
            "version": "1.0.0",
            "schema_version": "1",
            "description": (
                f"Perfil generado desde release {ctx['release_id']} "
                f"({ctx['pipeline_name']}). Revisar/refinar antes de "
                f"publicar en scm/azdo/profiles/."),
            "owner": "SRE",
            "generated_from": {
                "release_id": ctx["release_id"],
                "definition_id": ctx["definition_id"],
                "pipeline_name": ctx["pipeline_name"],
                "date": datetime.now().strftime("%Y-%m-%d"),
                "tool": f"azdo_release_profile_generate {__version__}",
            },
        },
        "match": match,
        "require_stages": require_stages,
        "checks": checks,
    }
    if warnings:
        profile["metadata"] = {"inference_warnings": warnings}
    return profile, warnings


# ---------------------------------------------------------------------------
# Emisión
# ---------------------------------------------------------------------------

def emit_yaml(profile: dict, out_path: Path) -> Path:
    header = (
        "# ═══════════════════════════════════════════════════════════════\n"
        "# PROFILE — generado por azdo_release_profile_generate.py\n"
        "# Revisa los checks inferidos y los 'inference_warnings' antes de\n"
        "# moverlo a scm/azdo/profiles/ para uso por la opción 57.\n"
        "# ═══════════════════════════════════════════════════════════════\n")
    body = yaml.safe_dump(profile, allow_unicode=True, sort_keys=False,
                          width=120, default_flow_style=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(header + body, encoding="utf-8")
    return out_path


def _print_summary(profile: dict, warnings: list, out_path: Path):
    checks = profile["checks"]
    by_cat = {}
    by_fix = {}
    by_sev = {}
    for c in checks:
        by_cat[c["category"]] = by_cat.get(c["category"], 0) + 1
        fx = c["fix"]["action"]
        by_fix[fx] = by_fix.get(fx, 0) + 1
        by_sev[c["severity"]] = by_sev.get(c["severity"], 0) + 1

    t = Table(title="Perfil inferido", box=box.SIMPLE_HEAD,
              header_style="bold cyan")
    t.add_column("Sección")
    t.add_column("Checks", justify="right")
    for cat, n in sorted(by_cat.items()):
        t.add_row(cat, str(n))
    console.print(t)

    sev_str = "  ".join(
        f"[{SEV_STYLE.get(s, '')}]{s} {by_sev[s]}[/]"
        for s in ("HIGH", "MEDIUM", "LOW") if s in by_sev)
    console.print(f"  Severidades: {sev_str}")
    console.print(f"  Fixes: " + ", ".join(
        f"{k}×{v}" for k, v in sorted(by_fix.items())))
    if warnings:
        console.print(f"\n[yellow]{ICON_WARN} Warnings de inferencia "
                      f"(revisión humana):[/]")
        for w in warnings:
            console.print(f"  [yellow]-[/] {w}")
    console.print(f"\n[green]{ICON_OK}[/] Perfil: [bold]{out_path}[/]")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def get_args():
    p = argparse.ArgumentParser(
        prog="azdo_release_profile_generate",
        description="Genera un profile_<app>.yaml desde un Release ID.")
    p.add_argument("--release-id", type=int)
    p.add_argument("--profile-id", default="",
                   help="id del perfil (default: derivado del pipeline)")
    p.add_argument("--title", default="",
                   help="título del perfil (default: nombre del pipeline)")
    p.add_argument("--out", default="",
                   help="ruta de salida (default: outcome/profile_<slug>.yaml)")
    p.add_argument("--org", default=None)
    p.add_argument("--project", default=None)
    p.add_argument("--pat", default=None)
    p.add_argument("--validator-stage", default="Validator,Validador",
                   help="Stage(s) validador separados por coma")
    p.add_argument("--interactive", action="store_true")
    p.add_argument("--debug", action="store_true")
    return p.parse_args()


def main() -> int:
    args = get_args()
    org, project, pat = get_azdo_params(args)

    release_id = args.release_id
    if not release_id:
        release_id = input("Release ID origen del perfil: ").strip()
        if not release_id.isdigit():
            console.print("[red]Release ID inválido.[/]")
            return 1
        release_id = int(release_id)

    client = AzdoClient(org, project, pat)
    console.print(f"\n[cyan]Descargando release {release_id}...[/]")
    rel = client.get(f"/releases/{release_id}",
                     params={"api-version": "7.1",
                             "$expand": "environments,artifacts"})
    if not rel:
        console.print(f"[red]Release {release_id} no encontrado.[/]")
        return 1

    vnames = [s.strip() for s in args.validator_stage.split(",") if s.strip()]
    ctx = collect_context(rel, tuple(vnames))
    console.print(Panel(
        f"Pipeline : {ctx['pipeline_name']}\n"
        f"Release  : {rel.get('name', '')} (ID {release_id})\n"
        f"Stages   : {len(ctx['functional'])} funcionales · "
        f"validator: {ctx['validator_stage'] or '—'}",
        title="Contexto", border_style="cyan"))

    profile, warnings = infer_profile(ctx, args.profile_id or None,
                                      args.title or None)

    slug = profile["profile"]["id"]
    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = (SCM_ROOT / out_path).resolve()
    else:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = resolve_outcome_dir() / f"profile_{slug}_{ts}.yaml"
    emit_yaml(profile, out_path)
    _print_summary(profile, warnings, out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
