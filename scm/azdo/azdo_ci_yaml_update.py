#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azdo_ci_yaml_update.py — Edición masiva de YAML de pipelines CI (archivos locales).

Aplica transformaciones sobre los `.yml` de pipelines descargados del repo de
definiciones (p.ej. ``cds_pipelines-projects``):

1. Remueve todo lo que está entre ``parameters:`` y su hijo ``component:``
   (bloques condicionales ``${{ if ... }}:`` / ``${{ else }}:`` de
   ``scArtifactRegistry``, comentarios y líneas en blanco — incluidos los
   condicionales anidados). Solo actúa sobre bloques ``parameters:`` que
   contienen un hijo ``component:``.
2. Reasigna ``harborProject`` (default cualquier valor →
   ``'cadena_de_suministros'``) preservando indentación y comentarios al final
   de la línea.

Si no se pasa ``--repo-root`` o ``--files``, el script los solicita
interactivamente.

Uso:
    # interactivo (pide repo y archivos)
    python azdo_ci_yaml_update.py

    # simulación con args (default — muestra diff, no escribe)
    python azdo_ci_yaml_update.py --files "AWS/WMS/a.yml,GCP/x/b.yml" \
        --repo-root ../cds_pipelines-projects

    # aplicar cambios
    python azdo_ci_yaml_update.py --files "AWS/WMS/a.yml" --apply

    # solo una de las transformaciones
    python azdo_ci_yaml_update.py --files "..." --no-params-cleanup
    python azdo_ci_yaml_update.py --files "..." --no-harbor

    # restringir harbor a valores concretos
    python azdo_ci_yaml_update.py --files "..." \
        --harbor-from wms,ims --harbor-to cadena_de_suministros
