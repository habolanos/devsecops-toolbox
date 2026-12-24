#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azdo_release_branch_cleanup.py

Limpieza de ramas `release/release-*` por repositorio: recorre todos los
repositorios de un proyecto AzDO (o una lista separada por coma), lista las
ramas que matchean el patrón de MAYOR a MENOR (orden natural/semver), conserva
las N más nuevas (`--keep`, default 2) y elimina el resto vía Update Refs API
(POST …/refs con newObjectId = 0000…).

    release/release-1.0.7  ┐
    release/release-1.0.6  ┘ ← se conservan (--keep 2)
    release/release-1.0.5  ┐
    release/release-1.0.0  ┘ ← se eliminan

Protecciones:
  - DRY-RUN por defecto — el borrado real requiere --apply.
  - Confirmación interactiva antes de borrar (omitible con --yes).
  - Ramas con isLocked y el defaultBranch del repo nunca se eliminan.

Uso:
    python azdo_release_branch_cleanup.py                          # dry-run, todos los repos
    python azdo_release_branch_cleanup.py --repos "repo-a,repo-b"  # dry-run selectivo
    python azdo_release_branch_cleanup.py --apply                  # borrado real (pide confirmación)
    python azdo_release_branch_cleanup.py --apply --yes --keep 3

Exit code: 0 — ok (dry-run o borrado sin errores);
           1 — errores al borrar; 2 — error de config/args.

