#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azdo_pr_abandoner.py

Abandona (cancela) Pull Requests de Azure DevOps por ID, separados por coma.

AzDO no permite eliminar un PR — la acción disponible es "abandon" vía
PATCH status=abandoned (un PR abandonado puede reactivarse después).

Flujo por cada ID:
  1. GET /_apis/git/pullrequests/{id}  → resuelve repo, estado, título
  2. Si ya está 'abandoned' o 'completed' → skipped
  3. PATCH /git/repositories/{repoId}/pullrequests/{id} {status: abandoned}
  4. Reporte por PR + resumen + export JSON/HTML a outcome/

Flags:
  --pr-ids "543879,529371,..."   IDs separados por coma (obligatorio)
  --dry-run                     Muestra qué se abandonaría sin ejecutar
  --yes                         Omite la confirmación interactiva

Autor: Harold Adrian
"""

import argparse
import base64
import json
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    try:
        from backports.zoneinfo import ZoneInfo  # type: ignore[no-redef]
    except ImportError:
        ZoneInfo = None  # type: ignore[assignment,misc]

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
            p.mkdir(parents=True, exist_ok=True)
            return p
        p = _Path(default)
        p.mkdir(parents=True, exist_ok=True)
        return p
# -------------------------------------------------------------------

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich import box
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

__version__ = "1.0.0"
__author__ = "Harold Adrian"

# ═══════════════════════════════════════════════════════════════════════════════
# DEFAULTS
# ═══════════════════════════════════════════════════════════════════════════════
DEFAULT_ORG_URL = "https://dev.azure.com/Coppel-Retail"
DEFAULT_PROJECT = "Compras.RMI"
API_VERSION = "7.1"


# ═══════════════════════════════════════════════════════════════════════════════
# ARGS
# ═══════════════════════════════════════════════════════════════════════════════
def get_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Abandona Pull Requests de AzDO por ID (separados por coma)"
    )
    parser.add_argument(
        "--org", "-g",
        default=DEFAULT_ORG_URL,
        help=f"URL de la organización AzDO (default: {DEFAULT_ORG_URL})"
    )
    parser.add_argument(
        "--project", "-p",
        default=DEFAULT_PROJECT,
        help=f"Nombre del proyecto (default: {DEFAULT_PROJECT})"
    )
    parser.add_argument(
        "--pat",
        required=True,
        help="Personal Access Token con permisos: Code (Read & Write)"
    )
    parser.add_argument(
        "--pr-ids",
        required=True,
        help='IDs de Pull Requests separados por coma (ej: "543879,529371")'
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo muestra qué se abandonaría, sin ejecutar cambios"
    )
    parser.add_argument(
        "--yes", "-y",
        action="store_true",
        help="Omite la confirmación interactiva"
    )
    return parser.parse_args()


def parse_pr_ids(raw: str) -> List[int]:
    """Parsea '543879, 529371 ,abc' → [543879, 529371] deduplicado."""
    ids: List[int] = []
    for token in raw.split(","):
        token = token.strip()
        if token.isdigit():
            pr_id = int(token)
            if pr_id not in ids:
                ids.append(pr_id)
    return ids


# ═══════════════════════════════════════════════════════════════════════════════
# HTTP
# ═══════════════════════════════════════════════════════════════════════════════
def make_headers(pat: str) -> Dict:
    token = base64.b64encode(f":{pat}".encode()).decode()
    return {
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


_SESSION: Optional["requests.Session"] = None


def _session() -> "requests.Session":
    """Session compartida — keep-alive evita el handshake TCP+TLS por llamada."""
    global _SESSION
    if _SESSION is None:
        _SESSION = requests.Session()
    return _SESSION


def api_get(url: str, headers: Dict, params: Dict = None) -> Optional[Any]:
    try:
        resp = _session().get(url, headers=headers, params=params, timeout=30)
        if resp.status_code >= 400:
            return None
        return resp.json()
    except Exception:
        return None


def api_patch(url: str, headers: Dict, body: Dict) -> Dict:
    """PATCH request. Retorna {'ok': bool, 'status': int, 'data': dict|None, 'error': str|None}."""
    try:
        resp = _session().patch(
            url,
            headers=headers,
            data=json.dumps(body),
            params={"api-version": API_VERSION},
            timeout=30,
        )
        result: Dict[str, Any] = {"status": resp.status_code}
        try:
            result["data"] = resp.json()
        except Exception:
            result["data"] = None
        result["ok"] = resp.status_code < 400
        if not result["ok"]:
            result["error"] = resp.text[:200]
        return result
    except Exception as e:
        return {"ok": False, "status": 0, "data": None, "error": str(e)}


# ═══════════════════════════════════════════════════════════════════════════════
# API CALLS
# ═══════════════════════════════════════════════════════════════════════════════
def get_pull_request(org: str, project: str, pr_id: int, headers: Dict) -> Optional[Dict]:
    """PR por ID (cross-repo project endpoint) — incluye repository.id."""
    url = f"{org}/{quote(project, safe='')}/_apis/git/pullrequests/{pr_id}"
    return api_get(url, headers, {"api-version": API_VERSION})


def abandon_pull_request(
    org: str, project: str, repo_id: str, pr_id: int, headers: Dict
) -> Dict:
    """PATCH status=abandoned sobre el PR dentro de su repositorio."""
    url = (
        f"{org}/{quote(project, safe='')}/_apis/git/repositories/"
        f"{repo_id}/pullrequests/{pr_id}"
    )
    return api_patch(url, headers, {"status": "abandoned"})


def build_pr_url(org: str, project: str, repo_name: str, pr_id: int) -> str:
    base = org.rstrip("/")
    return f"{base}/{project}/_git/{repo_name}/pullrequest/{pr_id}"


# ═══════════════════════════════════════════════════════════════════════════════
# OUTPUT
# ═══════════════════════════════════════════════════════════════════════════════
def print_results_table(console: "Console", rows: List[Dict], dry_run: bool):
    title = "🗑️  PRs a abandonar (DRY-RUN)" if dry_run else "🗑️  Resultado de abandono de PRs"
    table = Table(
        title=title,
        title_style="bold cyan",
        header_style="bold white",
        border_style="dim",
        box=box.ROUNDED,
        show_lines=False,
    )
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column("PR", justify="right", width=8)
    table.add_column("Repositorio", style="bold white", min_width=22)
    table.add_column("Rama Destino", width=14)
    table.add_column("Estado Previo", justify="center", width=12)
    table.add_column("Resultado", justify="center", width=16)
    table.add_column("Título", min_width=25)

    result_style = {
        "abandoned": "bold red",
        "dry-run": "yellow",
        "skipped": "dim",
        "error": "bold red",
        "not-found": "dim",
    }
    result_label = {
        "abandoned": "❌ abandonado",
        "dry-run": "🔍 dry-run",
        "skipped": "⏭️  skipped",
        "error": "⚠️  error",
        "not-found": "❔ no existe",
    }

    for idx, row in enumerate(rows, 1):
        res = row["result"]
        table.add_row(
            str(idx),
            str(row["pr_id"]),
            row["repository"],
            row["target_branch"],
            row["prev_status"],
            f"[{result_style.get(res, 'white')}]{result_label.get(res, res)}[/]",
            row["title"],
        )
    console.print(table)
    console.print()


def print_summary(console: "Console", rows: List[Dict], dry_run: bool, elapsed: float):
    abandoned = sum(1 for r in rows if r["result"] == "abandoned")
    dry = sum(1 for r in rows if r["result"] == "dry-run")
    skipped = sum(1 for r in rows if r["result"] == "skipped")
    errors = sum(1 for r in rows if r["result"] == "error")
    not_found = sum(1 for r in rows if r["result"] == "not-found")

    console.print(Panel(
        f"[bold white]📋 Total IDs:[/]      [cyan]{len(rows)}[/]\n"
        f"[bold white]❌ Abandonados:[/]   [red]{abandoned}[/]\n"
        f"[bold white]🔍 Dry-run:[/]        [yellow]{dry}[/]\n"
        f"[bold white]⏭️  Skipped:[/]        [dim]{skipped}[/]  ([dim]ya abandoned/completed[/])\n"
        f"[bold white]⚠️  Errores:[/]        [red]{errors}[/]\n"
        f"[bold white]❔ No existen:[/]     [dim]{not_found}[/]\n"
        f"[dim]⏱️  Tiempo: {elapsed:.2f}s[/]",
        title="📊 Resumen",
        border_style="blue",
        expand=False,
    ))
    console.print()


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════
def main():
    import time
    start_time = time.time()

    if not REQUESTS_AVAILABLE:
        print("ERROR: Instala 'requests': pip install requests rich")
        sys.exit(1)

    args = get_args()
    console = Console() if RICH_AVAILABLE else None

    pr_ids = parse_pr_ids(args.pr_ids)
    if not pr_ids:
        msg = f"❌ No se encontraron IDs válidos en '{args.pr_ids}'. Use números separados por coma."
        if console:
            console.print(f"[red]{msg}[/]")
        else:
            print(msg)
        sys.exit(1)

    revision_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    headers = make_headers(args.pat)

    if RICH_AVAILABLE and console:
        console.print()
        console.print(Panel(
            f"[bold cyan]🗑️  PR Abandoner[/]\n"
            f"[dim]🕐 {revision_time}[/]\n"
            f"[dim]🏢 Organización:  {args.org}[/]\n"
            f"[dim]📁 Proyecto:      {args.project}[/]\n"
            f"[dim]🎯 PRs:           {len(pr_ids)} ({', '.join(str(i) for i in pr_ids[:10])}"
            f"{'…' if len(pr_ids) > 10 else ''})[/]\n"
            f"[dim]📊 Modo:          [bold yellow]{'DRY-RUN' if args.dry_run else 'ABANDON'}[/][/]",
            border_style="cyan" if not args.dry_run else "yellow",
            expand=False,
        ))
        console.print()
    else:
        print(f"PR Abandoner — {len(pr_ids)} PRs — modo {'DRY-RUN' if args.dry_run else 'ABANDON'}")

    # ── 1. Resolver cada PR (repo + estado actual) ────────────────────────────
    rows: List[Dict] = []
    to_abandon: List[Dict] = []

    for pr_id in pr_ids:
        pr = get_pull_request(args.org, args.project, pr_id, headers)
        if not pr:
            rows.append({
                "pr_id": pr_id,
                "repository": "—",
                "target_branch": "—",
                "prev_status": "—",
                "result": "not-found",
                "title": "—",
                "url": "",
                "error": "",
            })
            continue

        repo = pr.get("repository", {})
        prev_status = pr.get("status", "unknown")
        row = {
            "pr_id": pr_id,
            "repository": repo.get("name", "—"),
            "repo_id": repo.get("id", ""),
            "target_branch": pr.get("targetRefName", "").replace("refs/heads/", ""),
            "source_branch": pr.get("sourceRefName", "").replace("refs/heads/", ""),
            "prev_status": prev_status,
            "title": (pr.get("title") or "—")[:40],
            "url": build_pr_url(args.org, args.project, repo.get("name", ""), pr_id),
            "error": "",
        }

        if prev_status == "abandoned":
            row["result"] = "skipped"
            row["error"] = "ya está abandoned"
        elif prev_status == "completed":
            row["result"] = "skipped"
            row["error"] = "ya está completed"
        else:
            row["result"] = "dry-run" if args.dry_run else "pending"
            if not args.dry_run:
                to_abandon.append(row)
        rows.append(row)

    # ── 2. Confirmación ───────────────────────────────────────────────────────
    if to_abandon and not args.yes:
        if console:
            console.print(
                f"[bold yellow]⚠️  Se abandonarán {len(to_abandon)} PR(s). "
                f"(un PR abandonado puede reactivarse; no se puede eliminar)[/]"
            )
        else:
            print(f"⚠️  Se abandonarán {len(to_abandon)} PR(s).")
        try:
            confirm = input(f"¿Confirmar? (s/n) [n]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            confirm = "n"
        if confirm not in ("s", "y", "si", "sí", "yes"):
            print("Operación cancelada por el usuario.")
            return

    # ── 3. Abandonar ──────────────────────────────────────────────────────────
    for row in to_abandon:
        resp = abandon_pull_request(
            args.org, args.project, row["repo_id"], row["pr_id"], headers
        )
        if resp["ok"] and (resp.get("data") or {}).get("status") == "abandoned":
            row["result"] = "abandoned"
        elif resp["ok"]:
            # 200 pero status distinto — reportar lo devuelto
            row["result"] = "error"
            row["error"] = f"status devuelto: {(resp.get('data') or {}).get('status', '?')}"
        else:
            row["result"] = "error"
            row["error"] = f"HTTP {resp['status']}: {resp.get('error', '')[:80]}"

    # ── 4. Reporte ────────────────────────────────────────────────────────────
    elapsed = time.time() - start_time
    if RICH_AVAILABLE and console:
        print_results_table(console, rows, args.dry_run)
        print_summary(console, rows, args.dry_run, elapsed)
    else:
        print(f"\n{'PR':>8} {'Repo':<28} {'Destino':<14} {'Prev':<11} {'Resultado':<12}")
        for r in rows:
            print(f"{r['pr_id']:>8} {r['repository']:<28} {r['target_branch']:<14} "
                  f"{r['prev_status']:<11} {r['result']:<12} {r['error']}")
        print(f"\nTiempo: {elapsed:.2f}s")

    # Errores a stderr para diagnóstico
    for r in rows:
        if r["result"] in ("error", "skipped") and r.get("error"):
            print(f"  PR {r['pr_id']}: {r['error']}", file=sys.stderr)

    # ── Salida por defecto: JSON + HTML en outcome/ ──
    try:
        from azdo_default_export import write_default_reports
        export_rows = [{k: v for k, v in r.items() if k != "repo_id"} for r in rows]
        write_default_reports(
            "pr_abandoner", __version__, export_rows,
            organization=args.org, project=args.project,
            title="PR Abandoner")
    except Exception:
        pass

    # Exit code: 0 si no hubo errores, 2 si al menos un PATCH falló
    if any(r["result"] == "error" for r in rows):
        sys.exit(2)


if __name__ == "__main__":
    main()
