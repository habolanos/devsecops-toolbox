#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azdo_secret_yaml_manager.py — Secret.yaml Manager (opción 54)

Menú interactivo sobre los pipelines CD (release definitions) de AzDO:

  1. Crear/actualizar ``secret.yaml`` (Kubernetes ``stringData``) en las
     ramas develop/qa/master (selección opcional) dentro del folder
     ``/<componente>/`` del repo de *properties*, usando las variables
     marcadas como secretas del pipeline CD más las no-secretas cuyo
     nombre contiene PASS/PASSWORD/PWD/TOKEN/API/KEY (--definition-id,
     uno o separados por comas). Muestra reporte previo y solo aplica al
     confirmar con ``s``. No sobreescribe llaves ya presentes; crea el
     archivo si no existe. Backup del archivo previo en outcome/.
  2. Validador: verifica que todas las variables secretas del CD existan
     como llaves en ``/<componente>/secret.yaml`` por rama.
  3. Validador: verifica si alguna task del pipeline CD ya lee
     ``secret.yaml`` (inputs con 'secret.yaml'/'secret.yml').
  4. Reporte de cobertura por dimensión sobre TODOS los pipelines CD
     del proyecto (o los --definition-ids dados).

IMPORTANTE: AzDO enmascara el VALOR de las variables secretas (la API
devuelve null) — el yaml genera las KEYS con valor vacío "" para que el
equipo las diligencie (o el pipeline las reemplace).

