#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GCP Shift-Left Multi-Env Dashboard

Recolecta información de GKE/Cloud Logging para los ambientes DEV, QA y
STAGING de un sistema (WMS/OMS/CSC/TMS) y genera el dashboard HTML
consolidado de observabilidad Shift-Left.

Port a Python de observability.sh (multi_observability_dashboard_shift_left):
la especificación del reporte se mantiene intacta (dashboard_<sistema>.html,
data/<env>_*.json|txt, projects/<env>_<proyecto>/, resumen.txt, LEEME.txt).

Proyectos (convención del toolbox):
    - --project-dev/--project-qa/--project-stag explícitos, o
    - --projects "id1,id2,id3" (se mapean por token de ambiente o posición), o
    - --system WMS → se resuelven desde scm/config.json
      (gcp.service_accounts_reporter.projects) vía gcp.tools.

Uso:
    python gcp_shift_left_dashboard.py --system WMS
    python gcp_shift_left_dashboard.py --system OMS --projects "p-dev,p-qa,p-stag"
    python gcp_shift_left_dashboard.py --system CSC --namespace csc --hours 12
"""

__version__ = "1.0.2"
__author__ = "Harold Adrian"
__description__ = "Dashboard multi-ambiente Shift-Left (GKE + Cloud Logging)"

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
CATALOG_PATH = SCRIPT_DIR / "observability_catalog.json"

# scm/ en sys.path: helpers compartidos del toolbox (utils + gcp.tools).
_SCM_DIR = SCRIPT_DIR.parents[1]
if str(_SCM_DIR) not in sys.path:
    sys.path.insert(0, str(_SCM_DIR))

try:
    from utils import (
        resolve_outcome_dir, gke_kube_env, gke_context_name,
        ensure_gke_cluster_credentials,
    )
except ImportError:
    def resolve_outcome_dir(default: str = "outcome") -> Path:
        env = os.environ.get("DEVSECOPS_OUTPUT_DIR")
        p = Path(env) if env else (_SCM_DIR / default)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def gke_kube_env(cluster_name: str, project_id: str = "") -> dict:
        env = os.environ.copy()
        key = f"{project_id}-{cluster_name}" if project_id else cluster_name
        env["KUBECONFIG"] = str(Path.home() / ".kube" / f"{key}.yaml")
        return env

    def gke_context_name(project_id: str, location: str, cluster_name: str) -> str:
        return f"gke_{project_id}_{location}_{cluster_name}"

    def ensure_gke_cluster_credentials(project_id, cluster_name, location,
                                       timeout=60, debug=False, logger=None):
        flag = "--zone" if location.count("-") == 2 else "--region"
        try:
            result = subprocess.run(
                ["gcloud", "container", "clusters", "get-credentials",
                 cluster_name, "--project", project_id, flag, location,
                 "--quiet"],
                capture_output=True, text=True, timeout=timeout,
                env=gke_kube_env(cluster_name, project_id))
            return result.returncode == 0
        except Exception:
            return False

try:
    from gcp.tools import (
        load_projects_from_config, group_projects_by_team,
        env_key_of_project, team_key_for_project, _match_team_key,
    )
except Exception:
    def load_projects_from_config(path=None):
        cfg = _SCM_DIR / "config.json"
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            return [p.strip() for p in (data.get("gcp", {})
                                        .get("service_accounts_reporter", {})
                                        .get("projects", [])) if p.strip()]
        except Exception:
            return []

    _ENV_TOKENS = {"dev", "qa", "stg", "stag", "prod", "prd"}
    _ENV_NORM = {"dev": "dev", "qa": "qa", "stg": "stg", "stag": "stg",
                 "prod": "prod", "prd": "prod"}

    def env_key_of_project(project):
        for token in project.split("-"):
            env = _ENV_NORM.get(token.lower())
            if env:
                return env
        return None

    def team_key_for_project(project):
        tokens = project.split("-")
        idx = next((i for i, t in enumerate(tokens)
                    if t.lower() in _ENV_TOKENS), None)
        if idx is None:
            return "otros"
        team = tokens[1:idx] if tokens and tokens[0].lower() == "cpl" else tokens[:idx]
        return "-".join(team).lower() or "otros"

    def group_projects_by_team(projects):
        groups = {}
        for proj in projects:
            groups.setdefault(team_key_for_project(proj), []).append(proj)
        return groups

    def _match_team_key(name, groups):
        norm = name.strip().lower()
        if norm in groups:
            return norm
        for key in groups:
            if key.endswith("-" + norm):
                return key
        return None

# Namespace por defecto por sistema (misma tabla que observability.sh).
SYSTEM_NAMESPACES = {
    "WMS": "wms",
    "OMS": "oms",
    "CSC": "csc",
    "TMS": "tms",
}
ENV_ORDER = ("dev", "qa", "stag")
ENV_LABELS = {"dev": "DEV", "qa": "QA", "stag": "STAGING"}
# Token de ambiente normalizado -> clave de ambiente del reporte.
ENV_KEY_TO_REPORT = {"dev": "dev", "qa": "qa", "stg": "stag", "prod": "prod"}

PROJECT_ID_RE = __import__("re").compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")


def get_args():
    parser = argparse.ArgumentParser(
        description="Dashboard multi-ambiente Shift-Left (GKE + Cloud Logging)")
    parser.add_argument("--system",
                        help="Sistema a revisar: WMS, OMS, CSC, TMS (o alias de equipo)")
    parser.add_argument("--projects",
                        help="IDs de proyectos separados por coma (dev,qa,stag)")
    parser.add_argument("--project",
                        help="Proyecto GCP único (mismo efecto que --projects)")
    parser.add_argument("--multi-project",
                        help="IDs separados por coma (prompt genérico del launcher)")
    parser.add_argument("--project-dev", help="Proyecto GCP de DEV")
    parser.add_argument("--project-qa", help="Proyecto GCP de QA")
    parser.add_argument("--project-stag", help="Proyecto GCP de STAGING")
    parser.add_argument("--namespace", help="Namespace Kubernetes (default según sistema)")
    parser.add_argument("--hours", type=int, default=6,
                        help="Ventana de errores de Cloud Logging en horas (default: 6)")
    parser.add_argument("--log-limit", type=int, default=100,
                        help="Máximo de entradas de error a leer (default: 100)")
    parser.add_argument("--output-dir", default=None,
                        help="Directorio base de salida (default: outcome/)")
    parser.add_argument("--config", default=None,
                        help="Ruta alternativa a scm/config.json")
    parser.add_argument("--cluster-dev", help="Cluster GKE de DEV")
    parser.add_argument("--cluster-qa", help="Cluster GKE de QA")
    parser.add_argument("--cluster-stag", help="Cluster GKE de STAGING")
    parser.add_argument("--location-dev", help="Ubicación del cluster DEV")
    parser.add_argument("--location-qa", help="Ubicación del cluster QA")
    parser.add_argument("--location-stag", help="Ubicación del cluster STAGING")
    parser.add_argument("--debug", action="store_true")
    return parser.parse_args()


def choose_system_interactive():
    print("Seleccione el sistema que desea revisar:")
    options = list(SYSTEM_NAMESPACES.keys())
    for i, name in enumerate(options, 1):
        print(f"  {i}) {name}")
    try:
        option = input(f"Opción [1-{len(options)} o nombre del sistema]: ").strip()
    except EOFError:
        return None
    if option.isdigit() and 1 <= int(option) <= len(options):
        return options[int(option) - 1]
    if option:
        return option.upper()  # nombre o alias de equipo (se valida al resolver proyectos)
    return None


def normalize_system(system_input):
    """Normaliza el sistema a MAYÚSCULAS y valida el namespace por defecto.

    Acepta WMS/OMS/CSC/TMS o un alias de equipo presente en config
    (ej. 'cs-wms'); el namespace se deriva del último token.
    """
    system = (system_input or "").strip().upper()
    if not system:
        return None
    if system in SYSTEM_NAMESPACES:
        return system
    return system  # se valida contra config más adelante


def default_namespace_for(system):
    if system in SYSTEM_NAMESPACES:
        return SYSTEM_NAMESPACES[system]
    # Alias tipo 'cs-wms' → 'wms'
    return system.split("-")[-1].lower()


def valid_project_id(value):
    return bool(PROJECT_ID_RE.match(value or ""))


def map_projects_by_env(project_ids):
    """Mapea una lista de project IDs a {dev, qa, stag}.

    Primero por token de ambiente del ID; los restantes llenan los huecos
    libres en orden posicional.
    """
    mapping = {env: "" for env in ENV_ORDER}
    remaining = []
    for pid in project_ids:
        env = ENV_KEY_TO_REPORT.get(env_key_of_project(pid) or "")
        if env in mapping and not mapping[env]:
            mapping[env] = pid
        else:
            remaining.append(pid)
    free = [env for env in ENV_ORDER if not mapping[env]]
    for env, pid in zip(free, remaining):
        mapping[env] = pid
    return mapping


def _load_team_groups(config_path=None):
    """Grupos equipo→proyectos desde config.json.

    Si la ruta dada no resuelve (es relativa al CWD del launcher), cae al
    default de gcp.tools (scm/config.json).
    """
    projects = load_projects_from_config(config_path) if config_path else []
    if not projects:
        projects = load_projects_from_config(None)
    return group_projects_by_team(projects)


def print_project_matrix(groups, highlight=None):
    """Listado de equipos y proyectos (mismo formato que la opción 1
    del launcher GCP: 'EQUIPO: proj1, proj2, ...')."""
    print("\nEquipos disponibles:")
    for team in sorted(groups):
        marker = " *" if team == highlight else ""
        print(f"  {team.upper()}{marker}: {', '.join(groups[team])}")


def choose_projects_interactive(system, groups, config_path=None):
    """Selección matricial de proyectos al estilo de la opción 1 del launcher.

    Muestra la matriz equipo × ambiente y acepta: un alias de equipo
    (ej. WMS, CSC, cs-wms), 'manual' para capturar IDs por ambiente, o
    IDs separados por coma. Enter usa el equipo del sistema si existe.
    """
    if not groups:
        groups = _load_team_groups(config_path)
    default_key = _match_team_key(system, groups) if groups else None
    if groups:
        print_project_matrix(groups, highlight=default_key)

    print("  También puede ingresar un equipo (ej. CSC, WMS), 'manual' "
          "para capturar IDs por ambiente, o IDs separados por coma.")
    try:
        choice = input(f"→ [{default_key or 'manual'}]: ").strip()
    except EOFError:
        choice = ""
    if not choice:
        choice = default_key or "manual"

    team_key = _match_team_key(choice, groups) if groups else None
    if team_key:
        print(f"✅ Equipo {team_key.upper()} seleccionado")
        return map_projects_by_env(groups[team_key])
    if choice.lower() == "manual":
        return {}
    return map_projects_by_env(
        [t.strip() for t in choice.split(",") if t.strip()])


def resolve_projects(args, system, config_path=None):
    """Resuelve {dev, qa, stag} -> project_id.

    Orden: --project-<env> explícitos > --projects lista > equipo de
    config.json (derivado de --system) > matriz interactiva > prompt
    por ambiente.
    """
    explicit = {
        "dev": args.project_dev or os.environ.get("PROJECT_DEV", ""),
        "qa": args.project_qa or os.environ.get("PROJECT_QA", ""),
        "stag": args.project_stag or os.environ.get("PROJECT_STAG", ""),
    }
    missing = [env for env, pid in explicit.items() if not pid]

    resolved = {}
    list_arg = (args.projects or getattr(args, "multi_project", None)
                or getattr(args, "project", None))
    if list_arg:
        ids = [p.strip() for p in list_arg.split(",") if p.strip()]
        if len(ids) > len(ENV_ORDER):
            print("⚠️  Se recibieron más de 3 proyectos; el dashboard usa "
                  "uno por ambiente (dev/qa/stag), los demás se ignoran.",
                  file=sys.stderr)
        resolved = map_projects_by_env(ids)
    elif missing and sys.stdin.isatty():
        # Interactivo: matriz equipo × ambiente (estilo opción 1), con el
        # equipo del sistema preseleccionado como default.
        resolved = choose_projects_interactive(system, {}, config_path)
    elif missing:
        # No interactivo: resolución silenciosa por equipo del sistema.
        groups = _load_team_groups(config_path)
        team_key = _match_team_key(system, groups)
        if team_key:
            resolved = map_projects_by_env(groups[team_key])

    # Autocompletar ambientes faltantes con el equipo del proyecto ya
    # resuelto (mismo comportamiento que elegir el equipo en la opción 1).
    still = [env for env in missing if not resolved.get(env)]
    if list_arg and still:
        known = next((resolved.get(e) or explicit[e]
                      for e in ENV_ORDER if resolved.get(e) or explicit[e]),
                     None)
        if known:
            groups = _load_team_groups(config_path)
            team_key = team_key_for_project(known)
            if team_key in groups:
                team_map = map_projects_by_env(groups[team_key])
                for env in still:
                    if team_map.get(env):
                        resolved[env] = team_map[env]

    for env in missing:
        if resolved.get(env):
            explicit[env] = resolved[env]

    for env in ENV_ORDER:
        pid = explicit[env]
        if not pid:
            if sys.stdin.isatty():
                try:
                    pid = input(f"Proyecto GCP de {ENV_LABELS[env]}: ").strip()
                except EOFError:
                    pid = ""
            explicit[env] = pid
        if not valid_project_id(explicit[env]):
            print(f"ERROR: falta un ID válido para PROJECT_{env.upper()} "
                  f"({ENV_LABELS[env]}).", file=sys.stderr)
            print("Use --project-<env>, --projects, --system (equipo en "
                  "config.json) o variables de entorno.", file=sys.stderr)
            sys.exit(2)
    teams = {team_key_for_project(explicit[env]) for env in ENV_ORDER}
    if len(teams) > 1:
        print("⚠️  Los proyectos seleccionados pertenecen a equipos "
              f"distintos: {', '.join(sorted(teams))}. El dashboard es "
              "por sistema; verifique la selección.", file=sys.stderr)
    return explicit


def check_dependencies():
    for cmd in ("gcloud", "kubectl"):
        if not shutil.which(cmd):
            print(f"ERROR: falta el comando '{cmd}'.", file=sys.stderr)
            sys.exit(1)
    try:
        result = subprocess.run(
            ["gcloud", "auth", "list", "--filter=status:ACTIVE",
             "--format=value(account)"],
            capture_output=True, text=True, timeout=30)
        if not result.stdout.strip():
            raise RuntimeError
    except Exception:
        print("ERROR: no hay una cuenta activa en gcloud. "
              "Ejecute: gcloud auth login --no-launch-browser", file=sys.stderr)
        sys.exit(1)


def list_clusters(project_id, timeout=60):
    try:
        result = subprocess.run(
            ["gcloud", "container", "clusters", "list",
             "--project", project_id, "--format=value(name,location)"],
            capture_output=True, text=True, timeout=timeout)
        if result.returncode != 0:
            return []
        return [tuple(line.split()[:2]) for line in
                result.stdout.strip().splitlines() if line.strip()]
    except Exception:
        return []


def select_cluster(env_name, project, system, args):
    """Resuelve (cluster, location) para un ambiente.

    Orden: --cluster-<env>/var <SYS>_<ENV>_CLUSTER > auto (1 cluster)
    > prompt > error. Replica la lógica de observability.sh.
    """
    upper = env_name.upper()
    prefix = f"{system}_{upper}"
    cluster = (getattr(args, f"cluster_{env_name}", None)
               or os.environ.get(f"{prefix}_CLUSTER", ""))
    location = (getattr(args, f"location_{env_name}", None)
                or os.environ.get(f"{prefix}_LOCATION", ""))

    if not cluster:
        rows = list_clusters(project)
        if not rows:
            print(f"ERROR: no se encontraron clústeres GKE en {project}.",
                  file=sys.stderr)
            return None
        if len(rows) == 1:
            cluster, location = rows[0]
        elif sys.stdin.isatty():
            print(f"Se encontraron varios clústeres en {project}:", file=sys.stderr)
            for i, row in enumerate(rows, 1):
                print(f"  {i}) {row[0]} ({row[1]})", file=sys.stderr)
            try:
                selection = input(f"Seleccione clúster [1-{len(rows)}]: ").strip()
            except EOFError:
                selection = ""
            if not (selection.isdigit() and 1 <= int(selection) <= len(rows)):
                print("ERROR: selección inválida.", file=sys.stderr)
                return None
            cluster, location = rows[int(selection) - 1]
        else:
            print(f"ERROR: hay varios clústeres en {project}. Defina "
                  f"{prefix}_CLUSTER y {prefix}_LOCATION.", file=sys.stderr)
            return None

    if not location:
        location = next((loc for name, loc in list_clusters(project)
                         if name == cluster), "")
        if not location:
            print(f"ERROR: no se encontró la ubicación de {cluster}.",
                  file=sys.stderr)
            return None

    print(f"Clúster seleccionado: {cluster} ({location})")
    if not ensure_gke_cluster_credentials(project, cluster, location):
        print(f"ERROR: no se pudieron obtener credenciales de {cluster}.",
              file=sys.stderr)
        return None
    return cluster, location


def _run(cmd, env=None, timeout=120):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=timeout, env=env)
        return result.stdout if result.returncode == 0 else None
    except Exception:
        return None


def kubectl_json(context, kube_env, args_list):
    out = _run(["kubectl", f"--context={context}"] + args_list + ["-o", "json"],
               env=kube_env)
    return out


def collect_environment(env_name, project, system, namespace, args,
                        data_dir, report_dir):
    """Recolecta pods/deployments/events/nodos/top/errores de un ambiente."""
    project_dir = report_dir / "projects" / f"{env_name}_{project}"
    project_dir.mkdir(parents=True, exist_ok=True)
    print()
    print("=" * 60)
    print(f"Recolectando {system} / {env_name.upper()} / {project}")
    print(f"Namespace: {namespace}")
    print("=" * 60)

    selected = select_cluster(env_name, project, system, args)
    if not selected:
        return False
    cluster, location = selected
    kube_env = gke_kube_env(cluster, project)
    context = gke_context_name(project, location, cluster)

    artifacts = {
        "pods": kubectl_json(context, kube_env,
                             ["get", "pods", "-n", namespace]),
        "deployments": kubectl_json(context, kube_env,
                                    ["get", "deployments", "-n", namespace]),
        "events": kubectl_json(context, kube_env,
                               ["get", "events", "-n", namespace,
                                "--sort-by=.lastTimestamp"]),
        "nodes": kubectl_json(context, kube_env, ["get", "nodes"]),
    }

    files = {}
    for key, content in artifacts.items():
        default = '{"items":[]}'
        path = data_dir / f"{env_name}_{key}.json"
        path.write_text(content or default, encoding="utf-8")
        files[key] = path

    top = _run(["kubectl", f"--context={context}", "top", "pods",
                "-n", namespace, "--containers", "--no-headers"],
               env=kube_env, timeout=60)
    top_path = data_dir / f"{env_name}_top.txt"
    top_path.write_text(top or "", encoding="utf-8")
    files["top"] = top_path

    log_filter = (f'resource.type="k8s_container" AND '
                  f'resource.labels.namespace_name="{namespace}" AND '
                  f'severity>=ERROR')
    errors = _run(["gcloud", "logging", "read", log_filter,
                   "--project", project,
                   f"--freshness={args.hours}h",
                   f"--limit={args.log_limit}",
                   "--format=json"], timeout=120)
    errors_path = data_dir / f"{env_name}_errors.json"
    errors_path.write_text(errors or "[]", encoding="utf-8")
    files["errors"] = errors_path

    # Copias por proyecto (misma spec: pods/deployments/events/nodes/top/errors)
    for key, path in files.items():
        dest_name = "top.txt" if key == "top" else f"{key}.json"
        shutil.copyfile(path, project_dir / dest_name)

    # resumen.txt — mismo contenido que el jq del script original
    pods_doc = json.loads(files["pods"].read_text(encoding="utf-8")
                          or '{"items":[]}')
    items = pods_doc.get("items", [])
    not_running = [p for p in items
                   if p.get("status", {}).get("phase") not in
                   ("Running", "Succeeded")]
    restarts = sum(cs.get("restartCount", 0) or 0
                   for p in items
                   for cs in (p.get("status", {})
                              .get("containerStatuses") or []))
    (project_dir / "resumen.txt").write_text("\n".join([
        f"Sistema: {system}",
        f"Ambiente: {env_name.upper()}",
        f"Proyecto: {project}",
        f"Namespace: {namespace}",
        f"Pods: {len(items)}",
        f"Pods no Running/Succeeded: {len(not_running)}",
        f"Reinicios acumulados: {restarts}",
    ]) + "\n", encoding="utf-8")
    return True


def system_from_projects(projects):
    """Deriva el sistema (WMS/OMS/CSC/TMS) del equipo de los proyectos.

    'cs-wms' → 'WMS', 'oms' → 'OMS'; equipos sin sistema conocido
    devuelven el nombre del equipo en mayúsculas (ej. 'CMANAGER').
    """
    for env in ENV_ORDER:
        pid = projects.get(env)
        if pid:
            team = team_key_for_project(pid)
            token = team.split("-")[-1].upper()
            return token if token in SYSTEM_NAMESPACES else team.upper()
    return None


def main() -> int:
    args = get_args()

    system = normalize_system(args.system or os.environ.get("SYSTEM", ""))
    # Flujo estilo opción 1: primero la selección de proyectos/equipo
    # (launcher --project/--multi-project o matriz interactiva); el
    # sistema se deriva del equipo elegido.
    projects = resolve_projects(args, system or "", config_path=args.config)
    if not system:
        system = system_from_projects(projects)
    if not system and sys.stdin.isatty():
        system = choose_system_interactive()
    if not system:
        print("ERROR: no se pudo determinar el sistema. Use --system "
              "WMS|OMS|CSC|TMS o seleccione un equipo conocido.",
              file=sys.stderr)
        return 2
    system = normalize_system(system) or system

    namespace = args.namespace or os.environ.get("NAMESPACE") \
        or default_namespace_for(system)

    check_dependencies()

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base_dir = Path(args.output_dir) if args.output_dir else resolve_outcome_dir()
    report_dir = base_dir / f"shift_left_{system.lower()}_{run_id}"
    data_dir = report_dir / "data"
    (report_dir / "projects").mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    failed = []
    for env_name in ENV_ORDER:
        if not collect_environment(env_name, projects[env_name], system,
                                   namespace, args, data_dir, report_dir):
            failed.append(env_name)

    # Importar el builder hermano (misma carpeta).
    sys.path.insert(0, str(SCRIPT_DIR))
    try:
        from shiftleft_dashboard_builder import generate_dashboard
    except ImportError as e:
        print(f"ERROR: no se pudo cargar el builder del dashboard: {e}",
              file=sys.stderr)
        return 1

    dashboard_path = report_dir / f"dashboard_{system.lower()}.html"
    generate_dashboard(data_dir, str(CATALOG_PATH), namespace, system,
                       projects, dashboard_path)

    (report_dir / "LEEME.txt").write_text(
        f"Sistema: {system}\n"
        f"Namespace: {namespace}\n"
        f"Generado UTC: {run_id}\n\n"
        f"Dashboard consolidado: dashboard_{system.lower()}.html\n"
        f"Reportes separados: projects/\n"
        + "".join(f"  {env}_{projects[env]}/\n" for env in ENV_ORDER),
        encoding="utf-8")

    print()
    if failed:
        print(f"ADVERTENCIA: falló la recolección de: {', '.join(failed)}")
    print("Proceso terminado correctamente.")
    print(f"Dashboard: {dashboard_path}")
    print(f"Reportes por proyecto: {report_dir / 'projects'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