Autor: Harold Adrian
"""

import argparse
import base64
import json
import re
import sys
import time

# stdout/stderr en UTF-8: sin esto, pipear la salida en Windows (cp1252)
# lanza UnicodeEncodeError al imprimir emojis (mismo bootstrap de tools.py).
def _force_utf8_stdio():
    for _stream in (sys.stdout, sys.stderr):
        _reconf = getattr(_stream, "reconfigure", None)
        if _reconf is None:
            continue
        try:
            _reconf(encoding="utf-8", errors="replace")
        except Exception:
            pass


_force_utf8_stdio()
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich import box
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

# --- Directorio de salida centralizado (DEVSECOPS_OUTPUT_DIR) ---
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
# -------------------------------------------------------------------

__version__ = "1.0.4"
__author__  = "Harold Adrian"

API_VERSION     = "7.1"
DEFAULT_ORG_URL = "https://dev.azure.com/Coppel-Retail"
DEFAULT_PROJECT = "Cadena_de_Suministros"
DEFAULT_PATTERN = "release/release-"
DEFAULT_KEEP    = 2
DEFAULT_WORKERS = 16
DELETE_OBJECT_ID = "0" * 40  # newObjectId nulo = borrar el ref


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
    return {"Authorization": f"Basic {tok}",
            "Accept": "application/json",
            "Content-Type": "application/json"}


_SESSION: Optional["requests.Session"] = None


def _session() -> "requests.Session":
    """Session compartida — keep-alive evita el handshake TCP+TLS por llamada."""
    global _SESSION
    if _SESSION is None:
        _SESSION = requests.Session()
    return _SESSION


def api_get(url: str, headers: Dict, params: Dict = None,
            debug: bool = False) -> Optional[Any]:
    try:
        r = _session().get(url, headers=headers, params=params, timeout=30)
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


def api_post(url: str, headers: Dict, body: Any,
             debug: bool = False) -> Dict[str, Any]:
    """POST request → {'ok', 'status', 'data', 'error'}."""
    try:
        r = _session().post(url, headers=headers, data=json.dumps(body),
                            params={"api-version": API_VERSION}, timeout=30)
        result: Dict[str, Any] = {"status": r.status_code}
        try:
            result["data"] = r.json()
        except Exception:
            result["data"] = None
        result["ok"] = r.status_code < 400
        if not result["ok"]:
            result["error"] = r.text[:200]
            if debug:
                print(f"[DEBUG] HTTP {r.status_code} → {url}\n[DEBUG] {r.text[:300]}")
        return result
    except Exception as exc:
        if debug:
            print(f"[DEBUG] {exc} → {url}")
        return {"ok": False, "status": 0, "data": None, "error": str(exc)}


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


def get_pattern_refs(org: str, project: str, repo_id: str, pattern: str,
                     headers: Dict, debug: bool = False) -> List[Dict]:
    """Ramas que matchean `heads/<pattern>` → [{name, commit_id, locked}]."""
    url = (f"{org}/{quote(project, safe='')}"
           f"/_apis/git/repositories/{repo_id}/refs")
    data = api_get(url, headers,
                   {"api-version": API_VERSION,
                    "filter": f"heads/{pattern}", "$top": 1000},
                   debug)
    out = []
    for ref in (data or {}).get("value", []):
        n = ref.get("name", "")
        if n.startswith("refs/heads/"):
            out.append({"name": n[11:],
                        "commit_id": ref.get("objectId", ""),
                        "locked": bool(ref.get("isLocked", False))})
    return out


def delete_branches(org: str, project: str, repo_id: str,
                    branches: List[Dict], headers: Dict,
                    debug: bool = False) -> Dict[str, Any]:
    """Borra ramas en UNA llamada Update Refs (newObjectId=0000…).

    `branches`: [{name, commit_id}] — oldObjectId = commit actual.
    Retorna {'ok', 'status', 'results': {name: (success, message)}, 'error'}.
    """
    url = (f"{org}/{quote(project, safe='')}"
           f"/_apis/git/repositories/{repo_id}/refs")
    body = [{"name": f"refs/heads/{b['name']}",
             "oldObjectId": b["commit_id"],
             "newObjectId": DELETE_OBJECT_ID} for b in branches]
    resp = api_post(url, headers, body, debug)
    results: Dict[str, Tuple[bool, str]] = {}
    data = resp.get("data") or {}
    for item in data.get("value", []):
        name = str(item.get("name", "")).replace("refs/heads/", "")
        ok = bool(item.get("success", False)) or \
            str(item.get("updateStatus", "")).lower() == "succeeded"
        results[name] = (ok, item.get("customMessage") or "")
    return {"ok": resp["ok"], "status": resp["status"],
            "results": results, "error": resp.get("error")}


# ═══════════════════════════════════════════════════════════════════════════════
# PLAN DE LIMPIEZA
# ═══════════════════════════════════════════════════════════════════════════════
def version_key(name: str) -> Tuple:
    """Clave de orden natural/semver: dígitos como int, texto como str.

    release/release-1.0.10 > release/release-1.0.7 — el chunk numérico
    (0, int) ordena antes que el de texto (1, str) en la misma posición.
    """
    parts = re.split(r"(\d+)", name)
    return tuple((0, int(p)) if p.isdigit() else (1, p.lower())
                 for p in parts)


def sort_branches_desc(branches: List[Dict]) -> List[Dict]:
    """Mayor a menor por nombre (orden natural/semver)."""
    return sorted(branches, key=lambda b: version_key(b["name"]), reverse=True)


def plan_cleanup(branches: List[Dict], keep: int,
                 default_branch: str = "") -> Dict[str, List[Dict]]:
    """Ordena de mayor a menor y clasifica: kept / to_delete / skipped.

    - `kept`: las `keep` primeras del ranking (incluye locked/default).
    - `skipped`: fuera del keep pero protegidas (isLocked o defaultBranch).
    - `to_delete`: el resto — las más antiguas.
    """
    ordered = sort_branches_desc(branches)
    kept, to_delete, skipped, ranked = [], [], [], []
    default = (default_branch or "").replace("refs/heads/", "").lower()
    for rank, b in enumerate(ordered, 1):
        b = dict(b, rank=rank)
        ranked.append(b)
        if rank <= keep:
            b["action"] = "locked" if b.get("locked") else "keep"
            kept.append(b)
        elif b.get("locked"):
            b["action"] = "locked"
            skipped.append(b)
        elif b["name"].lower() == default:
            b["action"] = "default"
            skipped.append(b)
        else:
            b["action"] = "delete"
            to_delete.append(b)
    return {"ordered": ranked, "kept": kept,
            "to_delete": to_delete, "skipped": skipped}


def org_name_from_url(org_url: str) -> str:
    """https://dev.azure.com/Coppel-Retail → Coppel-Retail"""
    return org_url.rstrip("/").rsplit("/", 1)[-1]


