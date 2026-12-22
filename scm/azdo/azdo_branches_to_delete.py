#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azdo_branches_to_delete.py

Genera el JSON con estructura `branches_to_delete` a partir del nombre del
repositorio y la lista de ramas — entrada típica para borrar ramas vía AzDO
Update Refs API (POST _apis/git/repositories/{id}/refs con newObjectId = 0000…):

    {
        "organization": "Coppel-Retail",
        "project": "Cadena_de_Suministros",
        "repositories": [
            {
                "name": "repo-name",
                "branches_to_delete": [
                    {"name": "feature/x", "commit_id": "<sha>"},
                    ...
                ]
            }
        ]
    }

El commit_id es el `objectId` de GET .../repositories/{id}/refs?filter=heads/
(una sola llamada por repo, no N).

Uso:
    python azdo_branches_to_delete.py --repo ps-om-com-x --branches "a,b,c"
    python azdo_branches_to_delete.py --input branches_plan.json
    python azdo_branches_to_delete.py          # interactivo

Formato --input (json):
    [{"name": "repo", "branches": ["a", "b"]}, ...]
    o {"repositories": [{"name": "repo", "branches": "a,b"}]}

Exit code: 0 — al menos una rama resuelta; 1 — ninguna rama encontrada,
               o faltantes existentes con --strict; 2 — error de config/args.

Autor: Harold Adrian
"""

import argparse
import base64
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

# --- Directorio de salida centralizado ---
try:
    from utils import get_output_dir
except ImportError:
    import os as _os
    from pathlib import Path as _Path
    def get_output_dir(default="."):
        env = _os.getenv("DEVSECOPS_OUTPUT_DIR")
        if env:
            p = _Path(env)
        else:
            p = _Path(default)
        p.mkdir(parents=True, exist_ok=True)
        return p

__version__ = "1.0.1"
__author__  = "Harold Adrian"
API_VERSION = "7.1"
DEFAULT_ORG_URL = "https://dev.azure.com/Coppel-Retail"
DEFAULT_PROJECT = "Cadena_de_Suministros"


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIG / HTTP
# ═══════════════════════════════════════════════════════════════════════════════
def load_config() -> Dict[str, str]:
    """config.json (scm/) → azdo.pat / organization_url / project."""
    cfg_file = Path(__file__).parent.parent / "config.json"
    if cfg_file.exists():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            az = cfg.get("azdo", {})
            org = az.get("organization_url", "")
            # URL sin nombre de org ("https://dev.azure.com/") →
            # reconstruir con azdo.organization si está
            if org.rstrip("/").endswith("dev.azure.com") and \
                    az.get("organization"):
                org = f"{org.rstrip('/')}/{az['organization']}"
            return {"pat": az.get("pat", ""),
                    "org": org,
                    "project": az.get("project", "")}
        except Exception:
            pass
    return {}


def make_headers(pat: str) -> Dict[str, str]:
    tok = base64.b64encode(f":{pat}".encode()).decode()
    return {"Authorization": f"Basic {tok}", "Accept": "application/json"}


def api_get(url: str, headers: Dict, params: Dict = None,
            debug: bool = False) -> Optional[Any]:
    try:
        r = requests.get(url, headers=headers, params=params, timeout=30)
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            if debug:
                print(f"[DEBUG] HTTP {r.status_code} → {url}\n[DEBUG] {r.text[:300]}")
            r.raise_for_status()
        return r.json()
    except Exception as exc:
        if debug:
            print(f"[DEBUG] {exc} → {url}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# AzDO GIT API
# ═══════════════════════════════════════════════════════════════════════════════
def get_repositories(org: str, project: str, headers: Dict,
                     debug: bool = False) -> List[Dict]:
    url = f"{org}/{quote(project, safe='')}/_apis/git/repositories"
    data = api_get(url, headers, {"api-version": API_VERSION}, debug)
    return (data or {}).get("value", []) if isinstance(data, dict) else []


def find_repo(repos: List[Dict], query: str) -> Optional[Dict]:
    """Exacto (case-insensitive); si no, substring único."""
    q = query.strip().lower()
    for r in repos:
        if (r.get("name") or "").lower() == q:
            return r
    hits = [r for r in repos if q in (r.get("name") or "").lower()]
    return hits[0] if len(hits) == 1 else None


def get_branch_refs(org: str, project: str, repo_id: str, headers: Dict,
                    debug: bool = False) -> Dict[str, Dict[str, str]]:
    """{lowercase_name: {"name": real_name, "commit_id": objectId}} — 1 llamada."""
    url = (f"{org}/{quote(project, safe='')}"
           f"/_apis/git/repositories/{repo_id}/refs")
    data = api_get(url, headers,
                   {"api-version": API_VERSION, "filter": "heads/", "$top": 1000},
                   debug)
    out = {}
    for ref in (data or {}).get("value", []):
        n = ref.get("name", "")
        if n.startswith("refs/heads/"):
            out[n[11:].lower()] = {"name": n[11:],
                                   "commit_id": ref.get("objectId", "")}
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# SPEC / BUILD
# ═══════════════════════════════════════════════════════════════════════════════
def _branch_list(raw: Any) -> List[str]:
    """branches puede venir como list o string csv → lista normalizada."""
    if isinstance(raw, str):
        raw = [b.strip() for b in raw.split(",")]
    return [b.strip() for b in (raw or []) if str(b).strip()]


def normalize_spec(data: Any) -> List[Dict[str, Any]]:
    """Entrada json → [{name, branches:[...]}].

    Formas aceptadas:
      [{"name"|"repo": "x", "branches": [...] }, ...]
      {"repositories": [...]}
      [{"name"|"repo": "x", "branches_to_delete": [...]}]  — reusa el formato de salida
    """
    if isinstance(data, dict):
        data = data.get("repositories", [data])
    if not isinstance(data, list):
        return []
    spec = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("repo") or ""
        branches = item.get("branches")
        if branches is None:
            # tolera re-input: toma solo los nombres de branches_to_delete
            branches = [b.get("name") for b in item.get("branches_to_delete", [])
                        if isinstance(b, dict)]
        name = str(name).strip()
        branches = _branch_list(branches)
        if name and branches:
            spec.append({"name": name, "branches": branches})
    return spec


def build_repo_entry(refs: Dict[str, Dict[str, str]], real_name: str,
                     wanted: List[str]) -> Tuple[Dict, List[str]]:
    """Arma {name, branches_to_delete} y retorna también las ramas no halladas."""
    found, missing = [], []
    for w in wanted:
        hit = refs.get(w.lower())
        if hit:
            found.append({"name": hit["name"], "commit_id": hit["commit_id"]})
        else:
            missing.append(w)
    return {"name": real_name, "branches_to_delete": found}, missing


def org_name_from_url(org_url: str) -> str:
    """https://dev.azure.com/Coppel-Retail → Coppel-Retail"""
    return org_url.rstrip("/").rsplit("/", 1)[-1]


