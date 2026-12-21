# -*- coding: utf-8 -*-
"""Release Profile Check — opción 57 azdo.

Valida un Release ID contra un perfil YAML (``scm/azdo/profiles/<id>.yaml``,
formato ``docs/checking_nota/profile_api_template.yaml``): puntúa los
perfiles disponibles con las reglas ``match`` del propio YAML, deja elegir
el candidato, evalúa los ``checks[]`` (source + args + assert) y reporta
el score de cumplimiento con la acción ``fix`` de cada falla.

Uso:
    python azdo_release_profile_check.py --release-id 65385
    python azdo_release_profile_check.py --release-id 65385 \
        --profile springboot-java21-oms-gcp
    python azdo_release_profile_check.py --release-id 65385 \
        --fix-template --target release --dry-run
    python azdo_release_profile_check.py --list-profiles
    python azdo_release_profile_check.py --release-id 65385 \
        --strict --threshold 90
    python azdo_release_profile_check.py --release-id 65385 \
        --profile oms-api --set props_branch=develop \
        --inputs overrides.yaml

Herencia y parametrización de perfiles (fase 4 del diseño):
    profile.extends: <id|ruta>   → hereda match/require_stages/inputs/checks
                                   del base; checks con mismo ``id`` se
                                   sobreescriben, los nuevos se añaden.
    inputs: {nombre: default}    → valores referenciables como
                                   ``$(input.nombre)`` en args/assert/fix;
                                   ``--set``/``--inputs`` los sobreescriben.

Exit codes: 0 = 100% cumplido · 1 = fallas solo MEDIUM/LOW · 2 = fallas
HIGH o score < --threshold · 3 = el perfil elegido no aplica al release
(precondiciones require_stages incumplidas).
"""

import argparse
import json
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
PROFILES_DIR = BASE_DIR / "profiles"

try:
    from scm.azdo.scm_inspection_remediator import (
        get_azdo_params, resolve_outcome_dir,
        EXCLUDED_RELEASE_SCOPE_STAGES, parse_log,
        generate_template, generate_release_template,
    )
except ImportError:
    sys.path.insert(0, str(BASE_DIR))
    from scm_inspection_remediator import (
        get_azdo_params, resolve_outcome_dir,
        EXCLUDED_RELEASE_SCOPE_STAGES, parse_log,
        generate_template, generate_release_template,
    )

try:
    from scm.azdo.azdo_release_diagnostic import (
        make_headers, vsrm, api_get, api_get_text,
        get_release_detail, get_repositories, find_properties_repo,
        extract_artifacts, classify_git_artifacts, is_properties_artifact,
        stage_env, stage_env_any, env_variables, diagnose_release,
    )
except ImportError:
    from azdo_release_diagnostic import (
        make_headers, vsrm, api_get, api_get_text,
        get_release_detail, get_repositories, find_properties_repo,
        extract_artifacts, classify_git_artifacts, is_properties_artifact,
        stage_env, stage_env_any, env_variables, diagnose_release,
    )

try:
    from scm.azdo.azdo_release_profile_generate import (
        _is_infra_stage, pipeline_name, _var_entry_value, _var_is_secret,
    )
except ImportError:
    from azdo_release_profile_generate import (
        _is_infra_stage, pipeline_name, _var_entry_value, _var_is_secret,
    )

__version__ = "1.0.2"
__author__ = "Harold Adrian"

console = Console()

_UTF8 = "utf" in ((getattr(sys.stdout, "encoding", "") or "").lower())
ICON_OK = "✅" if _UTF8 else "[OK]"
ICON_FAIL = "❌" if _UTF8 else "[X]"
ICON_WARN = "⚠" if _UTF8 else "!"
ICON_DOC = "📄" if _UTF8 else ">>"

SEV_STYLE = {"HIGH": "bold red", "MEDIUM": "yellow", "LOW": "cyan"}
STATUS_STYLE = {"pass": "green", "fail": "bold red",
                "warn": "yellow", "skip": "dim"}

_EXTERNAL_CMD_RX = re.compile(
    r"\b(curl|wget|iwr|Invoke-WebRequest|Invoke-RestMethod)\b")

# Stages donde corre el inspector cuyas violaciones evalúa
# `source: inspection_rules`
INSPECTION_STAGE_NAMES = ("SCM Inspection", "SCM-Inspection",
                          "scm inspection")


# ---------------------------------------------------------------------------
# Perfiles: carga, match y precondiciones
# ---------------------------------------------------------------------------

def load_profiles(profiles_dir: Path = PROFILES_DIR) -> list:
    """Carga todos los perfiles *.yaml/*.yml del directorio (ya con
    ``extends:`` resuelto contra los perfiles del dir)."""
    profiles = []
    if not profiles_dir.is_dir():
        return profiles
    for p in sorted(profiles_dir.glob("*.y*ml")):
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8"))
        except Exception as e:
            console.print(f"[yellow]{ICON_WARN} {p.name}: YAML inválido "
                          f"({e})[/]")
            continue
        if isinstance(data, dict) and data.get("profile"):
            data["_path"] = p
            profiles.append(data)
    return [resolve_profile(p, profiles_dir) for p in profiles]