def build_delete_payload(to_delete: List[Dict], org: str,
                         project: str) -> Dict[str, Any]:
    """Ramas 'delete' → JSON puro formato opción 55 (input del procesador).

    {organization, project, repositories:[{name, branches_to_delete:
    [{name, commit_id}]}]} — entrada directa de la opción 55 / Update Refs API.
    """
    by_repo: Dict[str, List[Dict]] = {}
    for r in to_delete:
        by_repo.setdefault(r["repo"], []).append(
            {"name": r["name"], "commit_id": r["commit_id"]})
    return {"organization": org_name_from_url(org),
            "project": project,
            "repositories": [{"name": repo, "branches_to_delete": branches}
                             for repo, branches in
                             sorted(by_repo.items(),
                                    key=lambda kv: kv[0].lower())]}


def build_cleanup_payload(rows: List[Dict], repos_scanned: int,
                          repos_with_pattern: int, org: str, project: str,
                          pattern: str, keep: int) -> Dict[str, Any]:
    """Reporte completo del escaneo → JSON de resumen de --emit-json.

    {organization, project, pattern, keep, summary, repositories:[{name,
    branches_found, branches_detail:[{rank,name,action,commit_id}],
    branches_to_delete:[{name, commit_id}]}]}

    El detalle va en `branches_detail` — NO `branches`, porque la opción 55
    interpreta `branches` como lista de strings y fallaría con dicts.
    """
    by_repo: Dict[str, List[Dict]] = {}
    for r in rows:
        by_repo.setdefault(r["repo"], []).append(r)

    repositories = []
    for repo in sorted(by_repo, key=str.lower):
        items = sorted(by_repo[repo], key=lambda r: r["rank"])
        repositories.append({
            "name": repo,
            "branches_found": len(items),
            "branches_detail": [
                {"rank": i["rank"], "name": i["name"],
                 "action": i["action"], "commit_id": i["commit_id"]}
                for i in items],
            "branches_to_delete": [
                {"name": i["name"], "commit_id": i["commit_id"]}
                for i in items if i["action"] == "delete"],
        })

    return {
        "organization": org_name_from_url(org),
        "project": project,
        "pattern": pattern,
        "keep": keep,
        "summary": {
            "repos_scanned": repos_scanned,
            "repos_with_pattern": repos_with_pattern,
            "repos_in_payload": len(repositories),
            "branches_found": len(rows),
            "branches_kept": sum(1 for r in rows if r["action"] == "keep"),
            "branches_skipped": sum(1 for r in rows
                                    if r["action"] in ("locked", "default")),
            "branches_to_delete": sum(1 for r in rows
                                      if r["action"] == "delete"),
        },
        "repositories": repositories,
    }


def _write_json(payload: Dict[str, Any], path: Path, label: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=4, ensure_ascii=False),
                    encoding="utf-8")
    print(f"\n📄 {label}: {path}")