"""

import argparse
import difflib
import re
import sys
from datetime import datetime
from pathlib import Path

# stdout/stderr en UTF-8 (consolas Windows cp1252).
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# --- Directorio de salida centralizado (convención outcome/) ---
try:
    from utils import get_output_dir
except ImportError:
    import os as _os
    from pathlib import Path as _Path
    def get_output_dir(default="outcome"):
        env = _os.getenv("DEVSECOPS_OUTPUT_DIR")
        p = _Path(env) if env else _Path(default)
        p.mkdir(parents=True, exist_ok=True)
        return p

__version__ = "1.0.2"

PARAM_RX = re.compile(r"^(?P<indent>\s*)parameters\s*:\s*(?:#.*)?$")
HARBOR_RX = re.compile(
    r"^(?P<indent>\s*)harborProject\s*:\s*"
    r"(?P<quote>['\"]?)(?P<value>[^'\"#\s]+)(?P=quote)"
    r"(?P<tail>.*)$")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def remove_params_component_gap(text: str) -> tuple:
    """Elimina todas las líneas entre `parameters:` y su hijo `component:` en
    cada bloque que lo contenga (condicionales de scArtifactRegistry simples y
    anidados, comentarios y blancos). Si un `parameters:` no tiene `component:`
    directo, no toca ese bloque. Retorna (texto, líneas_removidas)."""
    lines = text.splitlines()
    out = []
    removed = 0
    i = 0
    while i < len(lines):
        m = PARAM_RX.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        pind = len(m.group("indent"))

        # Indentación del primer hijo = nivel de los hijos directos
        j = i + 1
        cind = None
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j < len(lines):
            cind = _indent(lines[j])
        if cind is None or cind <= pind:
            out.append(lines[i])          # bloque vacío o sin hijos
            i += 1
            continue

        # Buscar `component:` como hijo directo (indent == cind) antes de que
        # termine el bloque (indent <= pind)
        comp_idx = None
        while j < len(lines):
            l = lines[j]
            if not l.strip():
                j += 1
                continue
            ind = _indent(l)
            if ind <= pind:
                break                     # fin del bloque sin component:
            if ind == cind and re.match(r"\s*component\s*:", l):
                comp_idx = j
                break
            j += 1

        out.append(lines[i])              # conservar `parameters:`
        if comp_idx is None:
            i += 1                        # sin component: → no tocar
            continue
        removed += comp_idx - i - 1
        i = comp_idx                      # continuar desde `component:`

    new_text = "\n".join(out)
    if text.endswith("\n"):
        new_text += "\n"
    return new_text, removed


def set_harbor_project(text: str, frm: list, to: str) -> tuple:
    """`harborProject: '<from>'` → `harborProject: '<to>'` preservando indent y
    comentario. `frm` = lista de valores a reemplazar, o `['*']` para
    reemplazar cualquier valor. Retorna (texto, cambios)."""
    any_val = "*" in frm
    changes = 0
    out_lines = []
    for line in text.splitlines():
        m = HARBOR_RX.match(line)
        if m and (any_val or m.group("value") in frm) \
                and m.group("value") != to:
            quote = m.group("quote") or "'"
            line = (f"{m.group('indent')}harborProject: "
                    f"{quote}{to}{quote}{m.group('tail')}")
            changes += 1
        out_lines.append(line)
    new_text = "\n".join(out_lines)
    if text.endswith("\n"):
        new_text += "\n"
    return new_text, changes


def transform(text: str, do_params: bool, do_harbor: bool,
              harbor_from: list, harbor_to: str) -> tuple:
    """Aplica las transformaciones → (texto, {params_removed, harbor_set})."""
    stats = {"params_removed": 0, "harbor_set": 0}
    if do_params:
        text, stats["params_removed"] = remove_params_component_gap(text)
    if do_harbor:
        text, stats["harbor_set"] = set_harbor_project(
            text, harbor_from, harbor_to)
    return text, stats


# ---------------------------------------------------------------------------
# Archivos: lectura/escritura preservando BOM y fin de línea
# ---------------------------------------------------------------------------

def _read_file(path: Path) -> tuple:
    """→ (texto normalizado a \\n, newline, had_bom)."""
    raw = path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    had_bom = raw.startswith(b"\xef\xbb\xbf")
    return raw.decode("utf-8-sig").replace("\r\n", "\n"), newline, had_bom


def _write_file(path: Path, text: str, newline: str, had_bom: bool):
    enc = "utf-8-sig" if had_bom else "utf-8"
    path.write_bytes(text.replace("\n", newline).encode(enc))


def resolve_repo_root(spec: str) -> Path:
    """Resuelve la raíz del repo de definiciones. Rutas relativas se prueban
    desde el cwd, luego relativas al padre del toolbox (`<repos-publics>/<spec>`
    y `<repos-publics>/<basename>` — cubre `../repo` y `repo` corriendo desde
    cualquier subcarpeta). Retorna Path absoluto o None."""
    p = Path(spec)
    if p.is_absolute():
        cands = [p]
    else:
        base = Path(__file__).resolve().parents[3]   # carpeta de repos
        cands = [Path.cwd() / spec, base / spec, base / p.name]
    for c in cands:
        if c.is_dir():
            return c.resolve()
    return None


def _find_in_repo(repo_root: Path, token: str) -> Path:
    """Busca un archivo por nombre dentro del repo: primero exacto
    (`**/nombre.yml`), luego por token sin sufijo -CI (`**/*token*.yml`).
    Retorna el match único o None."""
    name = Path(token).name
    stems = {name}
    if not name.lower().endswith((".yml", ".yaml")):
        stems.add(name + ".yml")
        stems.add(name + ".yaml")
        core = re.sub(r"(?i)[-_]ci$", "", name)
        if core != name:
            stems.add(core + ".yml")
            stems.add(core + ".yaml")
    for stem in sorted(stems):
        hits = [h for h in repo_root.rglob(stem) if h.is_file()]
        if len(hits) == 1:
            return hits[0]
    # búsqueda difusa por contenido del token
    core = re.sub(r"(?i)[-_]ci$", "", Path(token).stem)
    hits = [h for h in repo_root.rglob(f"*{core}*.yml")
            if h.is_file()] if core else []
    return hits[0] if len(hits) == 1 else None


def resolve_files(spec: str, repo_root: Path) -> list:
    """`--files a,b,c` → [(Path, rel_label)]. Relativo a repo_root o absoluto;
    si no existe, busca por nombre dentro del repo (con/sin .yml y -CI)."""
    files = []
    for part in spec.split(","):
        part = part.strip().strip('"').strip("'")
        if not part:
            continue
        p = Path(part)
        if not p.is_absolute():
            p = repo_root / part
        if not p.is_file():
            found = _find_in_repo(repo_root, part)
            if found:
                p = found
        files.append((p, part))
    return files


def get_args(argv=None):
    p = argparse.ArgumentParser(
        description="Edita YAMLs de pipelines CI en el repo local de "
                    "definiciones: remueve lo que está entre 'parameters:' y "
                    "'component:' y reasigna harborProject.")
    p.add_argument("--files",
                   help="paths separados por coma (relativos a --repo-root "
                        "o absolutos). Si se omite, se solicita")
    p.add_argument("--repo-root",
                   help="raíz del repo de definiciones. Si se omite, "
                        "se solicita (sugerencia: ../cds_pipelines-projects)")
    p.add_argument("--apply", action="store_true",
                   help="escribe los cambios (default: dry-run con diff)")
    p.add_argument("--no-params-cleanup", action="store_true",
                   help="no remover el bloque entre parameters: y component:")
    p.add_argument("--no-harbor", action="store_true",
                   help="no tocar harborProject")
    p.add_argument("--harbor-from", default="*",
                   help="valor(es) actuales a reemplazar, csv, o '*' para "
                        "cualquier valor (default: *)")
    p.add_argument("--harbor-to", default="cadena_de_suministros",
                   help="nuevo valor de harborProject "
                        "(default: cadena_de_suministros)")
    p.add_argument("--full-diff", action="store_true",
                   help="muestra el diff completo (default: solo stats)")
    return p.parse_args(argv)


def build_commit_message(results: list, do_params: bool, do_harbor: bool,
                         harbor_to: str) -> str:
    """Genera el comentario de commit sugerido a partir de los archivos
    modificados. `results` = [{file, params_removed, harbor_set}]."""
    n = len(results)
    parts = []
    if do_params:
        parts.append("remover bloque scArtifactRegistry (parameters→component)")
    if do_harbor:
        parts.append(f"harborProject='{harbor_to}'")
    subject = (f"chore(ci-yaml): {' y '.join(parts) or 'actualización'} "
               f"en {n} archivo(s)")
    body = "\n".join(
        f"- {r['file']} "
        f"(params -{r['params_removed']}, harbor {r['harbor_set']})"
        for r in results)
    return f"{subject}\n\n{body}"


def write_summary(path_out: Path, repo_root: Path, apply: bool,
                  results: list, missing: list, errors: list,
                  commit_msg: str) -> None:
    """Escribe el summary markdown con stats y el comentario de commit."""
    mode = "APLICADO" if apply else "DRY-RUN"
    lines = [
        "# CI YAML Update — Summary",
        "",
        f"- Fecha: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- Modo: {mode}",
        f"- Repo: {repo_root}",
        f"- Modificados: {len(results)} | No encontrados: {len(missing)}"
        f" | Errores: {len(errors)}",
        "",
        "## Archivos modificados",
        "",
        "| Archivo | Líneas removidas (params→component) | harborProject |",
        "|---|---|---|",
    ]
    for r in results:
        lines.append(f"| `{r['file']}` | {r['params_removed']} | "
                     f"{r['harbor_set']} |")
    if missing:
        lines += ["", "## No encontrados", ""]
        lines += [f"- `{m}`" for m in missing]
    lines += [
        "",
        "## Comentario de commit sugerido",
        "",
        "```",
        commit_msg,
        "```",
        "",
    ]
    path_out.write_text("\n".join(lines), encoding="utf-8")


def _ask(prompt_text: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        val = input(f"{prompt_text}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""
    return val or default


def main(argv=None) -> int:
    args = get_args(argv)

    repo = args.repo_root or _ask(
        "Ubicación del repo de definiciones",
        default="../cds_pipelines-projects")
    if not repo:
        print("❌ Se requiere la ubicación del repo")
        return 1
    repo_root = resolve_repo_root(repo)
    if repo_root is None:
        print(f"❌ No existe el directorio: {repo} "
              f"(probado relativo al cwd y como sibling del toolbox)")
        return 1

    files_spec = args.files or _ask(
        "Archivos a modificar (paths separados por coma, "
        "relativos al repo)")
    if not files_spec:
        print("❌ Se requiere al menos un archivo")
        return 1

    harbor_from = [v.strip() for v in args.harbor_from.split(",") if v.strip()]

    print(f"azdo_ci_yaml_update v{__version__} — "
          f"{'APLICANDO' if args.apply else 'DRY-RUN'}")
    print(f"repo-root: {repo_root}")

    targets = resolve_files(files_spec, repo_root)
    if not targets:
        print("❌ --files vacío")
        return 1

    changed_n, errors = 0, 0
    results, missing, err_files = [], [], []
    for path, label in targets:
        if not path.is_file():
            print(f"  ⚠️  no existe: {label}")
            missing.append(label)
            continue
        resolved_label = label
        try:
            rel = path.relative_to(repo_root)
            if str(rel).replace("\\", "/") != label.replace("\\", "/"):
                resolved_label = f"{label} → {rel}"
        except ValueError:
            pass
        try:
            text, newline, had_bom = _read_file(path)
            new_text, stats = transform(
                text, not args.no_params_cleanup, not args.no_harbor,
                harbor_from, args.harbor_to)
        except Exception as e:
            print(f"  ❌ {resolved_label}: {e}")
            errors += 1
            err_files.append(resolved_label)
            continue

        if new_text == text:
            print(f"  · sin cambios: {resolved_label}")
            continue

        changed_n += 1
        tag = "✎" if args.apply else "≠"
        print(f"  {tag} {resolved_label}  "
              f"(params -{stats['params_removed']} líneas, "
              f"harbor {stats['harbor_set']})")
        results.append({"file": resolved_label, **stats})
        if args.full_diff or not args.apply:
            diff = difflib.unified_diff(
                text.splitlines(), new_text.splitlines(),
                fromfile=f"a/{label}", tofile=f"b/{resolved_label}",
                lineterm="")
            for dl in diff:
                print("     " + dl)
        if args.apply:
            _write_file(path, new_text, newline, had_bom)

    print(f"\nResumen: {changed_n} modificados, {len(missing)} no encontrados,"
          f" {errors} errores — {'APLICADO' if args.apply else 'DRY-RUN (agrega --apply)'}")

    # ── Summary + comentario de commit ───────────────────────────────────────
    if results:
        commit_msg = build_commit_message(
            results, not args.no_params_cleanup, not args.no_harbor,
            args.harbor_to)
        out_dir = get_output_dir("outcome")
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        summary_path = out_dir / f"ci_yaml_update_{ts}.md"
        write_summary(summary_path, repo_root, args.apply,
                      results, missing, err_files, commit_msg)
        print(f"📄 Summary: {summary_path}\n")
        banner = "─" * 60
        print(banner)
        print("💬 Comentario de commit sugerido"
              + ("" if args.apply else " (para cuando apliques)") + ":")
        print(banner)
        print(commit_msg)
        print(banner)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
