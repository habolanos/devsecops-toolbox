#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Terminal Tools Launcher

Menú para ejecutar scripts shell universales (agnostic) que funcionan
con cualquier Kubernetes cluster (GKE, EKS, AKS, OpenShift, etc.)

Uso:
    python terminal/tools.py
"""

import os
import sys
import subprocess
import platform
from pathlib import Path
from typing import Optional, Dict

# stdout/stderr en UTF-8: sin esto, pipear la salida en Windows (cp1252)
# lanza UnicodeEncodeError al imprimir emojis. Debe correr antes del
# primer print (bootstrap — este launcher no importa base_launcher).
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

# ═══════════════════════════════════════════════════════════════════════════════
# AUTO-INSTALACIÓN DE RICH
# ═══════════════════════════════════════════════════════════════════════════════
def _ensure_rich():
    """Verifica si rich está instalado; si no, lo instala automáticamente."""
    try:
        import rich  # noqa: F401
        return True
    except ImportError:
        pass

    print("📦 Instalando rich para interfaz moderna...")
    pip_args = [sys.executable, "-m", "pip", "install", "-q", "rich"]
    
    try:
        subprocess.check_call(pip_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("✅ Dependencias instaladas correctamente.\n")
        return True
    except subprocess.CalledProcessError:
        print("⚠️  No se pudo instalar rich. Se usará interfaz básica.\n")
        return False

RICH_AVAILABLE = _ensure_rich()

if RICH_AVAILABLE:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.text import Text
    from rich.style import Style
    from rich.box import ROUNDED, DOUBLE_EDGE
    from rich.align import Align

try:
    from search_module import search_and_select_scripts
    SEARCH_AVAILABLE = True
except ImportError:
    SEARCH_AVAILABLE = False

# ═══════════════════════════════════════════════════════════════════════════════
# METADATA
# ═══════════════════════════════════════════════════════════════════════════════
__version__ = "1.8.37"
__author__ = "Harold Adrian"
__description__ = "Terminal Tools - Scripts Universales para Kubernetes"

console = Console() if RICH_AVAILABLE else None
BASE_DIR = Path(__file__).parent.absolute()
SCM_ROOT = BASE_DIR.parent  # Raíz de scm/
CONFIG_FILE = SCM_ROOT / "config.json"  # Ahora apunta a scm/config.json
CONFIG_TEMPLATE = SCM_ROOT / "config.json.template"


def _load_gcp_project_helpers():
    """Carga los helpers de proyectos GCP desde scm/gcp/tools.py
    (load/resolve_cloud_run_projects, get_cloud_run_projects_by_team).
    Se importa por ruta con importlib para evitar colisión del nombre de
    módulo `tools` con este launcher. Devuelve None si no se puede cargar."""
    import importlib.util
    gcp_tools_path = SCM_ROOT / "gcp" / "tools.py"
    if not gcp_tools_path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location(
            "_gcp_project_helpers", str(gcp_tools_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None

# ═══════════════════════════════════════════════════════════════════════════════
# GESTIÓN DE CONFIGURACIÓN
# ═══════════════════════════════════════════════════════════════════════════════
def load_config() -> Dict:
    """Carga la configuración desde config.json si existe."""
    if CONFIG_FILE.exists():
        try:
            import json
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def prepare_env_from_config() -> Dict[str, str]:
    """Prepara variables de entorno desde la configuración."""
    import json
    env = os.environ.copy()
    config = load_config()
    
    # Variables globales
    if config.get("timezone"):
        env["TERMINAL_TIMEZONE"] = config["timezone"]
    if config.get("timeout"):
        env["TERMINAL_TIMEOUT"] = str(config["timeout"])
    if config.get("default_namespace"):
        env["TERMINAL_NAMESPACE"] = config["default_namespace"]
    
    # Variables de K8s
    k8s_config = config.get("kubernetes", {})
    if k8s_config.get("default_limit"):
        env["TERMINAL_K8S_LIMIT"] = str(k8s_config["default_limit"])
    if k8s_config.get("context"):
        env["TERMINAL_K8S_CONTEXT"] = k8s_config["context"]
    
    # Configuración de DB connections (como JSON string)
    db_config = config.get("db_connections", {})
    if db_config:
        env["TERMINAL_DB_CONFIG"] = json.dumps(db_config)
        # También exportar single connection para compatibilidad simple
        single = db_config.get("single", {})
        if single.get("name"):
            env["TERMINAL_DB_NAME"] = single["name"]
        if single.get("url"):
            env["TERMINAL_DB_URL"] = single["url"]

    # Credenciales de Azure DevOps (inspection_errors.sh y otros scripts azdo)
    azdo_config = config.get("azdo", {})
    if azdo_config.get("pat"):
        env.setdefault("AZDO_PAT", azdo_config["pat"])
    if azdo_config.get("organization"):
        env.setdefault("AZDO_ORG", azdo_config["organization"])
    if azdo_config.get("project"):
        env.setdefault("AZDO_PROJECT", azdo_config["project"])
    azdo_projects = azdo_config.get("projects")
    if isinstance(azdo_projects, list) and azdo_projects:
        env.setdefault("AZDO_PROJECTS", ",".join(str(p) for p in azdo_projects))

    # Outcome global para scripts que generan archivos de salida
    out_dir = os.getenv("DEVSECOPS_OUTPUT_DIR") or (config.get("global") or {}).get("output_dir")
    if out_dir:
        out_path = Path(out_dir)
        if not out_path.is_absolute():
            out_path = SCM_ROOT / out_dir
        env.setdefault("DEVSECOPS_OUTPUT_DIR", str(out_path.resolve()))
    else:
        env.setdefault("DEVSECOPS_OUTPUT_DIR", str((SCM_ROOT / "outcome").resolve()))

    return env

class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    YELLOW = '\033[93m'

# ═══════════════════════════════════════════════════════════════════════════════
# SCRIPTS DISPONIBLES
# ═══════════════════════════════════════════════════════════════════════════════
SCRIPTS = {
    "1": {
        "name": "Certificate TLS Report",
        "description": "Valida certificados SSL/TLS remotos desde cualquier cluster K8s (CN, emisor, expiración, chain, TLS version, cipher reales)",
        "path": "check-certificate-report.sh",
        "args": ["host", "port"],
        "status": "ready"
    },
    "2": {
        "name": "Database Connections Checker",
        "description": "Valida conectividad a múltiples instancias PostgreSQL usando netcat (nc)",
        "path": "db-connections-checker.sh",
        "args": ["name", "url"],
        "status": "ready"
    },
    "3": {
        "name": "Deployments Last News",
        "description": "Muestra los deployments más recientes ordenados por fecha de creación",
        "path": "deployments-last-news.sh",
        "args": ["limit"],
        "status": "ready"
    },
    "4": {
        "name": "Deployments Last Update",
        "description": "Muestra deployments ordenados por último rollout (usando ReplicaSet)",
        "path": "deployments-last-update.sh",
        "args": ["limit", "namespace"],
        "status": "ready"
    },
    "5": {
        "name": "Deployments Recent Events",
        "description": "Muestra eventos recientes relacionados con Deployments",
        "path": "deployments-recent-events.sh",
        "args": ["limit", "namespace"],
        "status": "ready"
    },
    "6": {
        "name": "K8s Deploy Manifest Diff",
        "description": "[Informe Ejecutivo] Compara manifiestos del deploy actual vs revisi\u00f3n anterior: imagen, recursos, env vars, ConfigMaps, Secrets, probes, HPA, volumes. Clasifica riesgos (CRITICAL/HIGH/MEDIUM/LOW). Export --export. Exit 0/1/2.",
        "path": "k8s-deploy-manifest-diff.sh",
        "args": ["deployment", "namespace", "flags"],
        "status": "ready"
    },
    "7": {
        "name": "GKE Cluster Memory & CPU Limits Analyzer",
        "description": "Analiza y recomienda límites de CPU y memoria en clústeres GKE basado en métricas de 90 días. Genera reporte Excel con recomendaciones. Pide proyecto(s) GCP (equipo, ambiente o ALL, como la opción 1 de GCP); clústeres filtrados desde config.env o descubiertos con gcloud.",
        "path": "check_cluster_memory_cpu_limits/deployments_info.sh",
        "args": ["gcp_projects"],
        "status": "ready",
        "type": "shell"
    },
    "8": {
        "name": "Setup Entorno DevOps (Linux/WSL)",
        "description": "Configura el entorno Linux para SCM DevOps Engineer: instala gcloud, kubectl, gke-gcloud-auth-plugin, kubectx/kubens, k9s, helm, PowerShell, AWS CLI v2, Azure CLI, jq, python3, pipx, nodejs y git. Requiere Ubuntu/WSL y sudo.",
        "path": "operation_setup_initial/install-devops-tools.sh",
        "args": [],
        "status": "ready",
        "type": "shell"
    },
    "9": {
        "name": "Cert Manager Tools (GKE/GCP)",
        "description": "Submenú de operación de certificados TLS: backup/renovación de Secrets kubernetes.io/tls, validación TLS de endpoints e inventario de ssl-certificates de GCP con cartas para Multicloud.",
        "path": "operation_update_certs_on_gke_gcp/tools.py",
        "args": [],
        "status": "ready",
        "type": "python"
    },
    "10": {
        "name": "AzDO SCM Inspection Violations",
        "description": "Extrae violaciones del stage 'SCM Inspection' de release pipelines Azure DevOps (una pipeline o todas con --all). Requiere curl+jq; PAT desde AZDO_PAT o config.json azdo.pat. CSVs en outcome/.",
        "path": "azdo_check_scm_inspection/inspection_errors.sh",
        "args": ["inspection"],
        "status": "ready",
        "type": "shell"
    },
    "11": {
        "name": "GKE Failed Pods — Scale to Zero",
        "description": "Scans GKE clusters for pods with ACTIVE failures (CrashLoopBackOff, ImagePull, Unschedulable, NotReady) and optionally scales the owning Deployment/StatefulSet to 0 replicas. Clusters from config.json gcp.gke_pods.clusters; action log in outcome/.",
        "path": "gke-failed-pods-scaler.sh",
        "args": [],
        "status": "ready",
        "type": "shell"
    },
    "_system_options": {
        "Q": {
            "name": "Volver al menú principal",
            "description": "Regresar al launcher principal",
            "type": "exit"
        }
    }
}

def build_system_options():
    """
    Construye las opciones de sistema (Q) dinámicamente.
    Reemplaza el hardcode actual con generación dinámica.
    """
    system_opts = SCRIPTS.get("_system_options", {})
    
    for key, opt_config in system_opts.items():
        # Opciones simples (como "Q")
        SCRIPTS[key] = {
            "name": opt_config["name"],
            "description": opt_config["description"],
            "path": None,
            "args": [],
            "status": opt_config.get("type", "exit")
        }

def _init_system_options():
    """Inicializa las opciones de sistema (Q) dinámicamente."""
    build_system_options()

_init_system_options()

STATUS_EMOJI = {
    "ready": "🟢",
    "exit": "🚪"
}

def print_menu_rich():
    """Muestra el menú con Rich."""
    console.print()
    
    # Header
    header = Panel(
        Align.center(Text("🔧 TERMINAL TOOLS", style="bold cyan")),
        box=DOUBLE_EDGE,
        border_style="cyan",
        padding=(1, 2)
    )
    console.print(header)
    
    # Descripción
    console.print(Panel(
        "[dim]Scripts universales para Kubernetes - Compatibles con GKE, EKS, AKS, OpenShift[/dim]",
        box=ROUNDED,
        border_style="dim"
    ))
    console.print()
    
    # Tabla de scripts
    table = Table(
        box=ROUNDED,
        header_style="bold cyan",
        border_style="cyan",
        title="[bold]Scripts Disponibles[/bold]",
        title_style="cyan"
    )
    
    table.add_column("#", justify="center", width=4)
    table.add_column("Nombre", style="white", min_width=25)
    table.add_column("Descripción", style="dim", min_width=60)
    
    for key, script in SCRIPTS.items():
        if key.startswith("_"):
            continue
        name_style = "bold white" if key != "Q" else "bold yellow"
        
        table.add_row(
            f"[cyan]{key}[/cyan]",
            f"[{name_style}]{script['name']}[/{name_style}]",
            script.get('description', '')
        )
    
    console.print(table)
    console.print()

def print_menu_fallback():
    """Muestra el menú sin Rich."""
    print(f"\n{Colors.CYAN}{'='*60}{Colors.ENDC}")
    print(f"{Colors.CYAN}{'🔧  TERMINAL TOOLS':^60}{Colors.ENDC}")
    print(f"{Colors.CYAN}{'='*60}{Colors.ENDC}")
    print(f"{Colors.DIM}Scripts universales para Kubernetes{Colors.ENDC}")
    print()
    
    for key, script in SCRIPTS.items():
        if key.startswith("_"):
            continue
        color = Colors.WARNING if key == "Q" else Colors.BLUE
        print(f"  {color}[{key}]{Colors.ENDC} {Colors.BOLD}{script['name']}{Colors.ENDC}")
        print(f"      {script.get('description', '')}")
    print()

def check_windows_compatibility():
    """Verifica si estamos en Windows y muestra advertencia."""
    if platform.system() == "Windows":
        print(f"\n{Colors.FAIL}{'='*60}{Colors.ENDC}")
        print(f"{Colors.FAIL}  ⚠️  ATENCIÓN: PLATAFORMA WINDOWS DETECTADA{Colors.ENDC}")
        print(f"{Colors.FAIL}{'='*60}{Colors.ENDC}")
        print(f"\n{Colors.WARNING}Los scripts de esta sección son archivos shell (.sh){Colors.ENDC}")
        print(f"{Colors.WARNING}y requieren un entorno Linux/Unix para ejecutarse.{Colors.ENDC}")
        print(f"\n{Colors.CYAN}Opciones:{Colors.ENDC}")
        print(f"  1. Ejecutar en {Colors.BOLD}WSL (Windows Subsystem for Linux){Colors.ENDC}")
        print(f"  2. Usar {Colors.BOLD}Git Bash{Colors.ENDC} o similar")
        print(f"  3. Conectarse a una máquina Linux remota")
        print(f"\n{Colors.FAIL}Presione Enter para volver al menú principal...{Colors.ENDC}")
        input()
        return False
    return True

def run_script(script_key: str):
    """Ejecuta el script seleccionado."""
    if script_key not in SCRIPTS or script_key.startswith("_"):
        print(f"{Colors.FAIL}Opción no válida.{Colors.ENDC}")
        return
    
    script = SCRIPTS[script_key]
    
    if script_key == "Q":
        print(f"\n{Colors.GREEN}Volviendo al menú principal...{Colors.ENDC}")
        return
    
    print(f"\n{Colors.HEADER}=== {script['name']} ==={Colors.ENDC}")
    print(f"{script['description']}\n")
    
    script_path = BASE_DIR / script["path"]
    
    if not script_path.exists():
        print(f"{Colors.FAIL}Error: No se encontró el script {script_path}{Colors.ENDC}")
        input("\nPresione Enter para continuar...")
        return
    
    # Determinar tipo de script
    script_type = script.get("type", "shell")
    
    # Verificar compatibilidad con Windows para scripts shell
    if script_type == "shell" and not check_windows_compatibility():
        return
    
    # Construir comando base
    if script_type == "python":
        cmd = [sys.executable, str(script_path)]
    else:
        cmd = ["bash", str(script_path)]
    
    # Solicitar argumentos
    args = script.get("args", [])
    
    if "host" in args:
        host = input(f"{Colors.BOLD}Host a validar (ej: api.ejemplo.com): {Colors.ENDC}").strip()
        if not host:
            print(f"{Colors.FAIL}Se requiere el host.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        cmd.append(host)
    
    if "port" in args:
        port = input(f"{Colors.BOLD}Puerto [443]: {Colors.ENDC}").strip()
        if not port:
            port = "443"
        cmd.append(port)
    
    if "name" in args and "url" in args:
        # Para db-connections-checker.sh
        name = input(f"{Colors.BOLD}Nombre de la conexión (ej: prod-db) [dejar vacío para usar config.json]: {Colors.ENDC}").strip()
        if name:
            url = input(f"{Colors.BOLD}URL JDBC (ej: jdbc:postgresql://host:5432/db): {Colors.ENDC}").strip()
            if url:
                cmd.append(name)
                cmd.append(url)
            else:
                print(f"{Colors.WARNING}URL no proporcionada, se usará configuración de config.json{Colors.ENDC}")
        else:
            print(f"{Colors.CYAN}Usando conexiones desde config.json{Colors.ENDC}")
    
    if "limit" in args:
        limit = input(f"{Colors.BOLD}Cantidad a mostrar [15]: {Colors.ENDC}").strip()
        if not limit:
            limit = "15"
        cmd.append(limit)
    
    if "namespace" in args and "deployment" not in args:
        ns = input(f"{Colors.BOLD}Namespace (vacío para todos): {Colors.ENDC}").strip()
        if ns:
            cmd.append(ns)

    if "deployment" in args:
        deploy = input(f"{Colors.BOLD}Nombre del Deployment (ej: orders-service): {Colors.ENDC}").strip()
        if not deploy:
            print(f"{Colors.FAIL}Se requiere el nombre del Deployment.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        ns = input(f"{Colors.BOLD}Namespace (ej: prod): {Colors.ENDC}").strip()
        if not ns:
            print(f"{Colors.FAIL}Se requiere el namespace.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        cmd.append(deploy)
        cmd.append(ns)

    if "flags" in args:
        exp = input(f"{Colors.BOLD}¿Exportar informe a outcome/? (s/n) [n]: {Colors.ENDC}").strip().lower()
        if exp == "s":
            cmd.append("--export")
        full_env = input(f"{Colors.BOLD}¿Mostrar valores de env vars directas? (s/n) [n]: {Colors.ENDC}").strip().lower()
        if full_env == "s":
            cmd.append("--full-env")
        no_ev = input(f"{Colors.BOLD}¿Omitir sección de eventos? (s/n) [n]: {Colors.ENDC}").strip().lower()
        if no_ev == "s":
            cmd.append("--no-events")
        no_cmds = input(f"{Colors.BOLD}¿Desactivar exportación de comandos PRD? (s/n) [n]: {Colors.ENDC}").strip().lower()
        if no_cmds == "s":
            cmd.append("--no-commands")

    if "inspection" in args:
        # azdo_check_scm_inspection/inspection_errors.sh
        if not os.environ.get("AZDO_PAT"):
            cfg_pat = load_config().get("azdo", {}).get("pat")
            pat_src = "config.json (azdo.pat)" if cfg_pat else "NO CONFIGURADO — defina azdo.pat o exporte AZDO_PAT"
            print(f"{Colors.DIM}PAT: {pat_src}{Colors.ENDC}")
        scope = input(f"{Colors.BOLD}Pipeline (ID o nombre) o 'ALL' para todas: {Colors.ENDC}").strip()
        if not scope:
            print(f"{Colors.FAIL}Se requiere una pipeline o ALL.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        if scope.lower() == "all":
            cmd.append("--all")
        else:
            cmd.append(scope)
        sev = input(f"{Colors.BOLD}Severidad a mostrar, ej. critical,high [default del script]: {Colors.ENDC}").strip()
        if sev:
            cmd.extend(["--severity", sev])
        stage = input(f"{Colors.BOLD}Stage a inspeccionar [SCM Inspection]: {Colors.ENDC}").strip()
        if stage:
            cmd.extend(["--stage", stage])
        if scope.lower() != "all":
            rel = input(f"{Colors.BOLD}Release ID (vacío = último run del stage): {Colors.ENDC}").strip()
            if rel:
                cmd.extend(["--release", rel])
            keep = input(f"{Colors.BOLD}¿Guardar logs crudos del stage en outcome/? (s/n) [n]: {Colors.ENDC}").strip().lower()
            if keep == "s":
                cmd.append("--keep-logs")

    if "gcp_projects" in args:
        # check_cluster_memory_cpu_limits/deployments_info.sh — mismo prompt
        # multi-proyecto que la opción 1 de GCP (equipos de config.json,
        # alias equipo/ambiente, ALL o IDs literales separados por coma).
        helpers = _load_gcp_project_helpers()
        teams = helpers.get_cloud_run_projects_by_team() if helpers else {}
        print(f"\n{Colors.BOLD}Proyecto(s) GCP (separados por comas), un equipo, un ambiente o ALL:{Colors.ENDC}")
        if teams:
            print(f"{Colors.DIM}Equipos disponibles:{Colors.ENDC}")
            for team, projs in teams.items():
                print(f"{Colors.DIM}  {team.upper()}: {', '.join(projs)}{Colors.ENDC}")
        print(f"{Colors.DIM}  También puede ingresar un equipo (ej. CSC, WMS), un ambiente (dev, qa, stag) o ALL (todos){Colors.ENDC}")
        print(f"{Colors.DIM}  Vacío = todos los clústeres configurados en config.env (sin filtrar){Colors.ENDC}")
        print(f"{Colors.BOLD}→ {Colors.ENDC}", end="")
        projects_input = input().strip()
        if not projects_input:
            print(f"{Colors.GREEN}Usando todos los clústeres configurados en config.env{Colors.ENDC}")
        else:
            project_tokens = [p.strip() for p in projects_input.split(',') if p.strip()]
            project_list = helpers.resolve_cloud_run_projects(projects_input) if helpers else project_tokens
            if not project_list:
                print(f"{Colors.FAIL}No se resolvió ningún proyecto.{Colors.ENDC}")
                input("\nPresione Enter para continuar...")
                return
            if len(project_list) > 1 and len(project_tokens) == 1:
                alias = project_tokens[0].upper()
                env_norm = getattr(helpers, "_ENV_NORM", {}) if helpers else {}
                if alias == "ALL":
                    label = "todos los equipos"
                elif project_tokens[0].lower() in env_norm:
                    label = f"ambiente {env_norm[project_tokens[0].lower()]}"
                else:
                    label = f"equipo {alias}"
                print(f"{Colors.GREEN}✅ Seleccionado {label}: {len(project_list)} proyecto(s){Colors.ENDC}")
            if len(project_list) == 1:
                print(f"{Colors.GREEN}Usando proyecto: {project_list[0]}{Colors.ENDC}")
            else:
                print(f"{Colors.GREEN}Usando {len(project_list)} proyectos: {', '.join(project_list)}{Colors.ENDC}")
            cmd.extend(project_list)

    print(f"\n{Colors.CYAN}Ejecutando: {' '.join(cmd)}{Colors.ENDC}\n")
    
    # Preparar variables de entorno con configuración
    env = prepare_env_from_config()
    
    try:
        subprocess.run(cmd, check=True, env=env)
    except subprocess.CalledProcessError as e:
        print(f"\n{Colors.FAIL}Error al ejecutar el script: {e}{Colors.ENDC}")
    except FileNotFoundError as e:
        print(f"\n{Colors.FAIL}No se pudo ejecutar '{cmd[0]}': {e}{Colors.ENDC}")
        if cmd[0] == "bash":
            print(f"{Colors.WARNING}Este script requiere bash — use WSL o Git Bash.{Colors.ENDC}")
    except Exception as e:
        print(f"\n{Colors.FAIL}Error inesperado al ejecutar el script: {e}{Colors.ENDC}")
    except KeyboardInterrupt:
        print(f"\n{Colors.WARNING}Ejecución interrumpida.{Colors.ENDC}")

    input("\nPresione Enter para continuar...")

def main():
    """Bucle principal del menú."""
    # --run <key>: ejecución directa sin menú (usado por la TUI k9s)
    if "--run" in sys.argv:
        _i = sys.argv.index("--run")
        _key = sys.argv[_i + 1].upper() if _i + 1 < len(sys.argv) else ""
        if _key in SCRIPTS:
            run_script(_key)
        else:
            print(f"{Colors.FAIL}Opción no válida: {_key}{Colors.ENDC}")
            sys.exit(2)
        return
    while True:
        if RICH_AVAILABLE and console:
            print_menu_rich()
        else:
            print_menu_fallback()
        
        try:
            choice = input(f"{Colors.BOLD}Seleccione una opción (o '/' para buscar): {Colors.ENDC}").strip().upper()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{Colors.GREEN}Saliendo...{Colors.ENDC}")
            break
        
        # Opción de búsqueda
        if choice == "/":
            if SEARCH_AVAILABLE:
                choice = search_and_select_scripts(SCRIPTS)
                if choice is None:
                    continue
            else:
                print(f"\n{Colors.YELLOW}⚠️  Búsqueda no disponible{Colors.ENDC}")
                input("\nPresione Enter para continuar...")
                continue
        
        if choice == "Q":
            print(f"\n{Colors.GREEN}Volviendo al menú principal...{Colors.ENDC}")
            break
        
        run_script(choice)

if __name__ == "__main__":
    main()