def _chunked(items: List[Any], size: int) -> List[List[Any]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def write_emit_files(rows: List[Dict], to_delete: List[Dict],
                     repos_scanned: int, repos_with_pattern: int,
                     org: str, project: str, pattern: str, keep: int,
                     out_arg: str, quiet: bool,
                     chunk_size: int = 100) -> Tuple[List[Path], Path]:
    """Escribe los JSON de --emit-json. → (branches_to_delete[], summary)

    - branches_to_delete_<ts>.json — formato puro opción 55, input del
      procesador de borrado. Si los repos superan `chunk_size` se divide en
      `<stem>_part<N>.json` (máx. `chunk_size` repos por parte; 0 = un solo
      archivo). `--out` fija el nombre base.
    - release_branch_cleanup_summary_<ts>.json (o `<stem>_summary.json`
      junto a --out): reporte completo del escaneo.
    """
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    if out_arg:
        del_base = Path(out_arg)
        sum_path = del_base.with_name(
            del_base.stem + "_summary" + del_base.suffix)
    else:
        out_dir = get_output_dir("outcome")
        del_base = out_dir / f"branches_to_delete_{ts}.json"
        sum_path = out_dir / f"release_branch_cleanup_summary_{ts}.json"

    payload = build_delete_payload(to_delete, org, project)
    repos = payload["repositories"]
    parts = _chunked(repos, chunk_size) \
        if 0 < chunk_size < len(repos) else [repos]
    del_paths: List[Path] = []
    for n, part in enumerate(parts, 1):
        path = del_base if len(parts) == 1 else \
            del_base.with_name(f"{del_base.stem}_part{n}{del_base.suffix}")
        label = "branches_to_delete (formato opción 55)" if len(parts) == 1 \
            else f"branches_to_delete part {n}/{len(parts)} (formato opción 55)"
        _write_json({**payload, "repositories": part}, path, label)
        del_paths.append(path)

    report = build_cleanup_payload(rows, repos_scanned, repos_with_pattern,
                                   org, project, pattern, keep)
    _write_json(report, sum_path, "reporte completo")
    if not quiet:
        print("\n📊 Summary:")
        print(json.dumps(report["summary"], indent=4, ensure_ascii=False))
    return del_paths, sum_path


def parse_repo_spec(raw: str) -> List[str]:
    """'all'/'*'/'todos' → []; csv → lista de nombres. [] significa todos."""
    raw = (raw or "").strip()
    if raw.lower() in ("", "all", "*", "todos"):
        return []
    return [t.strip() for t in raw.split(",") if t.strip()]


def resolve_target_repos(repos: List[Dict],
                         spec: List[str]) -> Tuple[List[Dict], List[str]]:
    """spec vacío → todos; si no, resuelve cada nombre. → (repos, no_hallados)"""
    if not spec:
        return list(repos), []
    selected, missing, seen = [], [], set()
    for q in spec:
        hit = find_repo(repos, q)
        if hit is None:
            missing.append(q)
        elif hit["id"] not in seen:
            seen.add(hit["id"])
            selected.append(hit)
    return selected, missing


def _repo_default_branch(repo: Dict) -> str:
    return (repo.get("defaultBranch") or "").replace("refs/heads/", "")


def _scan_repo(org: str, project: str, repo: Dict, pattern: str, keep: int,
               headers: Dict, debug: bool) -> Dict:
    """Worker: obtiene refs del patrón y arma el plan de limpieza del repo."""
    name = repo.get("name", "?")
    try:
        branches = get_pattern_refs(org, project, repo["id"], pattern,
                                    headers, debug)
        plan = plan_cleanup(branches, keep, _repo_default_branch(repo))
        return {"repo": name, "repo_id": repo["id"], "plan": plan,
                "total": len(branches), "error": ""}
    except Exception as exc:
        return {"repo": name, "repo_id": repo.get("id", ""),
                "plan": None, "total": 0, "error": str(exc)}


# ═══════════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════════
def get_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Conserva las N ramas release/release-* más nuevas por repo "
                    "y elimina las antiguas (dry-run por default)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  python azdo_release_branch_cleanup.py
  python azdo_release_branch_cleanup.py --repos "ps-om-com-x,wms-front"
  python azdo_release_branch_cleanup.py --keep 3 --pattern "release/release-"
  python azdo_release_branch_cleanup.py --apply --yes
  python azdo_release_branch_cleanup.py --emit-json   # JSON reporte + formato 55
        """)
    p.add_argument("--pat", default="",
                   help="PAT con permiso Code (Read & Write) (o azdo.pat en config.json)")
    p.add_argument("--org", "-g", default="",
                   help="URL organización (o azdo.organization_url en config.json)")
    p.add_argument("--project", "-p", default="",
                   help="Proyecto (o azdo.project en config.json)")
    p.add_argument("--repos", "-r", default="",
                   help="'all' (default) o nombres de repo separados por coma")
    p.add_argument("--pattern", default=DEFAULT_PATTERN,
                   help=f"Prefijo de ramas a evaluar (default: {DEFAULT_PATTERN})")
    p.add_argument("--keep", "-k", type=int, default=DEFAULT_KEEP,
                   help=f"Ramas más nuevas a conservar por repo (default: {DEFAULT_KEEP})")
    p.add_argument("--workers", "-w", type=int, default=DEFAULT_WORKERS,
                   help=f"Workers concurrentes del escaneo (default: {DEFAULT_WORKERS})")
    p.add_argument("--apply", action="store_true",
                   help="Ejecuta el borrado real (default: solo dry-run)")
    p.add_argument("--yes", "-y", action="store_true",
                   help="Omite la confirmación interactiva del borrado")
    p.add_argument("--emit-json", action="store_true",
                   help="Genera 2 JSON sin borrar: branches_to_delete "
                        "(formato opción 55, input del procesador) y el "
                        "reporte completo del escaneo (summary + detalle)")
    p.add_argument("--out", "-o", default="",
                   help="Ruta base del JSON branches_to_delete de --emit-json "
                        "(default: outcome/)")
    p.add_argument("--chunk-size", type=int, default=100,
                   help="Repos por archivo branches_to_delete; si se supera se "
                        "genera _part1/_part2/... (0 = un solo archivo, "
                        "default: 100)")
    p.add_argument("--quiet", action="store_true",
                   help="No imprimir la tabla detallada ni el JSON")
    p.add_argument("--debug", action="store_true")
    return p.parse_args()


def _ask(prompt: str, default: str = "") -> str:
    val = input(f"{prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    return val or default


def _status_label(action: str, apply: bool) -> Tuple[str, str]:
    """action → (label, estilo rich)."""
    table = {
        "keep":      ("💚 conservada",   "green"),
        "locked":    ("🔒 locked",       "dim"),
        "default":   ("⭐ default",       "dim"),
        "delete":    ("🔍 dry-run",      "yellow") if not apply else
                     ("🗑️  a borrar",    "yellow"),
        "deleted":   ("❌ eliminada",     "bold red"),
        "error":     ("⚠️  error",       "bold red"),
    }
    return table.get(action, (action, "white"))


def print_plan_table(console: "Console", rows: List[Dict], apply: bool):
    title = ("🗑️  Ramas a eliminar (DRY-RUN)" if not apply
             else "🗑️  Resultado de limpieza de ramas")
    table = Table(title=title, title_style="bold cyan",
                  header_style="bold white", border_style="dim",
                  box=box.ROUNDED, show_lines=False)
    table.add_column("Repositorio", style="bold white", min_width=22)
    table.add_column("#", justify="right", width=4)
    table.add_column("Rama", min_width=26)
    table.add_column("Resultado", justify="center", width=14)
    table.add_column("Detalle", min_width=20, style="dim")

    for r in rows:
        label, style = _status_label(r["action"], apply)
        table.add_row(r["repo"], str(r["rank"]), r["name"],
                      f"[{style}]{label}[/]", r.get("detail", ""))
    console.print(table)
    console.print()


def print_summary(console: "Console", rows: List[Dict], repos_scanned: int,
                  repos_with_pattern: int, elapsed: float, apply: bool):
    kept    = sum(1 for r in rows if r["action"] == "keep")
    locked  = sum(1 for r in rows if r["action"] == "locked")
    default = sum(1 for r in rows if r["action"] == "default")
    deleted = sum(1 for r in rows if r["action"] == "deleted")
    pending = sum(1 for r in rows if r["action"] == "delete")
    errors  = sum(1 for r in rows if r["action"] == "error")

    mode = "APPLY" if apply else "DRY-RUN"
    console.print(Panel(
        f"[bold white]📦 Repos escaneados:[/]   [cyan]{repos_scanned}[/]\n"
        f"[bold white]🌿 Con patrón:[/]         [cyan]{repos_with_pattern}[/]\n"
        f"[bold white]💚 Conservadas:[/]        [green]{kept}[/]\n"
        f"[bold white]{'❌ Eliminadas:' if apply else '🔍 A borrar (dry-run):'}"
        f"[/]   [red]{deleted if apply else pending}[/]\n"
        f"[bold white]🔒/⭐ Omitidas:[/]        [dim]{locked + default}[/] "
        f"([dim]{locked} locked, {default} default[/])\n"
        f"[bold white]⚠️  Errores:[/]           [red]{errors}[/]\n"
        f"[dim]⏱️  Tiempo: {elapsed:.2f}s — modo {mode}[/]",
        title="📊 Resumen", border_style="blue", expand=False))
    console.print()


def main() -> int:
    start = time.time()
    if not REQUESTS_AVAILABLE:
        print("ERROR: requests no instalado. pip install requests")
        return 2

    args = get_args()
    if args.keep < 0:
        print("ERROR: --keep debe ser >= 0")
        return 2

    cfg = load_config()
    pat = args.pat or cfg.get("pat", "")
    if not pat:
        print("ERROR: falta PAT (--pat o azdo.pat en config.json) — "
              "permiso Code (Read & Write)")
        return 2
    org = (args.org or cfg.get("org") or DEFAULT_ORG_URL).rstrip("/")
    project = args.project or cfg.get("project") or DEFAULT_PROJECT
    headers = make_headers(pat)
    console = Console() if RICH_AVAILABLE else None

    # ── Repos objetivo ────────────────────────────────────────────────────────
    spec = parse_repo_spec(args.repos)
    if not args.repos and sys.stdin.isatty():
        spec = parse_repo_spec(
            _ask("Repositorios (all | nombre1,nombre2)", "all"))

    repos = get_repositories(org, project, headers, args.debug)
    if not repos:
        print("ERROR: no se pudieron obtener repositorios (org/project/PAT).")
        return 2

    targets, missing = resolve_target_repos(repos, spec)
    for m in missing:
        print(f"⚠ Repositorio no encontrado: {m}")
    if not targets:
        print("ERROR: ningún repositorio objetivo.")
        return 2

    run_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    if console:
        console.print()
        console.print(Panel(
            f"[bold cyan]🧹 Release Branch Cleanup[/]\n"
            f"[dim]🕐 {run_time}[/]\n"
            f"[dim]🏢 {org}  ·  📁 {project}[/]\n"
            f"[dim]🌿 Patrón: {args.pattern}*  ·  keep: {args.keep}  ·  "
            f"repos: {len(targets)}[/]\n"
            f"[dim]📊 Modo: [bold yellow]"
            f"{'APPLY' if args.apply else 'DRY-RUN'}[/][/]",
            border_style="cyan" if not args.apply else "yellow",
            expand=False))
        console.print()

    # ── Escaneo paralelo ──────────────────────────────────────────────────────
    scanned: List[Dict] = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futures = {ex.submit(_scan_repo, org, project, r, args.pattern,
                             args.keep, headers, args.debug): r
                   for r in targets}
        for f in as_completed(futures):
            scanned.append(f.result())
    scanned.sort(key=lambda s: s["repo"].lower())

    for s in scanned:
        if s["error"]:
            print(f"   ❌ {s['repo']}: {s['error']}")

    # ── Tabla plana: una fila por rama evaluada ───────────────────────────────
    rows: List[Dict] = []
    for s in scanned:
        if not s["plan"]:
            continue
        for b in (s["plan"]["kept"] + s["plan"]["to_delete"]
                  + s["plan"]["skipped"]):
            rows.append({"repo": s["repo"], "repo_id": s["repo_id"],
                         "name": b["name"], "rank": b["rank"],
                         "commit_id": b["commit_id"],
                         "action": b["action"], "detail": ""})
    rows.sort(key=lambda r: (r["repo"].lower(), r["rank"]))

    repos_with_pattern = sum(1 for s in scanned if s["total"] > 0)
    to_delete = [r for r in rows if r["action"] == "delete"]

    # ── Emitir 2 JSON: branches_to_delete (opción 55) + reporte completo ──────
    if args.emit_json:
        write_emit_files(
            rows, to_delete, len(targets), repos_with_pattern,
            org, project, args.pattern, args.keep, args.out, args.quiet,
            args.chunk_size)
        if console:
            print_summary(console, rows, len(targets), repos_with_pattern,
                          time.time() - start, False)
        else:
            print(f"\n📦 Repos escaneados: {len(targets)} | "
                  f"con patrón: {repos_with_pattern} | "
                  f"ramas encontradas: {len(rows)} | "
                  f"a borrar: {len(to_delete)}")
        _export(rows, org, project, args)
        return 0

    if not rows:
        print(f"ℹ️  Ningún repo tiene ramas con patrón '{args.pattern}*'.")
        return 0

    if not args.quiet:
        if console:
            print_plan_table(console, rows, args.apply)
        else:
            print(f"\n{'Repo':<30} {'#':>3} {'Rama':<36} {'Acción':<10}")
            for r in rows:
                print(f"{r['repo']:<30} {r['rank']:>3} {r['name']:<36} "
                      f"{r['action']:<10} {r.get('detail', '')}")

    if not to_delete:
        print(f"\nℹ️  Nada que borrar: todos los repos tienen ≤ {args.keep} "
              f"ramas '{args.pattern}*' (o protegidas).")
        _export(rows, org, project, args)
        return 0

    if not args.apply:
        if console:
            print_summary(console, rows, len(targets), repos_with_pattern,
                          time.time() - start, False)
        print(f"\n🔍 DRY-RUN: {len(to_delete)} rama(s) se eliminarían con "
              f"--apply en {sum(1 for s in scanned if s['plan'] and s['plan']['to_delete'])} repo(s).")
        _export(rows, org, project, args)
        return 0

    # ── Confirmación ──────────────────────────────────────────────────────────
    if not args.yes:
        msg = (f"⚠️  Se ELIMINARÁN {len(to_delete)} rama(s) en "
               f"{len({r['repo'] for r in to_delete})} repo(s). "
               f"Esta acción no se puede deshacer.")
        (console.print(f"[bold yellow]{msg}[/]") if console else print(msg))
        try:
            confirm = input("¿Confirmar borrado? (s/n) [n]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            confirm = "n"
        if confirm not in ("s", "y", "si", "sí", "yes"):
            print("Operación cancelada por el usuario.")
            _export(rows, org, project, args)
            return 0

    # ── Borrado (un POST por repo) ────────────────────────────────────────────
    by_repo: Dict[str, List[Dict]] = {}
    for r in to_delete:
        by_repo.setdefault(r["repo"], []).append(r)

    for repo_name, del_rows in by_repo.items():
        repo_id = del_rows[0]["repo_id"]
        resp = delete_branches(
            org, project, repo_id,
            [{"name": r["name"], "commit_id": r["commit_id"]}
             for r in del_rows],
            headers, args.debug)
        for r in del_rows:
            ok, msg = resp["results"].get(r["name"], (resp["ok"], ""))
            if ok:
                r["action"] = "deleted"
            else:
                r["action"] = "error"
                r["detail"] = (msg or resp.get("error")
                               or f"HTTP {resp['status']}")[:60]
        done = sum(1 for r in del_rows if r["action"] == "deleted")
        print(f"   {'🗑️ ' if done else '⚠️ '}{repo_name}: "
              f"{done}/{len(del_rows)} eliminadas")

    # ── Reporte ───────────────────────────────────────────────────────────────
    elapsed = time.time() - start
    if console:
        print_plan_table(console, rows, True)
        print_summary(console, rows, len(targets), repos_with_pattern,
                      elapsed, True)
    else:
        errors = sum(1 for r in rows if r["action"] == "error")
        deleted = sum(1 for r in rows if r["action"] == "deleted")
        print(f"\nEliminadas: {deleted} | Errores: {errors} | "
              f"Tiempo: {elapsed:.2f}s")

    _export(rows, org, project, args)

    for r in rows:
        if r["action"] == "error":
            print(f"  {r['repo']}/{r['name']}: {r['detail']}", file=sys.stderr)

    return 1 if any(r["action"] == "error" for r in rows) else 0


def _export(rows: List[Dict], org: str, project: str, args) -> None:
    """Salida por defecto: JSON + HTML en outcome/."""
    try:
        from azdo_default_export import write_default_reports
        export_rows = [{k: v for k, v in r.items() if k != "repo_id"}
                       for r in rows]
        write_default_reports(
            "release_branch_cleanup", __version__, export_rows,
            metadata={"pattern": args.pattern, "keep": args.keep,
                      "mode": "apply" if args.apply else "dry-run"},
            organization=org, project=project,
            title="Release Branch Cleanup")
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