def _ask(prompt: str, default: str = "") -> str:
    val = input(f"{prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    return val or default


# ═══════════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════════
def get_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Genera JSON branches_to_delete (name + commit_id) por repo y ramas",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  python azdo_branches_to_delete.py --repo mi-repo --branches "feature/a,task/b"
  python azdo_branches_to_delete.py --input plan.json
  python azdo_branches_to_delete.py            # interactivo
        """)
    p.add_argument("--pat", default="",
                   help="PAT con permiso Code (Read) (o azdo.pat en config.json)")
    p.add_argument("--org", "-g", default="",
                   help="URL organización (o azdo.organization_url en config.json)")
    p.add_argument("--project", "-p", default="",
                   help="Proyecto (o azdo.project en config.json)")
    p.add_argument("--repo", "-r", default="",
                   help="Nombre del repositorio (exacto o substring único)")
    p.add_argument("--branches", "-b", default="",
                   help="Ramas separadas por coma")
    p.add_argument("--input", "-i", default="",
                   help="JSON con la especificación multi-repo")
    p.add_argument("--out", "-o", default="",
                   help="Ruta del JSON de salida (default: outcome/)")
    p.add_argument("--strict", action="store_true",
                   help="Exit 1 si alguna rama no se encontró")
    p.add_argument("--quiet", action="store_true",
                   help="No imprimir el JSON por stdout")
    p.add_argument("--debug", action="store_true")
    return p.parse_args()


def collect_spec(args) -> List[Dict[str, Any]]:
    """--input / --repo+--branches / prompts interactivos → spec."""
    if args.input:
        data = json.loads(Path(args.input).read_text(encoding="utf-8"))
        return normalize_spec(data)

    repo = args.repo.strip()
    branches = _branch_list(args.branches)
    if not repo:
        repo = _ask("Nombre del repositorio")
    if not branches:
        branches = _branch_list(_ask("Ramas (separadas por coma)"))
    return [{"name": repo, "branches": branches}] if repo and branches else []


def main() -> int:
    if not REQUESTS_AVAILABLE:
        print("ERROR: requests no instalado. pip install requests")
        return 2

    args = get_args()
    cfg = load_config()
    pat = args.pat or cfg.get("pat", "")
    if not pat:
        print("ERROR: falta PAT (--pat o azdo.pat en config.json)")
        return 2
    org = (args.org or cfg.get("org") or DEFAULT_ORG_URL).rstrip("/")
    project = args.project or cfg.get("project") or DEFAULT_PROJECT
    headers = make_headers(pat)

    try:
        spec = collect_spec(args)
    except Exception as exc:
        print(f"ERROR: no se pudo leer la especificación: {exc}")
        return 2
    if not spec:
        print("ERROR: especificación vacía (repo/branches).")
        return 2

    repos = get_repositories(org, project, headers, args.debug)
    if not repos:
        print("ERROR: no se pudieron obtener repositorios (org/project/PAT).")
        return 2

    out_repos: List[Dict] = []
    all_missing: List[Tuple[str, str]] = []

    for entry in spec:
        repo = find_repo(repos, entry["name"])
        if not repo:
            print(f"⚠ Repositorio no encontrado: {entry['name']}")
            all_missing.append((entry["name"], "<repositorio>"))
            continue
        real_name = repo.get("name") or entry["name"]
        refs = get_branch_refs(org, project, repo["id"], headers, args.debug)
        out_repo, missing = build_repo_entry(refs, real_name, entry["branches"])
        out_repos.append(out_repo)
        for m in missing:
            print(f"⚠ [{real_name}] rama no encontrada: {m}")
            all_missing.append((real_name, m))
        print(f"✔ {real_name}: {len(out_repo['branches_to_delete'])}/{len(entry['branches'])} ramas")

    if not any(r["branches_to_delete"] for r in out_repos):
        print("ERROR: ninguna rama encontrada en ningún repositorio.")
        return 1

    result = {
        "organization": org_name_from_url(org),
        "project": project,
        "repositories": out_repos,
    }

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = Path(args.out) if args.out else \
        get_output_dir("outcome") / f"branches_to_delete_{ts}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=4, ensure_ascii=False),
                        encoding="utf-8")
    print(f"\n📄 Guardado: {out_path}")

    if not args.quiet:
        print(json.dumps(result, indent=4, ensure_ascii=False))

    if all_missing and args.strict:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