Autor: Harold Adrian
"""

import argparse
import base64
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from typing import Any, Dict, List, Optional, Tuple

try:
    from utils import get_output_dir
except ImportError:
    import os as _os
    from pathlib import Path as _Path

    def get_output_dir(default="."):
        env = _os.getenv("DEVSECOPS_OUTPUT_DIR")
        if env:
            p = _Path(env)
            p.mkdir(parents=True, exist_ok=True)
            return p
        p = _Path(default)
        p.mkdir(parents=True, exist_ok=True)
        return p

try:
    from export_manager import ExportManager
    EXPORT_MANAGER_AVAILABLE = True
except ImportError:
    ExportManager = None
    EXPORT_MANAGER_AVAILABLE = False

try:
    import requests
except ImportError:
    requests = None

try:
    import yaml
except ImportError:
    yaml = None

try:
    from rich.console import Console
    from rich.table import Table
    from rich import box
    from rich.progress import (Progress, SpinnerColumn, BarColumn,
                               TextColumn, TimeElapsedColumn)
    console = Console()
    RICH = True
except ImportError:
    console = None
    RICH = False


__version__ = "1.0.15"
API_VERSION = "7.1"
DEFAULT_ORG_URL = "https://dev.azure.com/Coppel-Retail"
DEFAULT_PROJECT = "Cadena_de_Suministros"
PROPERTIES_REPO_HINT = "properties"
SECRET_FILE = "secret.yaml"
DEFAULT_BRANCHES = ["develop", "QA"]
DEFAULT_TIMEZONE = "America/Mazatlan"


class _Progress:
    """Spinner + barra Rich para fases largas (no-op sin rich)."""

    def __init__(self, desc: str, total: int):
        self._p = None
        self._t = None
        if RICH and console and total:
            self._p = Progress(
                SpinnerColumn(),
                TextColumn("{task.description}"),
                BarColumn(),
                TextColumn("{task.completed}/{task.total}"),
                TimeElapsedColumn(),
                console=console, transient=True)
            self._t = self._p.add_task(desc, total=total)

    def __enter__(self):
        if self._p:
            self._p.start()
        return self

    def advance(self, n: int = 1) -> None:
        if self._p:
            self._p.advance(self._t, n)

    def __exit__(self, *_):
        if self._p:
            self._p.stop()


# ═══════════════════════════════════════════════════════════════════════════════
# HTTP HELPERS
# ═══════════════════════════════════════════════════════════════════════════════
def load_config() -> Dict[str, str]:
    """config.json (scm/) → azdo.pat / organization_url / project."""
    cfg_file = Path(__file__).parent.parent / "config.json"
    if cfg_file.exists():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            az = cfg.get("azdo", {})
            org_url = az.get("organization_url", "")
            return {"pat": az.get("pat", ""),
                    "org": org_url,
                    "project": az.get("project", "")}
        except Exception:
            pass
    return {}


def make_headers(pat: str) -> Dict[str, str]:
    tok = base64.b64encode(f":{pat}".encode()).decode()
    return {"Authorization": f"Basic {tok}",
            "Content-Type": "application/json"}


def vsrm(org_url: str) -> str:
    if "vsrm.dev.azure.com" in org_url:
        return org_url
    return org_url.replace("dev.azure.com", "vsrm.dev.azure.com")


LAST_ERROR = [""]


def api_get(url: str, headers: Dict, params: Dict = None,
            debug: bool = False) -> Optional[Any]:
    LAST_ERROR[0] = ""
    try:
        r = requests.get(url, headers=headers, params=params, timeout=30)
        if r.status_code == 404:
            LAST_ERROR[0] = "404 not found"
            return None
        if r.status_code >= 400:
            LAST_ERROR[0] = f"HTTP {r.status_code}"
            print(f"  ⚠  HTTP {r.status_code} "
                  f"({url.split('/_apis')[0].split('/')[-1] if '/_apis' in url else url})")
            if debug:
                print(f"[DEBUG] URL: {url}")
                print(f"[DEBUG] Body: {r.text[:400]}")
        r.raise_for_status()
        return r.json()
    except Exception as e:
        LAST_ERROR[0] = str(e)
        if debug:
            print(f"[DEBUG] GET {url}: {e}")
        return None


def api_post(url: str, headers: Dict, body: Dict,
             debug: bool = False) -> Optional[Any]:
    try:
        r = requests.post(url, headers=headers, json=body,
                          params={"api-version": API_VERSION},
                          timeout=30)
        if r.status_code >= 400 and debug:
            print(f"[DEBUG] POST {url}: {r.status_code} "
                  f"{r.text[:300]}")
        r.raise_for_status()
        return r.json()
    except Exception as e:
        if debug:
            print(f"[DEBUG] POST {url}: {e}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# AZDO — release definition, repos, items, pushes
# ═══════════════════════════════════════════════════════════════════════════════
def get_release_definition(org: str, project: str, def_id: int,
                           headers: Dict, debug: bool = False
                           ) -> Optional[Dict]:
    url = (f"{vsrm(org)}/{quote(project, safe='')}"
           f"/_apis/release/definitions/{def_id}")
    return api_get(url, headers,
                   {"api-version": API_VERSION,
                    "$expand": "environments"}, debug)


def list_release_definitions(org: str, project: str, headers: Dict,
                             debug: bool = False) -> List[Dict]:
    """TODAS las release definitions del proyecto (paginación
    x-ms-continuationtoken — VSRM ignora $skip)."""
    url = (f"{vsrm(org)}/{quote(project, safe='')}"
           f"/_apis/release/definitions")
    out: List[Dict] = []
    token = None
    while True:
        params = {"api-version": API_VERSION, "$top": 500}
        if token:
            params["continuationToken"] = token
        try:
            r = requests.get(url, headers=headers, params=params,
                             timeout=30)
            r.raise_for_status()
            data = r.json()
            out.extend(data.get("value", []))
            token = r.headers.get("x-ms-continuationtoken")
            if not token:
                break
        except Exception as e:
            LAST_ERROR[0] = str(e)
            if debug:
                print(f"[DEBUG] list defs: {e}")
            break
    return out


def get_repositories(org: str, project: str, headers: Dict,
                     debug: bool = False) -> List[Dict]:
    url = (f"{org}/{quote(project, safe='')}"
           f"/_apis/git/repositories")
    data = api_get(url, headers, {"api-version": API_VERSION}, debug)
    return (data or {}).get("value", []) if isinstance(data, dict) \
        else (data or [])


def find_properties_repo(repos: List[Dict],
                         hint: str = PROPERTIES_REPO_HINT
                         ) -> Optional[Dict]:
    for r in repos:
        if hint.lower() in (r.get("name") or "").lower():
            return r
    return repos[0] if repos else None


def component_repo_name(definition: Dict,
                        props_repo: Optional[Dict],
                        repos: Optional[List[Dict]] = None) -> str:
    """Nombre del repo Git del componente = folder dentro de properties.

    SOLO el artifact de tipo ``Git`` (source): resuelve
    definitionReference.repository por name o por id contra la lista
    de repos, excluyendo el repo de properties. Sin artifact Git
    resoluble → ``""`` (el pipeline no se procesa)."""
    pid = (props_repo or {}).get("id", "")
    by_id = {r.get("id"): (r.get("name") or "")
             for r in (repos or [])}
    candidates: List[str] = []
    for art in definition.get("artifacts", []) or []:
        if (art.get("type") or "").lower() != "git":
            continue
        ref = art.get("definitionReference") or {}
        dref = ref.get("definition") or {}          # <- el repo real
        repo = ref.get("repository") or {}
        rid = (dref.get("id") or
               (repo.get("id") if isinstance(repo, dict) else repo))
        rname = (dref.get("name") or "").strip()
        if not rname and isinstance(repo, dict):
            rname = (repo.get("name") or "").strip()
        if not rname and rid:
            rname = by_id.get(rid, "")
        if not rname:
            # alias '_<repo>' → '<repo>'
            rname = (art.get("alias") or "").lstrip("_").strip()
        if not rname:
            continue
        if rid and rid == pid:
            continue
        if "properties" in rname.lower():
            continue
        candidates.append(rname)
    if candidates:
        dnorm = re.sub(r"[-_\s]", "",
                       (definition.get("name") or "").lower())
        for c in candidates:
            cnorm = re.sub(r"[-_\s]", "", c.lower())
            if cnorm and cnorm in dnorm:
                return c
        return candidates[0]
    return ""


def var_value(definition: Dict, name: str) -> str:
    """Valor de una variable no secreta del CD (release → stages)."""
    v = (definition.get("variables") or {}).get(name)
    if v and v.get("value"):
        return str(v["value"])
    for env in definition.get("environments", []) or []:
        v = (env.get("variables") or {}).get(name)
        if v and v.get("value"):
            return str(v["value"])
    return ""


_NAME_SECRET_RX = re.compile(
    r"PASS|PASSWORD|PWD|TOKEN|API|KEY|USER|GSA|KSA")


def secret_variables(definition: Dict) -> Dict[str, Dict[str, Any]]:
    """{var_name: {scope, secret, value}} — variables ``isSecret:true``
    MÁS las no-secretas cuyo nombre contiene
    PASS/PASSWORD/PWD/TOKEN/API/KEY/USER/GSA/KSA (release + stages).

    ``value`` viene vacío para las marcadas secret (AzDO las enmascara)
    y con el valor real para las no-secretas matcheadas por nombre."""
    out: Dict[str, Dict[str, Any]] = {}

    def _scan(vars_map: Optional[Dict], scope: str) -> None:
        for vn, vinfo in (vars_map or {}).items():
            if not isinstance(vinfo, dict):
                continue
            secret = bool(vinfo.get("isSecret"))
            if not secret and not _NAME_SECRET_RX.search(vn):
                continue
            # primer scope gana (release > stage), salvo upgrade
            # no-secreta → secreta (su valor ya viene enmascarado)
            if vn in out and (out[vn]["secret"] or not secret):
                continue
            val = "" if secret else str(vinfo.get("value") or "")
            out[vn] = {"scope": scope, "secret": secret,
                       "value": val}

    _scan(definition.get("variables"), "release")
    for env in definition.get("environments", []) or []:
        _scan(env.get("variables"),
              f"stage:{env.get('name', '?')}")
    return out


def get_file_content(org: str, project: str, repo_id: str, path: str,
                     branch: str, headers: Dict,
                     debug: bool = False) -> Optional[str]:
    url = (f"{org}/{quote(project, safe='')}"
           f"/_apis/git/repositories/{repo_id}/items")
    data = api_get(url, headers,
                   {"api-version": API_VERSION,
                    "path": path,
                    "versionDescriptor.version": branch,
                    "versionDescriptor.versionType": "branch",
                    "includeContent": "true"}, debug)
    if not data:
        return None
    return data.get("content")


def resolve_branches(org: str, project: str, repo_id: str,
                     wanted: List[str], headers: Dict,
                     debug: bool = False) -> List[str]:
    """Mapea los nombres dados a los nombres REALES de rama
    (case-insensitive: 'qa' → 'QA')."""
    url = (f"{org}/{quote(project, safe='')}"
           f"/_apis/git/repositories/{repo_id}/refs")
    data = api_get(url, headers,
                   {"api-version": API_VERSION,
                    "filter": "heads/"}, debug)
    real = {}
    for ref in (data or {}).get("value", []):
        n = ref.get("name", "")
        if n.startswith("refs/heads/"):
            real[n[11:].lower()] = n[11:]
    return [real.get(b.lower(), b) for b in wanted]


def get_branch_head(org: str, project: str, repo_id: str, branch: str,
                    headers: Dict, debug: bool = False
                    ) -> Optional[str]:
    url = (f"{org}/{quote(project, safe='')}"
           f"/_apis/git/repositories/{repo_id}/refs")
    data = api_get(url, headers,
                   {"api-version": API_VERSION,
                    "filter": f"heads/{branch}"}, debug)
    for ref in (data or {}).get("value", []):
        if ref.get("name", "").endswith(f"heads/{branch}"):
            return ref.get("objectId")
    return None


def push_file(org: str, project: str, repo_id: str, branch: str,
              old_sha: str, path: str, content: str, comment: str,
              headers: Dict, exists: bool,
              debug: bool = False) -> Optional[Dict]:
    url = (f"{org}/{quote(project, safe='')}"
           f"/_apis/git/repositories/{repo_id}/pushes")
    body = {
        "refUpdates": [{"name": f"refs/heads/{branch}",
                        "oldObjectId": old_sha}],
        "commits": [{"comment": comment,
                     "changes": [{
                         "changeType": "edit" if exists else "add",
                         "item": {"path": path},
                         "newContent": {"content": content,
                                        "contentType": "rawtext"}}]}]}
    return api_post(url, headers, body, debug)


# ═══════════════════════════════════════════════════════════════════════════════
# YAML secret.yaml (stringData) — sin yaml lib para merge seguro
# ═══════════════════════════════════════════════════════════════════════════════
_SECRET_DATA_RX = re.compile(r"PASS|PASSWORD|TOKEN")


def split_secret_keys(keys: List[str]) -> Tuple[List[str], List[str]]:
    """(stringData keys, data keys) — PASS/PASSWORD/TOKEN van a data:."""
    data = [k for k in keys if _SECRET_DATA_RX.search(k)]
    sd = [k for k in keys if not _SECRET_DATA_RX.search(k)]
    return sd, data


def section_keys(text: str, section: str) -> List[str]:
    """Llaves presentes bajo ``<section>:`` (stringData/data) del yaml."""
    if not text:
        return []
    if yaml:
        try:
            doc = yaml.safe_load(text) or {}
            sd = doc.get(section) or {}
            return [str(k) for k in sd.keys()]
        except Exception:
            pass
    keys, in_sec = [], False
    for ln in text.splitlines():
        if re.match(rf"^{re.escape(section)}:\s*$", ln):
            in_sec = True
            continue
        if in_sec:
            if ln.strip() and not ln.startswith((" ", "\t")):
                break
            m = re.match(r"^\s+([A-Za-z0-9_\-.\[\]]+)\s*:", ln)
            if m:
                keys.append(m.group(1))
    return keys


def stringdata_keys(text: str) -> List[str]:
    return section_keys(text, "stringData")


def all_secret_keys(text: str) -> set:
    """Llaves en stringData + data."""
    return set(section_keys(text, "stringData")) | \
        set(section_keys(text, "data"))


def _filled_in(text: str, section: str) -> List[str]:
    if not text:
        return []
    if yaml:
        try:
            doc = yaml.safe_load(text) or {}
            sd = doc.get(section) or {}
            return [str(k) for k, v in sd.items()
                    if v not in (None, "", "''", '""')]
        except Exception:
            pass
    keys, in_sec = [], False
    for ln in text.splitlines():
        if re.match(rf"^{re.escape(section)}:\s*$", ln):
            in_sec = True
            continue
        if in_sec:
            if ln.strip() and not ln.startswith((" ", "\t")):
                break
            m = re.match(r"^\s+([A-Za-z0-9_\-.]+)\s*:\s*(.*)$", ln)
            if m and m.group(2).strip() not in (
                    "", "''", '""', "~", "null", "Null", "NULL"):
                keys.append(m.group(1))
    return keys


def stringdata_filled_keys(text: str) -> List[str]:
    """Llaves con valor NO vacío en stringData + data."""
    return list(set(_filled_in(text, "stringData"))
                | set(_filled_in(text, "data")))


def merge_secret_yaml(existing: Optional[str], name: str,
                      sd_keys: List[str], data_keys: List[str],
                      namespace: str = "",
                      values: Optional[Dict[str, str]] = None
                      ) -> Tuple[str, List[str], List[str]]:
    """Fusiona llaves nuevas sin sobreescribir existentes, en
    stringData y data según corresponda.

    Retorna (yaml_final, keys_nuevas, keys_ya_existentes).

    ``values``: valor real de variables NO-secretas (matcheadas por
    nombre) — en stringData va plano; en data se codifica base64
    (K8s lo exige)."""
    values = values or {}

    def _data_val(k: str) -> str:
        v = values.get(k, "")
        return base64.b64encode(str(v).encode()).decode() if v else ""

    sd_keys = sorted(set(sd_keys))
    data_keys = sorted(set(data_keys))
    keys = sd_keys + data_keys
    old = all_secret_keys(existing or "")
    new_sd = [k for k in sd_keys if k not in old]
    new_dt = [k for k in data_keys if k not in old]
    new_keys = new_sd + new_dt
    keep_keys = [k for k in keys if k in old]

    if existing:
        try:
            doc = yaml.safe_load(existing) if yaml else None
        except Exception:
            doc = None
        if isinstance(doc, dict):
            doc.setdefault("apiVersion", "v1")
            doc.setdefault("kind", "Secret")
            meta = doc.setdefault("metadata", {})
            meta.setdefault("name", name)
            if namespace:
                meta["namespace"] = namespace
            sd = doc.get("stringData")
            if not isinstance(sd, dict):
                sd = {}
            for k in new_sd:
                sd[k] = values.get(k, "")
            if new_sd or sd:
                doc["stringData"] = sd
            dt = doc.get("data")
            if not isinstance(dt, dict):
                dt = {}
            for k in new_dt:
                dt[k] = _data_val(k)
            if new_dt or dt:
                doc["data"] = dt
            return (yaml.safe_dump(doc, sort_keys=False,
                                   allow_unicode=True),
                    new_keys, keep_keys)
        # no parseable → insertar líneas en cada sección
        add_sd = "".join(
            f'  {k}: {json.dumps(str(values.get(k, "")))}\n'
            for k in new_sd)
        add_dt = "".join(f'  {k}: "{_data_val(k)}"\n'
                         for k in new_dt)
        lines = existing.splitlines(keepends=True)
        for i, ln in enumerate(lines):
            if add_sd and re.match(r"^stringData:\s*$", ln.rstrip()):
                lines.insert(i + 1, add_sd)
                add_sd = ""
            elif add_dt and re.match(r"^data:\s*$", ln.rstrip()):
                lines.insert(i + 1, add_dt)
                add_dt = ""
        tail = ""
        if add_sd:
            tail += "\nstringData:\n" + add_sd
        if add_dt:
            tail += "\ndata:\n" + add_dt
        return ("".join(lines).rstrip("\n") + tail + "\n",
                new_keys, keep_keys)

    # archivo nuevo
    meta: Dict[str, str] = {"name": name}
    if namespace:
        meta["namespace"] = namespace
    doc: Dict[str, Any] = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": meta,
        "type": "Opaque",
    }
    if sd_keys:
        doc["stringData"] = {k: values.get(k, "") for k in sd_keys}
    if data_keys:
        doc["data"] = {k: _data_val(k) for k in data_keys}
    if yaml:
        text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    else:
        text = (f"apiVersion: v1\nkind: Secret\nmetadata:\n"
                f"  name: {name}\n"
                + (f"  namespace: {namespace}\n" if namespace else "")
                + "type: Opaque\n")
        if sd_keys:
            text += "stringData:\n" + "".join(
                f'  {k}: {json.dumps(str(values.get(k, "")))}\n'
                for k in sd_keys)
        if data_keys:
            text += "data:\n" + "".join(
                f'  {k}: "{_data_val(k)}"\n' for k in data_keys)
    return text, new_keys, keep_keys


def tasks_read_secret_yaml(definition: Dict) -> List[Dict]:
    """Tasks del CD cuyos inputs mencionan secret.yaml/secret.yml."""
    rx = re.compile(r"secret\.ya?ml", re.I)
    hits: List[Dict] = []
    for env in definition.get("environments", []) or []:
        for ph in env.get("deployPhases", []) or []:
            for t in ph.get("workflowTasks", []) or []:
                blob = json.dumps(t.get("inputs") or {})
                if rx.search(blob):
                    hits.append({"stage": env.get("name", ""),
                                 "task": t.get("name", ""),
                                 "enabled": bool(
                                     t.get("enabled", True))})
    return hits


def parse_ids(text: str) -> List[int]:
    return [int(x) for x in re.findall(r"\d+", text or "")]


# ═══════════════════════════════════════════════════════════════════════════════
# REPORTES (consola)
# ═══════════════════════════════════════════════════════════════════════════════
def _print(txt: str = "") -> None:
    if RICH and console:
        console.print(txt)
    else:
        print(re.sub(r"\[/?[^\]]+\]", "", txt))


def plan_rows(defs_ctx: List[Dict], branches: List[str]) -> List[Dict]:
    """Reporte previo: por def×rama qué se crearía/actualizaría."""
    rows = []
    for ctx in defs_ctx:
        comp = ctx["component"]
        svars = sorted(ctx["secret_vars"].keys())
        for br in branches:
            info = ctx["files"].get(br, {})
            exists = info.get("exists", False)
            merged = info.get("new_keys", [])
            kept = info.get("keep_keys", [])
            rows.append({
                "def_id": ctx["def_id"], "name": ctx["name"],
                "component": comp, "branch": br,
                "path": f"/{comp}/{SECRET_FILE}",
                "file": "existe" if exists else "NUEVO",
                "total_vars": len(svars),
                "a_crear": len(merged), "existentes": len(kept),
                "keys_nuevas": merged, "branch_missing":
                    info.get("branch_missing", False)})
    return rows


def print_plan(rows: List[Dict]) -> None:
    _print("\n[bold]═══ Reporte previo — secret.yaml ═══[/]")
    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("DEF ID", "PIPELINE", "REPOSITORIO", "RAMA",
                    "ARCHIVO", "VARS", "NUEVAS", "YA EXISTEN",
                    "LLAVES NUEVAS"):
            t.add_column(col, overflow="fold")
        for r in rows:
            if r["branch_missing"]:
                estado = "[red]rama inexistente[/]"
            else:
                estado = f"{r['file']}"
            t.add_row(str(r["def_id"]), r["name"], r["component"],
                      r["branch"], estado, str(r["total_vars"]),
                      str(r["a_crear"]), str(r["existentes"]),
                      ", ".join(r["keys_nuevas"][:8])
                      + ("…" if len(r["keys_nuevas"]) > 8 else ""))
        console.print(t)
    else:
        for r in rows:
            print(f"  [{r['def_id']}] {r['name']} | {r['component']} | "
                  f"{r['branch']} | {r['file']} | "
                  f"vars:{r['total_vars']} "
                  f"nuevas:{r['a_crear']} exist:{r['existentes']}")


def print_validation(rows: List[Dict]) -> None:
    _print("\n[bold]═══ Validación variables secretas vs secret.yaml "
           "═══[/]")
    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("DEF ID", "PIPELINE", "REPOSITORIO", "RAMA",
                    "VARIABLE", "EN SECRET.YAML"):
            t.add_column(col, overflow="fold")
        for r in rows:
            ok = r["present"]
            t.add_row(str(r["def_id"]), r["name"], r["component"],
                      r["branch"], r["var"],
                      "[green]OK[/]" if ok else "[red]FALTA[/]")
        console.print(t)
    else:
        for r in rows:
            print(f"  [{r['def_id']}] {r['component']} {r['branch']} "
                  f"{r['var']} "
                  f"{'OK' if r['present'] else 'FALTA'}")


def print_task_hits(ctx_list: List[Dict]) -> None:
    _print("\n[bold]═══ Validación lectura de secret.yaml en tasks "
           "═══[/]")
    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("DEF ID", "PIPELINE", "REPOSITORIO", "STAGE",
                    "TASK", "LEE SECRET.YAML"):
            t.add_column(col, overflow="fold")
        for ctx in ctx_list:
            if not ctx["task_hits"]:
                t.add_row(str(ctx["def_id"]), ctx["name"],
                          ctx["component"], "—", "—", "[red]NO[/]")
            for h in ctx["task_hits"]:
                t.add_row(str(ctx["def_id"]), ctx["name"],
                          ctx["component"], h["stage"], h["task"],
                          "[green]SI[/]" if h["enabled"]
                          else "[yellow]SI (deshabilitada)[/]")
        console.print(t)
    else:
        for ctx in ctx_list:
            hits = ctx["task_hits"]
            print(f"  [{ctx['def_id']}] {ctx['name']} "
                  f"({ctx['component']}): "
                  + ("; ".join(f"{h['stage']}/{h['task']}"
                              for h in hits) if hits else "NO"))


# ═══════════════════════════════════════════════════════════════════════════════
# NÚCLEO
# ═══════════════════════════════════════════════════════════════════════════════
def load_contexts(org: str, project: str, headers: Dict, ids: List[int],
                  props_repo: Optional[Dict],
                  repos: Optional[List[Dict]] = None,
                  debug: bool = False,
                  quiet: bool = False) -> List[Dict]:
    """Por cada defId: definition + secret vars + componente.

    Paralelo (>4 ids). ``quiet`` suprime los ✘ por def (modo
    listado completo) y solo imprime el total omitido."""
    def _one(did: int) -> Tuple[Optional[Dict], str]:
        definition = get_release_definition(org, project, did,
                                            headers, debug)
        if not definition:
            return None, (f"no encontrado "
                          f"({LAST_ERROR[0] or 'sin detalle'}) — "
                          f"¿es un release/CD, no CI?")
        comp = component_repo_name(definition, props_repo, repos)
        if not comp:
            return None, "sin artifact Git source"
        svars = secret_variables(definition)
        hits = tasks_read_secret_yaml(definition)
        ns = var_value(definition, "artifact.namespace")
        return {"def_id": did,
                "name": definition.get("name", str(did)),
                "component": comp, "secret_vars": svars,
                "task_hits": hits, "files": {},
                "namespace": ns}, ""

    if len(ids) > 4:
        from concurrent.futures import (ThreadPoolExecutor,
                                        as_completed)
        ordered: Dict[int, Tuple] = {}
        with _Progress(f"Cargando {len(ids)} definiciones CD…",
                       len(ids)) as prog, \
                ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(_one, did): i
                    for i, did in enumerate(ids)}
            for f in as_completed(futs):
                ordered[futs[f]] = f.result()
                prog.advance()
        results = [ordered[i] for i in range(len(ids))]
    else:
        results = [_one(d) for d in ids]

    ctxs, skipped = [], 0
    for (ctx, err), did in zip(results, ids):
        if ctx:
            ctxs.append(ctx)
            continue
        skipped += 1
        if not quiet:
            _print(f"[red]  ✘ definitionId {did}: {err} — "
                   f"omitido[/]")
    if quiet and skipped:
        _print(f"[dim]{skipped} pipeline(s) omitidos (sin artifact "
               f"Git / no encontrados)[/]")
    return ctxs


def scan_files(org: str, project: str, headers: Dict, ctxs: List[Dict],
               props_repo_id: str, branches: List[str],
               debug: bool) -> None:
    """Carga contenido actual de secret.yaml por rama + plan de merge."""
    with _Progress(f"Escaneando secret.yaml ×{len(branches)} ramas "
                   f"({len(ctxs)} pipelines)…",
                   len(ctxs) * len(branches)) as prog:
        for ctx in ctxs:
            comp = ctx["component"]
            path = f"/{comp}/{SECRET_FILE}"
            svars = sorted(ctx["secret_vars"].keys())
            for br in branches:
                head = get_branch_head(org, project, props_repo_id,
                                       br, headers, debug)
                info: Dict[str, Any] = {"head": head,
                                        "branch_missing": not head,
                                        "exists": False,
                                        "content": None,
                                        "new_keys": [],
                                        "keep_keys": [],
                                        "final_text": ""}
                if head:
                    cur = get_file_content(org, project,
                                           props_repo_id, path, br,
                                           headers, debug)
                    info["exists"] = cur is not None
                    info["content"] = cur
                    sd, dt = split_secret_keys(svars)
                    vals = {k: ctx["secret_vars"][k].get("value", "")
                            for k in svars}
                    text, newk, keep = merge_secret_yaml(
                        cur, comp, sd, dt,
                        ctx.get("namespace", ""), vals)
                    info["final_text"] = text
                    info["new_keys"] = newk
                    info["keep_keys"] = keep
                ctx["files"][br] = info
                prog.advance()


def apply_plan(org: str, project: str, headers: Dict, ctxs: List[Dict],
               props_repo_id: str, branches: List[str], outdir,
               debug: bool) -> List[Dict]:
    """Push de secret.yaml por def×rama + backup local previo."""
    results = []
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    for ctx in ctxs:
        comp = ctx["component"]
        path = f"/{comp}/{SECRET_FILE}"
        for br in branches:
            info = ctx["files"].get(br, {})
            if info.get("branch_missing"):
                results.append({**ctx, "branch": br,
                                "status": "SKIP-rama-inexistente"})
                continue
            if not info.get("new_keys") and info.get("exists"):
                results.append({**ctx, "branch": br,
                                "status": "OK-sin-cambios"})
                continue
            # backup del archivo previo (si existe)
            if info.get("exists") and info.get("content"):
                bkp = outdir / (f"secret_yaml_backup_{comp}_{br}_"
                                f"{ts}.yaml")
                bkp.write_text(info["content"], encoding="utf-8")
                info["backup"] = str(bkp)
            resp = push_file(
                org, project, props_repo_id, br,
                info["head"], path, info["final_text"],
                f"chore: secret.yaml {comp} ({len(info['new_keys'])} "
                f"llaves nuevas)",
                headers, info["exists"], debug)
            results.append({**ctx, "branch": br,
                            "status": "APLICADO" if resp else "ERROR",
                            "backup": info.get("backup", "")})
    return results


def validate_vars(org: str, project: str, headers: Dict,
                  ctxs: List[Dict], props_repo_id: str,
                  branches: List[str], debug: bool) -> List[Dict]:
    """Matriz var×rama: presente en secret.yaml?"""
    rows = []
    for ctx in ctxs:
        comp = ctx["component"]
        path = f"/{comp}/{SECRET_FILE}"
        for br in branches:
            cur = get_file_content(org, project, props_repo_id, path,
                                   br, headers, debug)
            keys = all_secret_keys(cur or "")
            for vn in sorted(ctx["secret_vars"].keys()):
                rows.append({"def_id": ctx["def_id"],
                             "name": ctx["name"], "component": comp,
                             "branch": br,
                             "var": vn, "present": vn in keys})
    return rows


def coverage_report(org: str, project: str, headers: Dict,
                    ctxs: List[Dict], props_repo_id: str,
                    branches: List[str], debug: bool
                    ) -> Tuple[List[Dict], Dict[str, float]]:
    """Reporte de cobertura por dimensión: archivo existe?, vars
    presentes?, vars con valor?. Paralelo por pipeline."""
    def _scan(ctx: Dict) -> Tuple[List[Dict], str, bool, bool]:
        comp = ctx["component"]
        path = f"/{comp}/{SECRET_FILE}"
        svars = sorted(ctx["secret_vars"].keys())
        crows: List[Dict] = []
        comp_has_file = False
        branches_ok = 0
        for br in branches:
            cur = get_file_content(org, project, props_repo_id, path,
                                   br, headers, debug)
            keys = all_secret_keys(cur or "")
            filled = set(stringdata_filled_keys(cur or ""))
            present = [v for v in svars if v in keys]
            withval = [v for v in svars if v in filled]
            exists = cur is not None
            comp_has_file = comp_has_file or exists
            branches_ok += int(exists)
            crows.append({
                "def_id": ctx["def_id"], "name": ctx["name"],
                "component": comp, "branch": br,
                "file": exists, "nvars": len(svars),
                "present": len(present), "filled": len(withval),
                "missing": [v for v in svars if v not in keys],
                "empty": [v for v in present if v not in filled]})
        return crows, comp, comp_has_file, \
            branches_ok == len(branches)

    if len(ctxs) > 4:
        from concurrent.futures import (ThreadPoolExecutor,
                                        as_completed)
        ordered: Dict[int, Tuple] = {}
        with _Progress(f"Revisando secret.yaml ×{len(branches)} "
                       f"ramas ({len(ctxs)} pipelines)…",
                       len(ctxs)) as prog, \
                ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(_scan, c): i
                    for i, c in enumerate(ctxs)}
            for f in as_completed(futs):
                ordered[futs[f]] = f.result()
                prog.advance()
        results = [ordered[i] for i in range(len(ctxs))]
    else:
        results = [_scan(c) for c in ctxs]

    rows: List[Dict] = []
    comps_ok, comps_all, pipes_ok = set(), set(), set()
    for crows, comp, has_file, pipe_ok in results:
        rows.extend(crows)
        comps_all.add(comp)
        if has_file:
            comps_ok.add(comp)
        if pipe_ok:
            pipes_ok.add(crows[0]["def_id"])
    tot_vars = sum(r["nvars"] for r in rows)
    summary = {
        "repositorios": (100.0 * len(comps_ok) / len(comps_all)
                         if comps_all else 0.0),
        "pipelines": (100.0 * len(pipes_ok) / len(ctxs)
                      if ctxs else 0.0),
        "archivos": (100.0 * sum(1 for r in rows if r["file"])
                     / len(rows) if rows else 0.0),
        "variables_en_yaml": (100.0 * sum(r["present"] for r in rows)
                              / tot_vars if tot_vars else 0.0),
        "variables_con_valor": (
            100.0 * sum(r["filled"] for r in rows) / tot_vars
            if tot_vars else 0.0),
    }
    return rows, summary


def print_coverage(rows: List[Dict], summary: Dict[str, float],
                   branches: List[str]) -> None:
    _print("\n[bold]═══ Reporte de cobertura secret.yaml ═══[/]")
    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("DEF ID", "PIPELINE", "REPOSITORIO", "RAMA",
                    "ARCHIVO", "VARS", "EN YAML", "CON VALOR",
                    "FALTANTES"):
            t.add_column(col, overflow="fold")
        for r in rows:
            faltan = ", ".join(r["missing"][:5]) \
                + ("…" if len(r["missing"]) > 5 else "")
            vacios = (" (vacíos: "
                      + ", ".join(r["empty"][:4])
                      + ("…" if len(r["empty"]) > 4 else "")
                      + ")") if r["empty"] else ""
            t.add_row(str(r["def_id"]), r["name"], r["component"],
                      r["branch"],
                      "[green]SI[/]" if r["file"] else "[red]NO[/]",
                      str(r["nvars"]), str(r["present"]),
                      str(r["filled"]),
                      f"[red]{faltan}[/]{vacios}"
                      if faltan or vacios else "[green]OK[/]")
        console.print(t)
        s = Table(box=box.ROUNDED, title="Cobertura por dimensión")
        s.add_column("DIMENSIÓN")
        s.add_column("%")
        labels = {"repositorios": "Repositorios (archivo existe)",
                  "pipelines": "Pipelines CD (archivo en todas las ramas)",
                  "archivos": "Archivos secret.yaml por rama",
                  "variables_en_yaml": "Variables secretas en yaml",
                  "variables_con_valor": "Variables con valor"}
        for k, lbl in labels.items():
            pct = summary[k]
            col = "green" if pct == 100 else ("yellow" if pct >= 50
                                              else "red")
            s.add_row(lbl, f"[{col}]{pct:.1f}%[/]")
        console.print(s)
    else:
        for r in rows:
            print(f"  [{r['def_id']}] {r['component']}@{r['branch']} "
                  f"file={r['file']} vars={r['present']}/"
                  f"{r['nvars']} con_valor={r['filled']}")
        for k, v in summary.items():
            print(f"  {k}: {v:.1f}%")


# ═══════════════════════════════════════════════════════════════════════════════
# CLI + MENÚ
# ═══════════════════════════════════════════════════════════════════════════════
def get_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Secret.yaml Manager — menú interactivo AzDO")
    p.add_argument("--pat", default="",
                   help="PAT (o azdo.pat en config.json)")
    p.add_argument("--org", "-g", default="",
                   help="Org URL (o azdo.organization_url en config.json)")
    p.add_argument("--project", "-p", default="",
                   help="Proyecto (o azdo.project en config.json / "
                        "se pregunta en el menú)")
    p.add_argument("--action", choices=["create", "validate-vars",
                                        "validate-tasks", "report",
                                        "menu"],
                   default="menu")
    p.add_argument("--definition-ids", default="",
                   help="Ids separados por comas (o uno solo)")
    p.add_argument("--branches", default="develop,QA",
                   help="Ramas destino de properties")
    p.add_argument("--properties-repo", default=PROPERTIES_REPO_HINT)
    p.add_argument("--namespace", default="",
                   help="metadata.namespace si el CD no trae la "
                        "variable artifact.namespace")
    p.add_argument("--yes", action="store_true",
                   help="Aplicar sin pedir confirmación (create)")
    p.add_argument("--debug", action="store_true")
    return p.parse_args()


def _flat(rows: List[Dict]) -> List[Dict]:
    """Filas listas para export: sin dicts internos; listas → csv."""
    skip = {"files", "task_hits", "secret_vars"}
    return [{k: (", ".join(str(x) for x in v)
                 if isinstance(v, list) else v)
             for k, v in r.items() if k not in skip}
            for r in rows]


def export_results(action: str, rows: List[Dict], org: str,
                   project: str,
                   summary: Optional[Dict] = None) -> None:
    """JSON + HTML a outcome/ vía ExportManager (patrón de las demás
    opciones del toolbox)."""
    if not EXPORT_MANAGER_AVAILABLE:
        _print("[yellow]⚠ export_manager no disponible — "
               "sin export[/]")
        return
    mgr = ExportManager(f"azdo_secret_yaml_{action}", __version__)
    flat = _flat(rows)
    res = mgr.export_default(
        flat, summary=summary or {}, organization=org,
        project=project, timezone=DEFAULT_TIMEZONE,
        title=f"Secret.yaml — {action}")
    res["excel"] = mgr.export_excel(
        flat, sheet_name=f"secret_yaml_{action}"[:31],
        summary=summary or {})
    _print(f"[dim]📄 JSON: {res.get('json')}[/]")
    _print(f"[dim]🌐 HTML: {res.get('html')}[/]")
    if res.get("excel"):
        _print(f"[dim]📊 Excel: {res['excel']}[/]")
    else:
        _print("[yellow]⚠ Excel omitido (falta pandas/openpyxl "
               "o sin datos)[/]")


def _ask(prompt: str, default: str = "") -> str:
    val = input(f"{prompt}"
                + (f" [{default}]" if default else "") + ": ").strip()
    return val or default


def main() -> int:
    if requests is None:
        print("❌ Falta 'requests' (pip install requests)")
        return 2
    args = get_args()
    cfg = load_config()
    pat = args.pat or cfg.get("pat", "")
    if not pat:
        print("❌ Falta PAT: --pat o azdo.pat en config.json")
        return 2
    org = (args.org or cfg.get("org") or DEFAULT_ORG_URL).rstrip("/")
    headers = make_headers(pat)

    _print("[bold cyan]🔐 Secret.yaml Manager — AzDO CD[/] "
           f"[dim]v{__version__}[/]")

    project = args.project or cfg.get("project") or _ask(
        "Proyecto AzDO donde buscar los definitionId", DEFAULT_PROJECT)
    _print(f"[dim]Org:[/] {org}  [dim]Proyecto:[/] {project}")

    action = args.action
    while True:
        if action == "menu":
            print("\n  1) Crear/actualizar secret.yaml (develop/qa/master)")
            print("  2) Validar variables secretas en secret.yaml")
            print("  3) Validar lectura de secret.yaml en tasks del CD")
            print("  4) Reporte de cobertura por dimensión")
            print("  0) Salir")
            sel = _ask("Opción", "1")
            if sel == "0":
                return 0
            action = {"1": "create", "2": "validate-vars",
                      "3": "validate-tasks", "4": "report"}.get(
                          sel, "menu")
            if action == "menu":
                continue

        # ids: opción 4 (report) lista TODOS los pipelines CD del
        # proyecto salvo --definition-ids explícito; el resto pregunta
        if action == "report" and not args.definition_ids:
            _print("[dim]Listando pipelines CD del proyecto…[/]")
            defs = list_release_definitions(org, project, headers,
                                            args.debug)
            ids = [d["id"] for d in defs]
            _print(f"[dim]{len(ids)} pipelines CD encontrados[/]")
        else:
            ids = parse_ids(args.definition_ids) or parse_ids(
                _ask("definitionId(s) del pipeline CD "
                     "(comas para varios)"))
        if not ids:
            _print("[red]Sin definitionId válido[/]")
            action = "menu"
            continue

        branches = [b.strip() for b in args.branches.split(",") if b.strip()]
        if action == "create" and not args.definition_ids:
            branches = [b.strip() for b in _ask(
                "Ramas destino (comas)", ",".join(branches)).split(",")
                if b.strip()]
        repos = get_repositories(org, project, headers, args.debug)
        props_repo = find_properties_repo(
            repos, args.properties_repo)
        if not props_repo:
            _print("[red]✘ Repo de properties no encontrado[/]")
            return 1
        _print(f"[dim]Repo properties:[/] {props_repo.get('name')}")
        branches = resolve_branches(org, project, props_repo["id"],
                                    branches, headers, args.debug)

        ctxs = load_contexts(org, project, headers, ids, props_repo,
                             repos, args.debug,
                             quiet=(action == "report"))
        if not ctxs:
            _print("[red]Ningún definitionId resolvió[/]")
            action = "menu"
            continue

        outdir = get_output_dir("outcome")

        if action == "create":
            for ctx in ctxs:
                if not ctx.get("namespace"):
                    ctx["namespace"] = args.namespace or _ask(
                        f"Namespace para '{ctx['component']}' "
                        "(el CD no tiene variable "
                        "artifact.namespace)")
                    if not ctx["namespace"]:
                        _print("[yellow]⚠ sin namespace — "
                               "metadata quedará sin él[/]")
            scan_files(org, project, headers, ctxs, props_repo["id"],
                       branches, args.debug)
            rows = plan_rows(ctxs, branches)
            print_plan(rows)
            if not args.yes:
                if _ask("¿Aplicar? (s/n)", "n").lower() != "s":
                    _print("[yellow]Cancelado por el usuario[/]")
                    action = "menu"
                    args.definition_ids = ""
                    continue
            res = apply_plan(org, project, headers, ctxs,
                             props_repo["id"], branches, outdir,
                             args.debug)
            for r in res:
                _print(f"  [{r['def_id']}] {r['component']}@{r['branch']}"
                       f" → {r['status']}"
                       + (f" (backup: {r['backup']})"
                          if r.get("backup") else ""))
            export_results("create", res, org, project)
        elif action == "validate-vars":
            rows = validate_vars(org, project, headers, ctxs,
                                 props_repo["id"], branches,
                                 args.debug)
            print_validation(rows)
            nmiss = sum(1 for r in rows if not r["present"])
            _print(f"\n[{'red' if nmiss else 'green'}]"
                   f"{nmiss} variable(s) faltante(s)[/]")
            export_results("validate-vars", rows, org, project,
                           {"faltantes": nmiss})
        elif action == "validate-tasks":
            print_task_hits(ctxs)
            trows = []
            for c in ctxs:
                if not c["task_hits"]:
                    trows.append({"def_id": c["def_id"],
                                  "name": c["name"],
                                  "component": c["component"],
                                  "stage": "", "task": "",
                                  "lee_secret_yaml": "NO"})
                for h in c["task_hits"]:
                    trows.append({"def_id": c["def_id"],
                                  "name": c["name"],
                                  "component": c["component"],
                                  "stage": h["stage"],
                                  "task": h["task"],
                                  "lee_secret_yaml":
                                      "SI" if h["enabled"]
                                      else "SI (deshabilitada)"})
            export_results("validate-tasks", trows, org, project)
        elif action == "report":
            rows, summary = coverage_report(
                org, project, headers, ctxs, props_repo["id"],
                branches, args.debug)
            print_coverage(rows, summary, branches)
            export_results(
                "report", rows, org, project,
                {k: f"{v:.1f}%" for k, v in summary.items()})

        # en modo menú vuelve al ciclo; en modo CLI sale
        if args.action != "menu":
            return 0
        action = "menu"
        args.definition_ids = ""


if __name__ == "__main__":
    sys.exit(main())