def load_profile_file(path: Path) -> dict:
    """Carga un perfil desde una ruta explícita."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("profile"):
        raise ValueError(f"{path}: no es un perfil válido "
                         "(falta sección 'profile')")
    data["_path"] = Path(path)
    return data


def merge_profiles(base: dict, child: dict) -> dict:
    """``extends``: el hijo hereda match/require_stages/inputs/checks del
    base; sus propios valores pisan (checks por ``id`` — mismo id =
    override, id nuevo = check añadido al final)."""
    out = dict(child)
    out["profile"] = {**(base.get("profile") or {}),
                      **(child.get("profile") or {})}
    out["match"] = (base.get("match") or []) + (child.get("match") or [])
    out["require_stages"] = {**(base.get("require_stages") or {}),
                             **(child.get("require_stages") or {})}
    out["inputs"] = {**(base.get("inputs") or {}),
                     **(child.get("inputs") or {})}
    checks = {}
    for c in (base.get("checks") or []) + (child.get("checks") or []):
        checks[c.get("id")] = c          # mismo id → el hijo gana
    out["checks"] = list(checks.values())
    return out


def resolve_profile(profile: dict, profiles_dir: Path,
                    _seen=None) -> dict:
    """Resuelve ``profile.extends`` recursivo: base por id de perfil,
    nombre de archivo o ruta — con detección de ciclos."""
    ext = (profile.get("profile") or {}).get("extends")
    if not ext:
        return profile
    seen = set(_seen or ())
    me = str(profile.get("_path")
             or (profile.get("profile") or {}).get("id"))
    if ext in seen or ext == me:
        console.print(f"[red]{ICON_WARN} extends circular '{ext}' — "
                      "perfil usado sin base[/]")
        return profile

    base = None
    for cand in [Path(ext), Path(profiles_dir) / ext,
                 Path(profiles_dir) / f"{ext}.yaml",
                 Path(profiles_dir) / f"{ext}.yml"]:
        if cand.is_file():
            try:
                base = load_profile_file(cand)
            except Exception:
                pass
            break
    if base is None:                    # buscar por profile.id
        for f in sorted(Path(profiles_dir).glob("*.y*ml")):
            try:
                d = yaml.safe_load(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(d, dict) and \
                    (d.get("profile") or {}).get("id") == ext:
                d["_path"] = f
                base = d
                break
    if base is None:
        console.print(f"[yellow]{ICON_WARN} extends '{ext}' no "
                      "encontrado — perfil usado tal cual[/]")
        return profile
    base = resolve_profile(base, profiles_dir, seen | {me, ext})
    return merge_profiles(base, profile)


def _var_names_ctx(ctx: dict) -> set:
    """Nombres de variable presentes en el release (scope release o env)."""
    names = {n.lower() for n in ctx["rel_vars"]}
    for vars_ in ctx["env_vars"].values():
        names.update(n.lower() for n in vars_)
    return names


def score_profiles(profiles: list, ctx: dict) -> list:
    """[(profile, score, reasons)] ordenado desc — auto-detección.

    Cada regla de ``match`` cumplida suma ``weight`` (default 1). Score 0
    excluye el perfil del menú (salvo --all-profiles)."""
    var_names = _var_names_ctx(ctx)
    rel_names = {n.lower() for n in ctx["rel_vars"]}
    stage_names = {n.lower() for n in ctx["all_stages"]}
    scored = []
    for prof in profiles:
        score, reasons = 0, []
        for rule in prof.get("match") or []:
            w = int(rule.get("weight", 1))
            hit, why = False, ""
            if rule.get("pipeline_name_regex"):
                rx = rule["pipeline_name_regex"]
                hit = bool(re.search(rx, ctx["pipeline_name"]))
                why = f"nombre ~ {rx}"
            elif rule.get("variable_present"):
                hit = rule["variable_present"].lower() in var_names
                why = f"var {rule['variable_present']}"
            elif rule.get("release_variable_present"):
                hit = rule["release_variable_present"].lower() in rel_names
                why = f"var release {rule['release_variable_present']}"
            elif rule.get("env_variable_present"):
                n = rule["env_variable_present"].lower()
                hit = any(n in {k.lower() for k in v}
                          for v in ctx["env_vars"].values())
                why = f"var env {rule['env_variable_present']}"
            elif rule.get("has_stage_any"):
                opts = rule["has_stage_any"]
                if isinstance(opts, str):
                    opts = [opts]
                hit = any(o.lower() in stage_names for o in opts)
                why = f"stage {'/'.join(opts)}"
            elif rule.get("artifact_kind"):
                hit = rule["artifact_kind"] in ctx["artifact_kinds"]
                why = f"artifact {rule['artifact_kind']}"
            if hit:
                score += w
                reasons.append(rule.get("reason") or why)
        scored.append((prof, score, reasons))
    scored.sort(key=lambda t: -t[1])
    return scored


def check_preconditions(profile: dict, ctx: dict):
    """require_stages → (aplica, [motivos si no])."""
    req = profile.get("require_stages") or {}
    stage_names = {n.lower() for n in ctx["all_stages"]}
    fails = []
    for group in req.get("any_of") or []:
        if isinstance(group, str):
            group = [group]
        if not any(g.lower() in stage_names for g in group):
            fails.append(f"sin stage {'/'.join(group)}")
    fmin = req.get("functional_min")
    if fmin and len(ctx["functional"]) < int(fmin):
        fails.append(f"stages funcionales {len(ctx['functional'])} "
                     f"< {fmin}")
    return (not fails), fails


# ---------------------------------------------------------------------------
# Contexto del release (UNA colecta, consumida por todos los checks)
# ---------------------------------------------------------------------------

def _stage_task_rows(rel: dict) -> dict:
    """{stage: [{name, enabled, inputs, script, order, inline_chars,
    external_commands}]} desde deployPhasesSnapshot.workflowTasks."""
    out = {}
    for env in rel.get("environments", []) or []:
        tasks = []
        order = 0
        for ph in env.get("deployPhasesSnapshot", []) or []:
            for wt in ph.get("workflowTasks", []) or []:
                inputs = wt.get("inputs") or {}
                script = inputs.get("script") or ""
                tasks.append({
                    "name": wt.get("name") or wt.get("taskId", ""),
                    "enabled": wt.get("enabled", True),
                    "inputs": inputs,
                    "script": script,
                    "order": order,
                    "inline_script_chars": len(script),
                    "external_commands":
                        _EXTERNAL_CMD_RX.findall(script),
                })
                order += 1
        out[env.get("name", "")] = tasks
    return out


def collect_context(rel: dict, diag: dict,
                    validator_names=("Validator", "Validador")) -> dict:
    """Normaliza release + diagnóstico (opción 50) en el ctx de evaluación.

    ``diag`` es el dict de ``diagnose_release`` (validator, props, pr…);
    en tests puede ser ``{}``. Los datos pesados de red extra (logs del
    stage de inspección, definición) se piden lazy vía ``ctx['fetch']``.
    """
    envs = rel.get("environments") or []
    all_stages = [e.get("name", "") for e in envs]
    functional = [n for n in all_stages if not _is_infra_stage(n)]
    env_vars = {e.get("name", ""): (e.get("variables") or {})
                for e in envs}

    build_art, git_arts = extract_artifacts(rel)
    src_art, _ = classify_git_artifacts(git_arts)
    kinds = set()
    if build_art:
        kinds.add("build")
    if git_arts:
        kinds.add("git")
    if any(is_properties_artifact(a) for a in git_arts):
        kinds.add("properties_git")
    if src_art:
        kinds.add("source_git")

    venv, vname = stage_env_any(rel, list(validator_names))
    stage_status = {e.get("name", ""): e.get("status", "") for e in envs}

    return {
        "release": rel,
        "diag": diag or {},
        "pipeline_name": pipeline_name(rel),
        "definition_id": (rel.get("releaseDefinition") or {}).get("id"),
        "release_id": rel.get("id"),
        "rel_vars": rel.get("variables") or {},
        "env_vars": env_vars,
        "functional": functional,
        "all_stages": all_stages,
        "stage_status": stage_status,
        "stage_tasks": _stage_task_rows(rel),
        "validator_stage": vname if venv else "",
        "validator_env": venv,
        "artifact_kinds": kinds,
        "git_arts": git_arts,
        "build_art": build_art,
        # lazies (los setea main(); en tests se inyectan directos):
        "inspection_violations": None,
        "definition": None,
        "fetch": {},
    }


def _get_lazy(ctx: dict, key: str):
    """Dato lazy: si está en ctx úsalo; si hay fetcher, resuélvelo."""
    if ctx.get(key) is not None:
        return ctx[key]
    fn = (ctx.get("fetch") or {}).get(key)
    if fn:
        ctx[key] = fn()
        return ctx[key]
    return None


# ---------------------------------------------------------------------------
# Resolución de args comunes
# ---------------------------------------------------------------------------

def _resolve_stages(ctx: dict, stages) -> list:
    """'functional' | 'all' | lista | None → lista de stages."""
    if stages in (None, "functional"):
        return list(ctx["functional"])
    if stages == "all":
        return list(ctx["all_stages"])
    if isinstance(stages, str):
        return [stages]
    return list(stages or [])


def _lookup(vars_dict: dict, name: str):
    """Entry de variable por nombre (case-insensitive) o None."""
    for k, v in (vars_dict or {}).items():
        if k.lower() == name.lower():
            return v
    return None


def _resolve_value(s, ctx: dict):
    """Sustituye $(input.NAME), $(release_id) y $(VAR) por valores del ctx."""
    if not isinstance(s, str):
        return s

    def _inp(m):
        v = (ctx.get("inputs") or {}).get(m.group(1))
        return str(v) if v is not None else m.group(0)
    s = re.sub(r"\$\(input\.([\w.\-]+)\)", _inp, s)
    s = re.sub(r"\$\(release_id\)", str(ctx.get("release_id") or ""),
               s, flags=re.I)

    def _var(m):
        v = _var_entry_value(_lookup(ctx["rel_vars"], m.group(1)))
        return str(v if v is not None else m.group(0))
    return re.sub(r"\$\(([^)]+)\)", _var, s)


def _deep_resolve(obj, ctx: dict):
    """_resolve_value recursivo sobre dicts/listas (args y assert de un
    check) — habilita $(input.*)/$(release_id)/$(VAR) en cualquier valor."""
    if isinstance(obj, str):
        return _resolve_value(obj, ctx)
    if isinstance(obj, list):
        return [_deep_resolve(o, ctx) for o in obj]
    if isinstance(obj, dict):
        return {k: _deep_resolve(v, ctx) for k, v in obj.items()}
    return obj


def _result(status, actual="", expected="", evidence=""):
    return {"status": status, "actual": actual,
            "expected": expected, "evidence": evidence}


def _check_assert(assert_: dict):
    op = (assert_ or {}).get("operator", "equals")
    return op, (assert_ or {}).get("value")


def _eval_scalar(actual, op, value):
    """Operadores genéricos sobre un valor escalar/lista:
    ``contains``/``not_contains`` (substring o elemento de lista) y
    ``gt``/``lt`` (comparación numérica). ``None`` si el op no es genérico."""
    if op in ("contains", "not_contains"):
        if actual is None:
            hay = False
        elif isinstance(actual, (list, tuple, set)):
            hay = value in actual
        else:
            hay = str(value) in str(actual)
        ok = hay if op == "contains" else not hay
        return _result("pass" if ok else "fail",
                       actual=repr(actual), expected=f"{op} {value!r}")
    if op in ("gt", "lt"):
        try:
            a, b = float(actual), float(value)
        except (TypeError, ValueError):
            return _result("skip",
                           actual=f"'{actual}' o '{value}' no numérico")
        ok = (a > b) if op == "gt" else (a < b)
        return _result("pass" if ok else "fail",
                       actual=repr(actual), expected=f"{op} {value}")
    return None


# ---------------------------------------------------------------------------
# Evaluadores por source
# ---------------------------------------------------------------------------

def _eval_var_fields(vars_dict: dict, args: dict, assert_: dict,
                     ctx: dict, scope: str):
    """Núcleo común release_variable/definition_variable."""
    op, value = _check_assert(assert_)

    if args.get("flag"):                       # p.ej. allowOverride
        flag = args["flag"]
        flagged = [n for n, v in (vars_dict or {}).items()
                   if isinstance(v, dict) and v.get(flag)]
        if op == "none_true":
            return _result("pass" if not flagged else "fail",
                           actual=", ".join(flagged) or "ninguna",
                           expected=f"sin vars con {flag}=true")
        return _result("skip", actual=f"operador '{op}' no aplica a flag")

    names = args.get("names") or ([args["name"]] if args.get("name")
                                  else [])
    if not names:
        return _result("skip", actual="sin 'name'/'names'/'flag' en args")

    if op == "not_empty_all" or (op == "not_empty" and len(names) > 1):
        missing = [n for n in names
                   if _var_entry_value(_lookup(vars_dict, n))
                   in (None, "")]
        return _result("pass" if not missing else "fail",
                       actual=(f"vacías/ausentes: {', '.join(missing)}"
                               if missing else "todas con valor"),
                       expected=f"{', '.join(names)} no vacías @{scope}")

    name = names[0]
    entry = _lookup(vars_dict, name)
    val = _var_entry_value(entry)

    if op == "not_empty":
        ok = val not in (None, "")
    elif op == "exists":
        ok = entry is not None
    elif op == "not_exists":
        ok = entry is None
    elif op == "empty":
        ok = val in (None, "")
    elif op in ("equals", "equals_value"):
        expected = _resolve_value(value, ctx)
        ok = entry is not None and str(val) == str(expected)
        return _result("pass" if ok else "fail",
                       actual=repr(val), expected=repr(expected))
    elif op == "not_equals":
        ok = str(val) != str(_resolve_value(value, ctx))
    elif op == "regex_match":
        ok = val is not None and bool(re.search(str(value), str(val)))
    elif op == "one_of":
        ok = val in (value or [])
    elif op == "is_secret_all":
        ok = entry is not None and _var_is_secret(entry)
        return _result("pass" if ok else "fail",
                       actual=("isSecret" if _var_is_secret(entry)
                               else "no-secret/ausente"),
                       expected="isSecret=true")
    else:
        res = _eval_scalar(val, op, value)
        if res is not None:
            return res
        return _result("skip", actual=f"operador '{op}' no soportado "
                                      f"en {scope}")
    return _result("pass" if ok else "fail",
                   actual=repr(val) if entry is not None else "(ausente)",
                   expected=f"{op} {value if value is not None else ''}"
                            .strip())


def src_release_variable(ctx, args, assert_):
    return _eval_var_fields(ctx["rel_vars"], args, assert_, ctx,
                            "release")


def src_definition_variable(ctx, args, assert_):
    definition = _get_lazy(ctx, "definition")
    if not definition:
        return _result("skip", actual="definición no disponible")
    return _eval_var_fields(definition.get("variables") or {},
                            args, assert_, ctx, "definición")


def src_env_variable(ctx, args, assert_):
    op, value = _check_assert(assert_)
    stages = _resolve_stages(ctx, args.get("stages"))
    if not stages:
        return _result("skip", actual="sin stages objetivo")

    # regex de nombres → entries matcheados por stage
    if args.get("name_regex"):
        rx = re.compile(args["name_regex"], re.I)
        matched = []   # (stage, name, entry)
        for stg in stages:
            for n, v in (ctx["env_vars"].get(stg) or {}).items():
                if rx.search(n):
                    matched.append((stg, n, v))
        if op == "is_secret_all":
            bad = [f"{n}@{s}" for s, n, v in matched
                   if not _var_is_secret(v)]
            if not matched:
                return _result("skip",
                               actual="ninguna var matchea el patrón")
            return _result("pass" if not bad else "fail",
                           actual=(f"no-secret: {', '.join(bad)}"
                                   if bad else
                                   f"{len(matched)} ocurrencias secret"),
                           expected="isSecret=true en todas")
        return _result("skip", actual=f"operador '{op}' no soportado "
                                      "con name_regex")

    names = args.get("names") or ([args["name"]] if args.get("name")
                                  else [])
    if not names:
        return _result("skip", actual="sin 'name'/'names'/'name_regex'")

    matrix = {}   # name -> {stage: entry|None}
    for n in names:
        matrix[n] = {s: _lookup(ctx["env_vars"].get(s) or {}, n)
                     for s in stages}

    if op in ("not_empty_all", "not_empty"):
        missing = [f"{n}@{s}" for n, by in matrix.items()
                   for s, e in by.items()
                   if _var_entry_value(e) in (None, "")]
        return _result("pass" if not missing else "fail",
                       actual=(f"vacías/ausentes: "
                               f"{', '.join(missing[:8])}"
                               f"{'…' if len(missing) > 8 else ''}"
                               if missing else "todas con valor"),
                       expected=f"{', '.join(names)} no vacías en "
                                f"{len(stages)} stages")

    if op == "is_secret_all":
        bad = [f"{n}@{s}" for n, by in matrix.items()
               for s, e in by.items()
               if e is None or not _var_is_secret(e)]
        return _result("pass" if not bad else "fail",
                       actual=(f"no-secret/ausentes: {', '.join(bad[:8])}"
                               if bad else "todas secret"),
                       expected="isSecret=true en todas")

    if op == "same_across_stages":
        for n, by in matrix.items():
            vals = {_var_entry_value(e) for e in by.values()}
            if len(vals) != 1 or None in vals or "" in vals:
                detail = "; ".join(f"{s}={_var_entry_value(e)!r}"
                                   for s, e in by.items())
                return _result("fail",
                               actual=f"{n}: {detail[:160]}",
                               expected="mismo valor en todos los stages")
        return _result("pass", actual="mismo valor en todos",
                       expected="valor único por var")

    if op == "exists":
        missing = [f"{n}@{s}" for n, by in matrix.items()
                   for s, e in by.items() if e is None]
        return _result("pass" if not missing else "fail",
                       actual=(f"ausentes: {', '.join(missing[:8])}"
                               if missing else "presente en todos"),
                       expected="presente en todos los stages")

    return _result("skip", actual=f"operador '{op}' no soportado "
                                  "en env_variable")


def src_stage(ctx, args, assert_):
    op, _ = _check_assert(assert_)
    names = args.get("names") or ([args["name"]] if args.get("name")
                                  else [])
    stage_names = {n.lower() for n in ctx["all_stages"]}
    if op == "exists_any":
        hit = [n for n in names if n.lower() in stage_names]
        return _result("pass" if hit else "fail",
                       actual=hit[0] if hit else "ninguno",
                       expected=f"alguno de {names}")
    if op == "exists":
        missing = [n for n in names if n.lower() not in stage_names]
        return _result("pass" if not missing else "fail",
                       actual=(f"ausentes: {missing}" if missing
                               else "todos presentes"),
                       expected=f"stages {names}")
    return _result("skip", actual=f"operador '{op}' no soportado en stage")


_VALIDATOR_FIELDS = ("validator_ran", "validator_errors", "install_image",
                     "prod_image", "excepto", "kubectl_apply",
                     "validator_stage", "props_commit_log")


def src_validator_log(ctx, args, assert_):
    op, value = _check_assert(assert_)
    if not ctx.get("validator_stage"):
        return _result("skip",
                       actual="release sin stage Validator/Validador")
    diag = ctx["diag"]
    fields = args.get("fields") or ([args["field"]]
                                    if args.get("field") else [])
    if not fields:
        return _result("skip", actual="sin 'field'/'fields' en args")

    if op == "all_present":
        missing = [f for f in fields if diag.get(f) in (None, "", "N/A")]
        return _result("pass" if not missing else "fail",
                       actual=(f"ausentes: {', '.join(missing)}"
                               if missing else "todos presentes"),
                       expected=f"{', '.join(fields)} presentes")

    field = fields[0]
    actual = diag.get(field)
    if op == "equals":
        ok = actual == value
    elif op == "empty":
        ok = actual in (None, "", [], "N/A")
    elif op == "not_empty":
        ok = actual not in (None, "", [], "N/A")
    elif op == "exists":
        ok = actual is not None
    else:
        res = _eval_scalar(actual, op, value)
        if res is not None:
            return res
        return _result("skip", actual=f"operador '{op}' no soportado "
                                      "en validator_log")
    return _result("pass" if ok else "fail",
                   actual=repr(actual), expected=f"{op} {value!r}")


def src_artifact(ctx, args, assert_):
    op, _ = _check_assert(assert_)
    kind = args.get("kind", "")
    present = kind in ctx["artifact_kinds"]
    if op == "exists":
        return _result("pass" if present else "fail",
                       actual=", ".join(sorted(ctx["artifact_kinds"]))
                       or "sin artifacts",
                       expected=f"artifact kind={kind}")
    if op == "not_exists":
        return _result("pass" if not present else "fail",
                       actual=kind if present else "ausente",
                       expected=f"sin artifact {kind}")
    return _result("skip", actual=f"operador '{op}' no soportado "
                                  "en artifact")


def src_properties_repo(ctx, args, assert_):
    op, value = _check_assert(assert_)
    diag = ctx["diag"]
    if "properties_git" not in ctx["artifact_kinds"] and \
            not diag.get("props_repo_name"):
        return _result("skip", actual="release sin artifact de properties")
    field = args.get("field", "props_branch")
    actual = diag.get(field)
    if op == "equals":
        ok = actual == value
    elif op == "not_empty":
        ok = actual not in (None, "")
    elif op == "exists":
        ok = actual is not None
    else:
        res = _eval_scalar(actual, op, value)
        if res is not None:
            return res
        return _result("skip", actual=f"operador '{op}' no soportado "
                                      "en properties_repo")
    return _result("pass" if ok else "fail",
                   actual=repr(actual), expected=f"{op} {value!r}")


def src_pr(ctx, args, assert_):
    op, value = _check_assert(assert_)
    diag = ctx["diag"]
    if not diag.get("git_commit") and not diag.get("repo_url"):
        return _result("skip", actual="sin artifact git/build para PR")
    field = args.get("field", "pr_matches")
    actual = diag.get(field)
    if op == "equals":
        ok = actual == value
    elif op == "exists":
        ok = actual not in (None, "")
    elif op == "not_empty":
        ok = actual not in (None, "")
    else:
        res = _eval_scalar(actual, op, value)
        if res is not None:
            return res
        return _result("skip", actual=f"operador '{op}' no soportado "
                                      "en pr")
    return _result("pass" if ok else "fail",
                   actual=repr(actual), expected=f"{op} {value!r}")


def src_stage_tasks(ctx, args, assert_):
    op, value = _check_assert(assert_)
    stages = _resolve_stages(ctx, args.get("stages"))
    if not stages:
        return _result("skip", actual="sin stages objetivo")
    stage_tasks = {s: [t for t in ctx["stage_tasks"].get(s, [])
                       if t["enabled"] is not False]
                   for s in stages}

    if op == "present_in_all":
        tname = (args.get("task_name") or "").lower()
        trx = (re.compile(args["task_name_regex"], re.I)
               if args.get("task_name_regex") else None)
        missing = []
        for s, tasks in stage_tasks.items():
            names = [t["name"].lower() for t in tasks]
            hit = (trx and any(trx.search(n) for n in names)) \
                or (tname and tname in names)
            if not hit:
                missing.append(s)
        return _result("pass" if not missing else "fail",
                       actual=(f"ausente en: {', '.join(missing)}"
                               if missing else "presente en todos"),
                       expected="task presente en todos los stages")

    if op == "max":
        field = args.get("field", "inline_script_chars")
        try:
            limit = float(value)
        except (TypeError, ValueError):
            return _result("skip", actual=f"max: valor '{value}' "
                                          "no numérico")
        over = [(s, t["name"], t[field])
                for s, tasks in stage_tasks.items() for t in tasks
                if t.get(field, 0) > limit]
        return _result("pass" if not over else "fail",
                       actual=(f"{over[0][0]}/{over[0][1]}: "
                               f"{over[0][2]} (+{len(over)-1})"
                               if over else f"todas ≤ {value}"),
                       expected=f"max {value}")

    if op == "empty" and args.get("field") == "external_commands":
        found = [(s, t["name"], t["external_commands"])
                 for s, tasks in stage_tasks.items() for t in tasks
                 if t["external_commands"]]
        return _result("pass" if not found else "fail",
                       actual=(f"{found[0][0]}/{found[0][1]}: "
                               f"{found[0][2]}" if found else "ninguno"),
                       expected="sin comandos externos")

    if op == "input_equals_var":
        trx = re.compile(args.get("task_name_regex", ".*"), re.I)
        inp = args.get("input", "")
        expected_ref = f"$({value})"
        bad, seen = [], 0
        for s, tasks in stage_tasks.items():
            for t in tasks:
                if not trx.search(t["name"]):
                    continue
                raw = (t["inputs"] or {}).get(inp)
                if raw is None:
                    continue
                seen += 1
                if str(raw).strip() != expected_ref:
                    bad.append(f"{s}/{t['name']}={raw!r}")
        if not seen:
            return _result("skip",
                           actual=f"sin tasks con input '{inp}'")
        return _result("pass" if not bad else "fail",
                       actual=(f"incorrectos: {'; '.join(bad[:6])}"
                               if bad else f"{seen} tasks OK"),
                       expected=f"input {inp} = {expected_ref}")

    if op == "ordered_before":
        brx = re.compile(args.get("before", ""), re.I)
        arx = re.compile(args.get("after", ""), re.I)
        bad, checked = [], 0
        for s, tasks in stage_tasks.items():
            bo = [t["order"] for t in tasks if brx.search(t["name"])]
            ao = [t["order"] for t in tasks if arx.search(t["name"])]
            if not bo or not ao:
                continue
            checked += 1
            if max(bo) > min(ao):
                bad.append(s)
        if not checked:
            return _result("skip",
                           actual="ningún stage tiene ambos tipos de task")
        return _result("pass" if not bad else "fail",
                       actual=(f"orden invertido en: {', '.join(bad)}"
                               if bad else "orden correcto"),
                       expected="validación antes que deploy")

    if op in ("contains", "not_contains"):
        # alguna task cuyo `field` (lista o string) contiene `value`
        field = args.get("field", "external_commands")
        hits = [(s, t["name"], t.get(field))
                for s, tasks in stage_tasks.items() for t in tasks
                if t.get(field) is not None and (
                    (isinstance(t[field], (list, tuple, set))
                     and value in t[field])
                    or (not isinstance(t[field], (list, tuple, set))
                        and str(value) in str(t[field])))]
        ok = bool(hits) if op == "contains" else not hits
        return _result("pass" if ok else "fail",
                       actual=(f"{hits[0][0]}/{hits[0][1]}: "
                               f"{hits[0][2]}"
                               f"{'…' if len(hits) > 1 else ''}"
                               if hits else "ninguna task"),
                       expected=f"{op} {value!r} en {field}")

    if op in ("gt", "lt"):
        # alguna task con `field` numérico > / < `value`
        field = args.get("field", "inline_script_chars")
        try:
            limit = float(value)
        except (TypeError, ValueError):
            return _result("skip", actual=f"{op}: valor '{value}' "
                                          "no numérico")
        hits = [(s, t["name"], t[field])
                for s, tasks in stage_tasks.items() for t in tasks
                if isinstance(t.get(field), (int, float))
                and (t[field] > limit if op == "gt"
                     else t[field] < limit)]
        ok = bool(hits)
        return _result("pass" if ok else "fail",
                       actual=(f"{hits[0][0]}/{hits[0][1]}: "
                               f"{hits[0][2]}"
                               f"{'…' if len(hits) > 1 else ''}"
                               if hits else "ninguna task"),
                       expected=f"alguna task con {field} {op} {value}")

    return _result("skip", actual=f"combinación args/operador no "
                                  f"soportada en stage_tasks ({op})")


def src_inspection_rules(ctx, args, assert_):
    op, _ = _check_assert(assert_)
    if op != "no_violations":
        return _result("skip", actual=f"operador '{op}' no soportado "
                                      "en inspection_rules")
    violations = _get_lazy(ctx, "inspection_violations")
    if violations is None:
        return _result("skip",
                       actual="sin log del stage de inspección")
    rules = [r.lower() for r in (args.get("rules") or [])]
    stages = {s.lower() for s in _resolve_stages(ctx, args.get("stages"))}
    hits = [v for v in violations
            if (not rules or v.get("rule", "").lower() in rules)
            and (not stages
                 or v.get("environment", "").lower() in stages
                 or not v.get("environment"))]
    return _result("pass" if not hits else "fail",
                   actual=(f"{len(hits)} violación(es): "
                           f"{hits[0].get('rule')} "
                           f"@{hits[0].get('environment') or 'release'}"
                           f"{'…' if len(hits) > 1 else ''}"
                           if hits else "sin violaciones"),
                   expected=f"0 violaciones de {args.get('rules')}")


def _rollback_pairs(ctx: dict):
    """[(stage_funcional, stage_rollback)] por nombre."""
    rb = [s for s in ctx["all_stages"] if "rollback" in s.lower()]
    pairs = []
    for rs in rb:
        base = re.sub(r"[\s_\-]*rollback[\s_\-]*", "", rs,
                      flags=re.I).strip()
        cand = [s for s in ctx["functional"]
                if s.lower().replace(" ", "")
                == base.lower().replace(" ", "")]
        if cand:
            pairs.append((cand[0], rs))
    return pairs


def src_comparativo(ctx, args, assert_):
    op, value = _check_assert(assert_)
    if args.get("compare") == "tasks":
        pairs = _rollback_pairs(ctx)
        if not pairs:
            return _result("skip",
                           actual="release sin stage rollback")
        diffs = []
        for inst, rb in pairs:
            a = sorted(t["name"] for t in ctx["stage_tasks"].get(inst, [])
                       if t["enabled"] is not False)
            b = sorted(t["name"] for t in ctx["stage_tasks"].get(rb, [])
                       if t["enabled"] is not False)
            if a != b:
                diffs.append(f"{inst}↔{rb}")
        ok = (not diffs) == bool(value)
        return _result("pass" if ok else "fail",
                       actual=(f"tasks difieren en: {', '.join(diffs)}"
                               if diffs else "idénticas"),
                       expected=f"paridad install↔rollback = {value}")
    return _result("skip", actual="compare no soportado "
                                  f"({args.get('compare')})")


def src_folio(ctx, args, assert_):
    op, _ = _check_assert(assert_)
    if op != "all_present":
        return _result("skip", actual=f"operador '{op}' no soportado "
                                      "en folio")
    required = args.get("required") or []
    missing = [f for f in required
               if ctx["diag"].get(f) in (None, "", "N/A")]
    return _result("pass" if not missing else "fail",
                   actual=(f"ausentes: {', '.join(missing)}" if missing
                           else "todos presentes"),
                   expected=f"{', '.join(required)}")


SOURCES = {
    "release_variable": src_release_variable,
    "definition_variable": src_definition_variable,
    "env_variable": src_env_variable,
    "stage": src_stage,
    "validator_log": src_validator_log,
    "artifact": src_artifact,
    "properties_repo": src_properties_repo,
    "pr": src_pr,
    "stage_tasks": src_stage_tasks,
    "inspection_rules": src_inspection_rules,
    "comparativo": src_comparativo,
    "folio": src_folio,
}


def run_check(ctx: dict, check: dict) -> dict:
    """Evalúa un check → {status, actual, expected, evidence, check...}."""
    src = check.get("source", "")
    handler = SOURCES.get(src)
    if not handler:
        res = _result("skip", actual=f"fuente '{src}' desconocida")
    else:
        try:
            res = handler(ctx,
                          _deep_resolve(check.get("args") or {}, ctx),
                          _deep_resolve(check.get("assert") or {}, ctx))
        except Exception as e:
            res = _result("warn", actual=f"error evaluando: {e}")
    return {**check, **res}


def evaluate(ctx: dict, profile: dict, strict: bool = False) -> dict:
    """Corre todos los checks → score y conteos por severidad/estado."""
    results = [run_check(ctx, c) for c in profile.get("checks") or []]
    counts = {"pass": 0, "fail": 0, "warn": 0, "skip": 0}
    sev_fail = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    evaluated = 0
    for r in results:
        st = r["status"]
        if strict and st in ("warn", "skip"):
            st = r["status"] = "fail"
        counts[st] += 1
        if st in ("pass", "fail"):
            evaluated += 1
        if st == "fail":
            sev_fail[r.get("severity", "LOW")] = \
                sev_fail.get(r.get("severity", "LOW"), 0) + 1
    score = (counts["pass"] / evaluated * 100) if evaluated else 0.0
    return {"results": results, "counts": counts, "sev_fail": sev_fail,
            "score": score, "evaluated": evaluated,
            "total": len(results)}


# ---------------------------------------------------------------------------
# fix → reglas del remediator (--fix-template)
# ---------------------------------------------------------------------------

_FIX_TO_RULE = {
    "set_variable", "parity_variable", "mark_secret", "block_override",
    "remove_variable",
}


def _fail_pairs(result: dict) -> list:
    """Pares (var, stage) mencionados en 'actual' de la falla — el formato
    que emiten los checks env es 'nombre@Stage' (p.ej. 'DB_PWD@QA')."""
    out = []
    for m in re.finditer(r"([\w.\-]+)@([\w .\-\(\)]+?)(?=[,;…]|$)",
                         result.get("actual") or ""):
        pair = (m.group(1), m.group(2).strip())
        if pair not in out:
            out.append(pair)
    return out


def fix_rules(results: list, ctx: dict = None) -> list:
    """Traduce los fix de checks fallidos a reglas {name, action, scope,
    stage, value, isSecret, allowOverride} del remediator (opción 44/42).
    ``ctx`` permite resolver $(input.*)/$(release_id)/$(VAR) en
    ``fix.value``/``fix.scope``."""
    ctx = ctx or {}
    rules = []
    for r in results:
        if r["status"] != "fail":
            continue
        fix = r.get("fix") or {}
        action = fix.get("action", "manual")
        if action not in _FIX_TO_RULE:
            continue
        args = _deep_resolve(r.get("args") or {}, ctx)
        names = args.get("names") or ([args["name"]]
                                      if args.get("name") else [])
        scope = _resolve_value(fix.get("scope", "release"), ctx)
        fvalue = _resolve_value(fix.get("value"), ctx)
        pairs = _fail_pairs(r)          # (var, stage) de la evidencia
        note = f"profile check {r['id']}"

        if action == "set_variable":
            for n in names:
                rules.append({
                    "name": n, "action": "update",
                    "scope": ("environment"
                              if scope.startswith("environment")
                              else "release"),
                    "stage": (scope.split(":", 1)[1]
                              if ":" in scope else None),
                    "value": fvalue, "note": note})
        elif action == "parity_variable":
            # una regla 'add' por stage que incumplió la paridad
            seen = set()
            for n, stg in pairs:
                if names and n not in names:
                    continue
                key = (n, stg)
                if key in seen:
                    continue
                seen.add(key)
                rules.append({
                    "name": n, "action": "add", "scope": "environment",
                    "stage": stg, "value": None,
                    "note": f"{note} — copiar de "
                            f"{fix.get('source_stage', '?')}"})
        elif action == "mark_secret":
            if pairs:
                for n, stg in pairs:
                    rules.append({
                        "name": n, "action": "update",
                        "scope": "environment", "stage": stg,
                        "isSecret": True, "note": note})
            else:
                for n in names:
                    rules.append({
                        "name": n, "action": "update", "scope": "release",
                        "isSecret": True, "note": note})
        elif action == "block_override":
            # sin names en args → las vars flaggeadas van en 'actual'
            # ("a, b, c" del operador none_true)
            if not names:
                names = [n.strip() for n in
                         (r.get("actual") or "").split(",") if n.strip()
                         and n.strip() != "ninguna"]
            for n in names:
                rules.append({
                    "name": n, "action": "update", "scope": "release",
                    "allowOverride": False, "note": note})
        elif action == "remove_variable":
            for n in names:
                rules.append({
                    "name": n, "action": "remove",
                    "scope": ("environment"
                              if scope.startswith("environment")
                              else "release"),
                    "stage": (scope.split(":", 1)[1]
                              if ":" in scope else None),
                    "note": note})
    return rules


# ---------------------------------------------------------------------------
# Fetchers de red (lazy) — solo main() los cablea
# ---------------------------------------------------------------------------

def fetch_inspection_violations(rel: dict, headers, debug: bool,
                                stage_names=INSPECTION_STAGE_NAMES):
    """Violaciones del último run del stage de inspección (parse_log del
    remediator). [] si el stage no existe o no corrió; None si no hay."""
    env, _ = stage_env_any(rel, list(stage_names))
    if not env:
        return []
    steps = env.get("deploySteps") or []
    if not steps:
        return []
    step = max(steps, key=lambda s: s.get("attempt", 0))
    violations = []
    for ph in step.get("releaseDeployPhases", []) or []:
        for job in ph.get("deploymentJobs", []) or []:
            for t in job.get("tasks", []) or []:
                if t.get("status") in ("skipped", "pending"):
                    continue
                url = t.get("logUrl")
                if not url:
                    continue
                text = api_get_text(url, headers, debug)
                if text:
                    violations.extend(parse_log(text, t.get("name", "")))
    return violations


def fetch_definition(org: str, project: str, def_id, headers, debug):
    if not def_id:
        return None
    return api_get(
        f"{vsrm(org)}/{project}/_apis/release/definitions/{def_id}",
        headers, {"api-version": "7.1"}, debug)


# ---------------------------------------------------------------------------
# Reporte
# ---------------------------------------------------------------------------

def print_report(ctx: dict, profile: dict, ev: dict, applicable: bool,
                 precond_fails: list):
    meta = profile.get("profile") or {}
    console.print(Panel(
        f"Pipeline : {ctx['pipeline_name']}\n"
        f"Release  : {ctx['release'].get('name', '')} "
        f"(ID {ctx['release_id']})\n"
        f"Perfil   : {meta.get('id')} — {meta.get('title', '')} "
        f"v{meta.get('version', '?')}",
        title="Release Profile Check", border_style="cyan"))

    if not applicable:
        console.print(f"[bold yellow]{ICON_WARN} Perfil NO APLICABLE — "
                      f"precondiciones incumplidas:[/]")
        for f in precond_fails:
            console.print(f"  [yellow]-[/] {f}")
        return

    t = Table(title=f"Checks — score {ev['score']:.1f}% "
                    f"({ev['counts']['pass']}/{ev['evaluated']})",
              box=box.SIMPLE_HEAD, header_style="bold cyan")
    t.add_column("Check", style="dim")
    t.add_column("Sev")
    t.add_column("Estado")
    t.add_column("Resultado", max_width=60)
    t.add_column("Fix", max_width=38)
    for r in ev["results"]:
        sev = r.get("severity", "LOW")
        st = r["status"]
        fix = r.get("fix") or {}
        fix_txt = fix.get("action", "")
        if fix.get("hint"):
            fix_txt += f" — {fix['hint'][:26]}"
        actual = r["actual"]
        if st == "fail":
            actual = f"{actual}  (esp: {r['expected']})"
        t.add_row(
            r.get("id", "?"),
            f"[{SEV_STYLE.get(sev, '')}]{sev}[/]",
            f"[{STATUS_STYLE.get(st, '')}]{st.upper()}[/]",
            f"{r.get('title', '')}\n[dim]{actual}[/]",
            f"[dim]{fix_txt}[/]")
    console.print(t)

    c = ev["counts"]
    sf = ev["sev_fail"]
    console.print(
        f"\n[bold]Score: {ev['score']:.1f}%[/]  "
        f"({c['pass']} pass · {c['fail']} fail · {c['warn']} warn · "
        f"{c['skip']} skip de {ev['total']} checks)")
    if c["fail"]:
        sev_txt = "  ".join(
            f"[{SEV_STYLE[s]}]{s}: {n}[/]"
            for s, n in sf.items() if n)
        console.print(f"  Fallas por severidad — {sev_txt}")
    if c["fail"] == 0:
        console.print(f"\n[bold green]{ICON_OK} El release cumple "
                      f"al 100% el perfil {meta.get('id')}[/]")
    else:
        console.print(f"\n[bold red]{ICON_FAIL} Requiere organizar "
                      f"{c['fail']} ítem(s) para cumplir el perfil[/]")


def export_results(ctx: dict, profile: dict, ev: dict,
                   applicable: bool, precond_fails: list,
                   org: str, project: str) -> dict:
    meta = profile.get("profile") or {}
    rows = [{
        "check": r.get("id"), "severity": r.get("severity"),
        "rule": r.get("rule", ""), "category": r.get("category", ""),
        "status": r["status"], "title": r.get("title", ""),
        "actual": str(r["actual"])[:300],
        "expected": str(r["expected"])[:200],
        "fix_action": (r.get("fix") or {}).get("action", ""),
        "fix_hint": (r.get("fix") or {}).get("hint", ""),
    } for r in ev["results"]]
    try:
        from azdo_default_export import write_default_reports
    except ImportError:
        try:
            from scm.azdo.azdo_default_export import write_default_reports
        except ImportError:
            out = resolve_outcome_dir() / (
                f"release_profile_check_{ctx['release_id']}_"
                f"{datetime.now():%Y%m%d_%H%M%S}.json")
            out.write_text(json.dumps(
                {"rows": rows, "score": ev["score"]},
                ensure_ascii=False, indent=2), encoding="utf-8")
            return {"json": str(out)}
    return write_default_reports(
        "release_profile_check", __version__, rows,
        metadata={"organization": org, "project": project,
                  "release_id": ctx["release_id"],
                  "profile_id": meta.get("id"),
                  "profile_file": str(profile.get("_path", ""))},
        summary={"score": f"{ev['score']:.1f}%",
                 "aplicable": applicable,
                 "precondiciones": "; ".join(precond_fails),
                 **{f"{k}s": v for k, v in ev["counts"].items()}},
        organization=org, project=project,
        title=f"Release Profile Check — {meta.get('id')}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def get_args():
    p = argparse.ArgumentParser(
        prog="azdo_release_profile_check",
        description="Valida un Release ID contra un perfil YAML.")
    p.add_argument("--release-id", type=int)
    p.add_argument("--profile", default="",
                   help="id del perfil en scm/azdo/profiles/ o ruta al yaml")
    p.add_argument("--profiles-dir", default=str(PROFILES_DIR),
                   help="directorio de perfiles (default: scm/azdo/profiles)")
    p.add_argument("--list-profiles", action="store_true")
    p.add_argument("--all-profiles", action="store_true",
                   help="listar perfiles con score 0 en el menú")
    p.add_argument("--set", action="append", default=[], metavar="K=V",
                   help="override de input del perfil (repetible): "
                        "--set props_branch=develop")
    p.add_argument("--inputs", default="",
                   help="yaml con overrides de inputs del perfil")
    p.add_argument("--interactive", action="store_true")
    p.add_argument("--strict", action="store_true",
                   help="warn/skip cuentan como fail")
    p.add_argument("--threshold", type=float, default=0,
                   help="score mínimo exigido (0-100)")
    p.add_argument("--fix-template", action="store_true",
                   help="genera template(s) de corrección para las fallas")
    p.add_argument("--target", choices=["release", "definition", "both"],
                   default="release",
                   help="destino del --fix-template: release (opción 42), "
                        "definition (opción 41) o both")
    p.add_argument("--definition-id", default="",
                   help="definition id del fix a nivel definición "
                        "(default: la del release evaluado)")
    p.add_argument("--dry-run", action="store_true",
                   help="con --fix-template: solo genera, no aplica")
    p.add_argument("--org", default=None)
    p.add_argument("--project", default=None)
    p.add_argument("--pat", default=None)
    p.add_argument("--validator-stage", default="Validator,Validador")
    p.add_argument("--properties-repo", default="")
    p.add_argument("--branch", default="master")
    p.add_argument("--debug", action="store_true")
    return p.parse_args()


def _pick_profile(scored: list, args) -> dict:
    """Menú de selección: top-3 scored + ruta propia."""
    listed = [(p, s, r) for p, s, r in scored
              if s > 0 or args.all_profiles]
    if not listed:
        return None
    console.print("\n[bold cyan]Perfiles candidatos "
                  "(por match score):[/]")
    top = listed[:3]
    for i, (p, s, r) in enumerate(top, 1):
        meta = p.get("profile") or {}
        console.print(f"  [{i}] {meta.get('id')} — {meta.get('title', '')}"
                      f"  [cyan](score {s})[/]")
        if r:
            console.print(f"      [dim]{'; '.join(r[:4])}[/]")
    console.print("  [o] ruta a otro yaml   [0] salir")
    choice = input("Seleccione perfil [1]: ").strip() or "1"
    if choice == "0":
        return None
    if choice.lower() == "o":
        path = input("Ruta del yaml de perfil: ").strip()
        try:
            return load_profile_file(Path(path))
        except Exception as e:
            console.print(f"[red]{e}[/]")
            return None
    try:
        return top[int(choice) - 1][0]
    except (ValueError, IndexError):
        console.print("[red]Selección inválida.[/]")
        return None


def main() -> int:
    args = get_args()
    org, project, pat = get_azdo_params(args)
    profiles_dir = Path(args.profiles_dir)

    profiles = load_profiles(profiles_dir)
    if args.list_profiles:
        if not profiles:
            console.print(f"[yellow]Sin perfiles en {profiles_dir}[/]")
            return 0
        for p in profiles:
            meta = p.get("profile") or {}
            console.print(f"  {meta.get('id')}  — {meta.get('title','')}"
                          f"  [dim]({p['_path'].name})[/]")
        return 0

    release_id = args.release_id
    if not release_id:
        release_id = input("Release ID a validar: ").strip()
        if not release_id.isdigit():
            console.print("[red]Release ID inválido.[/]")
            return 1
        release_id = int(release_id)

    headers = make_headers(pat)
    console.print(f"\n[cyan]Descargando release {release_id} + "
                  f"contexto...[/]")
    rel = get_release_detail(org, project, release_id, headers,
                             args.debug)
    if not rel:
        console.print(f"[red]Release {release_id} no encontrado.[/]")
        return 1

    # ── contexto: diagnose_release hace el trabajo pesado (validator,
    # props repo, PR, artifacts) igual que la opción 50 ──
    repos = get_repositories(org, project, headers, args.debug)
    props_repo = find_properties_repo(repos, args.properties_repo)
    diag = diagnose_release(org, project, rel, headers, args,
                            props_repo, repos)

    vnames = [s.strip() for s in args.validator_stage.split(",")
              if s.strip()]
    ctx = collect_context(rel, diag, tuple(vnames))
    ctx["fetch"] = {
        "inspection_violations": lambda: fetch_inspection_violations(
            rel, headers, args.debug),
        "definition": lambda: fetch_definition(
            org, project, ctx["definition_id"], headers, args.debug),
    }

    # ── selección de perfil ──
    if args.profile:
        cand = profiles_dir / f"{args.profile}.yaml"
        if Path(args.profile).is_file():
            profile = load_profile_file(Path(args.profile))
        elif cand.is_file():
            profile = load_profile_file(cand)
        else:
            by_id = next((p for p in profiles
                          if (p.get("profile") or {}).get("id")
                          == args.profile), None)
            if not by_id:
                console.print(f"[red]Perfil '{args.profile}' no "
                              f"encontrado en {profiles_dir}[/]")
                return 1
            profile = by_id
    else:
        if not profiles:
            console.print(f"[yellow]Sin perfiles en {profiles_dir} — "
                          f"genere uno con la opción 56.[/]")
            return 1
        scored = score_profiles(profiles, ctx)
        profile = _pick_profile(scored, args)
        if not profile:
            console.print("[yellow]Sin perfil seleccionado.[/]")
            return 1

    # extends cuando el perfil vino por ruta/id directo (los del dir ya
    # se cargan resueltos en load_profiles)
    profile = resolve_profile(profile, profiles_dir)

    # ── inputs del perfil: defaults del YAML + --inputs + --set ──
    inputs = dict(profile.get("inputs") or {})
    if args.inputs:
        try:
            inputs.update(yaml.safe_load(
                Path(args.inputs).read_text(encoding="utf-8")) or {})
        except Exception as e:
            console.print(f"[red]--inputs: {e}[/]")
            return 1
    for kv in args.set:
        k, _, v = kv.partition("=")
        if k.strip():
            inputs[k.strip()] = v
    ctx["inputs"] = inputs

    # ── precondiciones + evaluación ──
    applicable, precond_fails = check_preconditions(profile, ctx)
    if not applicable:
        ev = {"results": [], "counts": {"pass": 0, "fail": 0, "warn": 0,
                                        "skip": 0},
              "sev_fail": {"HIGH": 0, "MEDIUM": 0, "LOW": 0},
              "score": 0.0, "evaluated": 0,
              "total": len(profile.get("checks") or [])}
        print_report(ctx, profile, ev, applicable, precond_fails)
        export_results(ctx, profile, ev, applicable, precond_fails,
                       org, project)
        return 3

    ev = evaluate(ctx, profile, strict=args.strict)
    print_report(ctx, profile, ev, applicable, precond_fails)
    paths = export_results(ctx, profile, ev, applicable, precond_fails,
                           org, project)
    for fmt, path in (paths or {}).items():
        if path:
            console.print(f"   {ICON_DOC} {fmt.upper()}: {path}")

    # ── fix template (opcional) ──
    if args.fix_template and ev["counts"]["fail"]:
        rules = fix_rules(ev["results"], ctx)
        if rules:
            if args.target in ("release", "both"):
                tpl = generate_release_template(
                    rules, str(release_id), ctx["pipeline_name"])
                console.print(f"\n[green]{ICON_DOC}[/] Fix template "
                              f"release ({len(rules)} reglas): {tpl}")
                console.print("[dim]Aplicar con la opción 42 "
                              "(pipeline_cd_update_release)[/]")
            if args.target in ("definition", "both"):
                def_id = args.definition_id or ctx.get("definition_id")
                if not def_id:
                    console.print("[yellow]Sin definition-id — "
                                  "omitido fix de definición[/]")
                else:
                    tpl = generate_template(
                        rules, str(def_id), ctx["pipeline_name"])
                    console.print(f"[green]{ICON_DOC}[/] Fix template "
                                  f"definición ({len(rules)} reglas): "
                                  f"{tpl}")
                    console.print("[dim]Aplicar con la opción 41 "
                                  "(pipeline_updater)[/]")
        else:
            console.print("[yellow]Las fallas no generan reglas "
                          "automáticas (fix manual/redeploy).[/]")

    # ── exit code ──
    if ev["score"] < args.threshold:
        return 2
    if ev["sev_fail"].get("HIGH"):
        return 2
    if ev["counts"]["fail"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
