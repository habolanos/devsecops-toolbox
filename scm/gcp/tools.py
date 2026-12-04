#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
GCP Tools Launcher

Este script proporciona una interfaz de menú para ejecutar las herramientas de GCP
desde un solo lugar.

Ahora:
- Crea (si no existe) un entorno virtual en BASE_DIR/.venv
- Instala los requirements de cada herramienta dentro de ese venv
- Ejecuta las herramientas usando el Python del venv

Uso:
    python gcp_tools_launcher.py
"""

import datetime
import json
import os
import sys
import subprocess
import platform
from pathlib import Path
from typing import Optional, Dict, List

# stdout/stderr en UTF-8: sin esto, pipear la salida en Windows (cp1252)
# lanza UnicodeEncodeError al imprimir emojis. Debe correr antes del
# primer print (bootstrap — no depende de base_launcher).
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

# Rich imports para interfaz moderna
try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.text import Text
    from rich.style import Style
    from rich.box import ROUNDED, DOUBLE_EDGE, HEAVY
    from rich.align import Align
    from rich.columns import Columns
    from rich import print as rprint
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

try:
    from search_module import search_and_select_tools
    SEARCH_AVAILABLE = True
except ImportError:
    SEARCH_AVAILABLE = False


try:
    from base_launcher import (
        clear_screen, print_header, print_menu,
        get_menu_order, get_auto_tools, build_system_options,
        log_command, run_tool, Colors
    )
    BASE_LAUNCHER_AVAILABLE = True
except ImportError:
    BASE_LAUNCHER_AVAILABLE = False

# ═══════════════════════════════════════════════════════════════════════════════
# METADATA DEL PROGRAMA
# ═══════════════════════════════════════════════════════════════════════════════
__version__ = "1.8.37"
__author__ = "Harold Adrian"
__description__ = "Launcher unificado de herramientas GCP"

# Consola Rich
console = Console() if RICH_AVAILABLE else None

# ═══════════════════════════════════════════════════════════════════════════════
# GRUPOS DE HERRAMIENTAS
# ═══════════════════════════════════════════════════════════════════════════════
TOOL_GROUPS = {
    "monitoring": {"name": "Monitoreo", "emoji": "📊", "color": "cyan"},
    "iam": {"name": "IAM & Security", "emoji": "🔐", "color": "yellow"},
    "security": {"name": "Security", "emoji": "🛡️", "color": "red"},
    "database": {"name": "Database", "emoji": "💾", "color": "magenta"},
    "network": {"name": "Networking", "emoji": "🌐", "color": "blue"},
    "kubernetes": {"name": "Kubernetes", "emoji": "☸️", "color": "green"},
    "artifacts": {"name": "Artifacts", "emoji": "📦", "color": "red"},
    "inventory": {"name": "Inventory", "emoji": "📋", "color": "bright_white"},
    "reports": {"name": "Reports", "emoji": "📈", "color": "bright_white"},
    "cloudrun": {"name": "Cloud Run", "emoji": "🚀", "color": "bright_cyan"},
    "consolidation": {"name": "Consolidación", "emoji": "🔗", "color": "bright_magenta"},
    "system": {"name": "Sistema", "emoji": "⚙️", "color": "white"},
}

GROUP_ORDER = list(TOOL_GROUPS.keys())

# Colores para la salida en consola
class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'
    DIM = '\033[2m'

# Configuración de rutas
BASE_DIR = Path(__file__).parent.absolute()
# Python con el que se ejecuta el launcher (host)
HOST_PYTHON = sys.executable or "python"
# Directorio del venv (único para todas las herramientas)
VENV_DIR = BASE_DIR / ".venv"
# Archivo marker para tracking de dependencias instaladas
INSTALLED_MARKER = VENV_DIR / ".installed_requirements"

# Proyecto GCP por defecto
DEFAULT_PROJECT_ID = "cpl-cs-wms-qa-30112023"

# Cluster por defecto
DEFAULT_CLUSTER_ID = "gke-cs-wms-qa-01"

# Deployment por defecto para checkers de conectividad
DEFAULT_DEPLOYMENT = "ds-ppm-pricing-discount"

# Proyectos GCP predefinidos por equipo para el diagnóstico Cloud Run.
# Fallback cuando config.json no existe o no define service_accounts_reporter.projects.
CLOUD_RUN_PROJECTS_BY_TEAM = {
    "CMANAGER": ["cpl-cmanager-dev-13072023", "cpl-cmanager-qa-13072023", "cpl-cmanager-stag-01052025"],
    "CSC": ["cpl-cs-csc-dev-16112023", "cpl-cs-csc-qa-16112023", "cpl-cs-csc-stag-11042025"],
    "WMS": ["cpl-cs-wms-dev-30112023", "cpl-cs-wms-qa-30112023", "cpl-cs-wms-stag-09042025"],
    "OMS": ["cpl-oms-dev-08082024", "cpl-oms-qa-08062023", "cpl-oms-stag-09042025"],
}

_ENV_TOKENS = {"dev", "qa", "stg", "stag", "prod", "prd"}
_ENV_NORM = {"dev": "dev", "qa": "qa", "stg": "stg", "stag": "stg",
             "prod": "prod", "prd": "prod"}
_CONFIG_PROJECT_GROUPS = None


def _scm_config_path() -> Path:
    """Ruta a scm/config.json relativa a este módulo (scm/gcp/tools.py)."""
    return Path(__file__).resolve().parents[1] / "config.json"


def load_projects_from_config(path: Optional[Path] = None) -> List[str]:
    """Lee gcp.service_accounts_reporter.projects de scm/config.json.

    Retorna [] si el archivo no existe, no parsea o la lista está vacía.
    """
    cfg_path = Path(path) if path else _scm_config_path()
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        projects = (data.get("gcp", {}).get("service_accounts_reporter", {})
                    .get("projects", []))
        return [p.strip() for p in projects if isinstance(p, str) and p.strip()]
    except (OSError, json.JSONDecodeError, AttributeError):
        return []


def env_key_of_project(project: str) -> Optional[str]:
    """Ambiente normalizado del project ID ('stag'->'stg', 'prd'->'prod');
    None si el ID no trae token de ambiente."""
    for token in project.split("-"):
        env = _ENV_NORM.get(token.lower())
        if env:
            return env
    return None


def team_key_for_project(project: str) -> str:
    """Deriva la clave de equipo desde el project ID.

    'cpl-cs-csc-qa-16112023' -> 'cs-csc'; 'cpl-oms-stag-09042025' -> 'oms'.
    IDs sin token de ambiente se agrupan bajo 'otros'.
    """
    tokens = project.split("-")
    idx = next((i for i, t in enumerate(tokens) if t.lower() in _ENV_TOKENS), None)
    if idx is None:
        return "otros"
    team = tokens[1:idx] if tokens and tokens[0].lower() == "cpl" else tokens[:idx]
    return "-".join(team).lower() or "otros"


def group_projects_by_team(projects: List[str]) -> Dict[str, List[str]]:
    """Agrupa una lista plana de proyectos por equipo derivado del ID."""
    groups: Dict[str, List[str]] = {}
    for proj in projects:
        groups.setdefault(team_key_for_project(proj), []).append(proj)
    return groups


def get_cloud_run_projects_by_team() -> Dict[str, List[str]]:
    """Equipos -> proyectos. Lee config.json; fallback al dict hardcoded."""
    global _CONFIG_PROJECT_GROUPS
    if _CONFIG_PROJECT_GROUPS is None:
        from_config = load_projects_from_config()
        if from_config:
            _CONFIG_PROJECT_GROUPS = group_projects_by_team(from_config)
        else:
            flat = [p for projs in CLOUD_RUN_PROJECTS_BY_TEAM.values() for p in projs]
            _CONFIG_PROJECT_GROUPS = group_projects_by_team(flat)
    return _CONFIG_PROJECT_GROUPS


def _match_team_key(name: str, groups: Dict[str, List[str]]) -> Optional[str]:
    """Resuelve un alias de equipo contra las claves derivadas.

    Coincidencia exacta o por sufijo: 'csc' -> 'cs-csc', 'wms' -> 'cs-wms'.
    """
    norm = name.strip().lower()
    if norm in groups:
        return norm
    for key in groups:
        if key.endswith("-" + norm):
            return key
    return None


def resolve_cloud_run_projects(project_input: str):
    """Expande ALL, un alias de equipo, token(s) de ambiente
    (dev/qa/stg/stag/prod/prd) o devuelve los IDs ingresados."""
    tokens = [item.strip() for item in project_input.split(",") if item.strip()]
    if len(tokens) == 1:
        groups = get_cloud_run_projects_by_team()
        key = tokens[0].upper()
        if key == "ALL":
            return [p for projs in groups.values() for p in projs]
        team_key = _match_team_key(tokens[0], groups)
        if team_key:
            return list(groups[team_key])
    # Tokens de ambiente: cada uno expande a los proyectos configurados de
    # ese ambiente en todos los equipos (mezclables con IDs, sin duplicados).
    if any(t.lower() in _ENV_NORM for t in tokens):
        groups = get_cloud_run_projects_by_team()
        expanded, seen = [], set()
        for tok in tokens:
            env = _ENV_NORM.get(tok.lower())
            candidates = ([p for projs in groups.values() for p in projs
                           if env_key_of_project(p) == env]
                          if env else [tok])
            for p in candidates:
                if p not in seen:
                    seen.add(p)
                    expanded.append(p)
        return expanded
    return tokens


def cloud_run_env_names(projects_list):
    """Nombres de ambiente para mostrar junto a cada proyecto.

    <=4 proyectos que correspondan exactamente a un equipo (o IDs sin token
    de ambiente): posicional dev/qa/stg/prod. En otro caso (modo ALL o
    selección por ambiente/subconjunto): etiqueta '<equipo>-<env>' derivada
    del project ID (ej. 'cs-wms-dev', 'oms-stg').
    """
    if len(projects_list) <= 4:
        groups = get_cloud_run_projects_by_team()
        is_team_pick = any(list(projs) == list(projects_list)
                           for projs in groups.values())
        has_env = any(env_key_of_project(p) for p in projects_list)
        if is_team_pick or not has_env:
            return ["dev", "qa", "stg", "prod"][:len(projects_list)]
    names = []
    for proj in projects_list:
        env = env_key_of_project(proj)
        if env is None:
            names.append(proj)
            continue
        team = team_key_for_project(proj)
        names.append(f"{team}-{env}" if team != "otros" else env)
    return names

# Scripts que soportan multiples proyectos separados por coma en --project
MULTI_PROJECT_SCRIPTS = {
    "gcp_gateway_checker",
    "gcp_load_balancer_checker",
    "gcp_service_account_checker",
    "gcp_sa_multi_project_reporter",
}

# Scripts que soportan --multi-project (parametro explicito para comma-separated)
MULTI_PROJECT_PARAM_SCRIPTS = {
    "gcp_monitor",
    "gke_deployments_report",
    "gke_monitor_node",
    "event_tracker",
    "gcp_shift_left_dashboard",
}

# Definición de las herramientas disponibles (con grupo asignado)
# Ordenadas por grupo: monitoring(1-2, 24-26), iam(3-5), security(6), database(7-9), network(10-13), kubernetes(14-19), artifacts(20), inventory(22), reports(21)
TOOLS = {
    # ══════════ MONITORING (1-2, 24-25) ══════════
    "1": {
        "name": "Monitoreo de Recursos GCP",
        "description": "Monitorea recursos GCP (CPU, memoria, SQL, etc.)",
        "path": "monitoring/gcp_monitor.py",
        "args": ["--project", "--multi-project", "--shift-left"],
        "requirements": "monitoring/requirements.txt",
        "group": "monitoring",
        "status": "ready"
    },
    "2": {
        "name": "Reporte de Despliegues GKE",
        "description": "Lista todos los pos y servicios, identifica reinicios y Genera un reporte detallado de los despliegues en GKE",
        "path": "monitoring/gke_deployments_report.py",
        "args": ["--project", "--multi-project"],
        "requirements": "monitoring/requirements.txt",
        "group": "monitoring",
        "status": "ready"
    },
    "24": {
        "name": "GKE Node Resources Monitor",
        "description": "Uso de CPU y memoria por nodo en clusters GKE (HTML report)",
        "path": "monitoring/gke_monitor_node.py",
        "args": ["--project", "--multi-project", "--output"],
        "requirements": "monitoring/requirements.txt",
        "group": "monitoring",
        "status": "ready",
        "export_choices": ["console", "html", "ninguno"],
        "export_default": "html",
        "auto_run": {"output_format": "html"}
    },
    "25": {
        "name": "GKE Pod Resources Monitor",
        "description": "Uso de CPU y memoria por pod en clusters GKE con selección interactiva",
        "path": "monitoring/gke_monitor_pod.py",
        "args": ["--project", "--namespace", "--sort", "--top"],
        "requirements": "monitoring/requirements.txt",
        "group": "monitoring",
        "status": "ready",
        "auto_run": {"skip_output": True}
    },
    "26": {
        "name": "Shift-Left Multi-Env Dashboard",
        "description": "Dashboard consolidado DEV/QA/STG por sistema (WMS/OMS/CSC/TMS): severidad por pod, eventos K8s, errores Cloud Logging, eficiencia vs requests y catálogo de observabilidad",
        "path": "shift-left/gcp_shift_left_dashboard.py",
        "args": ["--project", "--multi-project"],
        "interactive": True,
        "requirements": None,
        "group": "monitoring",
        "status": "ready",
        "additional_args": ["--config", "scm/config.json"]
    },
    # ══════════ IAM & SECURITY (3-5) ══════════
    "3": {
        "name": "Reporte de Roles y Permisos IAM",
        "description": "Genera un reporte detallado de roles y permisos IAM",
        "path": "rolesypermisos/gcp_iam_roles_report.py",
        "args": ["--project"],
        "requirements": "rolesypermisos/requirements.txt",
        "group": "iam",
        "status": "ready"
    },
    "4": {
        "name": "Service Account Checker",
        "description": "Lista y analiza Service Accounts, keys y roles IAM",
        "path": "service-account/gcp_service_account_checker.py",
        "args": ["-o"],
        "requirements": None,
        "group": "iam",
        "status": "ready"
    },
    "5": {
        "name": "Certificate Manager Checker",
        "description": "Monitorea certificados SSL/TLS en Certificate Manager",
        "path": "certificate-manager/gcp_certificate_checker.py",
        "args": ["--project", "--output"],
        "requirements": None,
        "group": "iam",
        "status": "ready"
    },
    # ══════════ SECURITY (6) ══════════
    "6": {
        "name": "Cloud Armor Checker",
        "description": "Audita Security Policies (WAF/DDoS), cobertura de backends y gaps de seguridad",
        "path": "cloud-armor/gcp_cloud_armor_checker.py",
        "args": ["--project", "--view", "--audit", "--severity", "--compare", "--output"],
        "requirements": "cloud-armor/requirements.txt",
        "group": "security",
        "status": "ready"
    },
    # ══════════ DATABASE (7-9) ══════════
    "7": {
        "name": "Cloud SQL Disk Monitor",
        "description": "Monitorea uso de disco en instancias Cloud SQL",
        "path": "cloud-sql/gcp_disk_checker.py",
        "args": ["--project", "-o"],
        "requirements": "cloud-sql/requirements.txt",
        "group": "database",
        "status": "ready"
    },
    "8": {
        "name": "Cloud SQL Database Checker",
        "description": "Lista bases de datos por instancia de Cloud SQL",
        "path": "cloud-sql/gcp_database_checker.py",
        "args": ["--project", "-o"],
        "requirements": "cloud-sql/requirements.txt",
        "group": "database",
        "status": "ready"
    },
    "9": {
        "name": "Cloud SQL Comparator",
        "description": "Compara instancias Cloud SQL (edición, tipo, puertos, IPs) entre dos proyectos GCP",
        "path": "cloud-sql/gcp_sql_comparator.py",
        "args": ["--project1", "--project2", "--instance", "--output", "--all"],
        "requirements": "cloud-sql/requirements.txt",
        "group": "database",
        "status": "ready"
    },
    # ══════════ NETWORKING (10-13) ══════════
    "10": {
        "name": "VPC Networks Checker",
        "description": "Visualiza VPC, subnets, IPs, CIDR, firewall y rutas",
        "path": "vpc-networks/gcp_vpc_networks_checker.py",
        "args": ["--project", "-o"],
        "requirements": "vpc-networks/requirements.txt",
        "group": "network",
        "status": "ready"
    },
    "11": {
        "name": "Gateway Services Checker",
        "description": "Monitorea Gateways, HTTPRoutes, Services y Policies en GKE. Detecta HTTPRoutes duplicadas/conflictivas por Gateway con niveles de severidad (CRITICAL/HIGH/MEDIUM). Genera dashboard HTML interactivo por defecto",
        "path": "gateway-services/gcp_gateway_checker.py",
        "args": ["--project", "--cluster", "--namespace", "--view", "-o"],
        "requirements": "gateway-services/requirements.txt",
        "group": "network",
        "status": "ready"
    },
    "12": {
        "name": "Load Balancer Checker",
        "description": "Analiza Load Balancers, Backend Services, Health Checks y SSL",
        "path": "load-balancer/gcp_load_balancer_checker.py",
        "args": ["--project", "--view", "-o"],
        "requirements": None,
        "group": "network",
        "status": "ready"
    },
    "13": {
        "name": "IP Addresses Checker",
        "description": "Analiza capacidad de red de clusters GKE (IPs de pods y servicios)",
        "path": "vpc-networks/gcp_ip_addresses_checker.py",
        "args": ["--project", "--cluster", "--region", "-o"],
        "requirements": None,
        "group": "network",
        "status": "ready"
    },
    # ══════════ KUBERNETES (14-19) ══════════
    "14": {
        "name": "GKE Cluster Checker",
        "description": "Monitorea clusters GKE, versiones, nodos y pods",
        "path": "cluster-gke/gcp_cluster_checker.py",
        "args": ["--project", "--output"],
        "requirements": None,
        "group": "kubernetes",
        "status": "ready"
    },
    "15": {
        "name": "Secrets & ConfigMaps Checker",
        "description": "Valida referencias de Secrets y ConfigMaps en GKE",
        "path": "secrets-configmaps/gcp_secrets_configmaps_checker.py",
        "args": ["--project", "--cluster", "--output"],
        "requirements": None,
        "group": "kubernetes",
        "status": "ready"
    },
    "16": {
        "name": "Pod Connectivity Checker",
        "description": "Valida conectividad desde un Pod GKE hasta Cloud SQL (TCP + infraestructura GCP)",
        "path": "connectivity/pod_connectivity_checker.py",
        "args": ["--deployment", "--sql-instance", "-o"],
        "requirements": None,
        "group": "kubernetes",
        "status": "ready"
    },
    "17": {
        "name": "Deploy Dependency Checker",
        "description": "Analiza ConfigMaps de un deployment y valida conexiones a bases de datos (TCP + DB Probe opcional)",
        "path": "connectivity/deploy_dependency_checker.py",
        "args": ["--project", "--cluster", "--region", "--deployment", "--namespace", "--probe-mode", "--probe-image", "--timeout", "--db-probe", "-o"],
        "requirements": "requirements.txt",
        "group": "kubernetes",
        "status": "ready"
    },
    "18": {
        "name": "Cloud Run Checker",
        "description": "Analiza servicios Cloud Run, revisiones, Jobs, IAM y networking",
        "path": "cloud-run/gcp_cloudrun_checker.py",
        "args": ["--project", "--region", "--view", "--compare", "-o"],
        "requirements": None,
        "group": "kubernetes",
        "status": "ready"
    },
    "19": {
        "name": "Deployment Validator",
        "description": "Valida ConfigMaps, Secrets y conectividad de un Deployment (TCP + DB Probe opcional)",
        "path": "connectivity/deployment_validator.py",
        "args": ["--project", "--cluster", "--region", "--deployment", "--namespace", "--validate", "--probe-image", "--timeout", "--db-probe", "--severity", "-o"],
        "requirements": "requirements.txt",
        "group": "kubernetes",
        "status": "ready"
    },
    # ══════════ ARTIFACTS (20) ══════════
    "20": {
        "name": "Artifact Registry Tag Filter",
        "description": "Filtra y exporta imágenes de Artifact Registry a Excel",
        "path": "artifact-registry/tag_filter.py",
        "args": ["--csv-file"],
        "requirements": "artifact-registry/requirements.txt",
        "group": "artifacts",
        "status": "ready"
    },
    # ══════════ INVENTORY (22) ══════════
    "22": {
        "name": "Inventario GCP (K8s + Cloud SQL)",
        "description": "Inventario consolidado por proyecto: clusters, deployments (READY + imagen por contenedor), services, ingress, gateways, httproutes, Cloud SQL/databases, Cloud Run y Pub/Sub → CSVs + Excel con gráficos",
        "path": "inventory/run_inventory.py",
        "args": [],
        "requirements": "inventory/requirements.txt",
        "group": "inventory",
        "status": "ready"
    },
    # ══════════ REPORTS (21) ══════════
    "21": {
        "name": "Visualizar Reportes JSON",
        "description": "Genera graficos HTML desde reportes JSON de los checkers",
        "path": "reports-viewer/gcp_reports_viewer.py",
        "args": [],
        "requirements": "reports-viewer/requirements.txt",
        "group": "reports",
        "status": "ready"
    },
    # ══════════ CLOUD RUN (28-34) ══════════
    "28": {
        "name": "Cloud Run Health Analyzer",
        "description": "Análisis profundo de salud y rendimiento de servicios Cloud Run",
        "path": "cloud-run/gcp_cloudrun_health_analyzer.py",
        "args": ["--project", "--region", "--service", "--output", "--debug", "--timezone"],
        "requirements": None,
        "group": "cloudrun",
        "status": "ready"
    },
    "29": {
        "name": "Cloud Run Security Auditor",
        "description": "Auditoría completa de seguridad en Cloud Run",
        "path": "cloud-run/gcp_cloudrun_security_auditor.py",
        "args": ["--project", "--region", "--service", "--severity", "--output", "--debug", "--timezone"],
        "requirements": None,
        "group": "cloudrun",
        "status": "ready"
    },
    "30": {
        "name": "Cloud Run Cost Analyzer",
        "description": "Análisis de costos y optimización de recursos",
        "path": "cloud-run/gcp_cloudrun_cost_analyzer.py",
        "args": ["--project", "--region", "--compare", "--period", "--output", "--debug", "--timezone"],
        "requirements": None,
        "group": "cloudrun",
        "status": "ready"
    },
    "31": {
        "name": "Cloud Run Deployment Validator",
        "description": "Validación de configuración pre-deploy",
        "path": "cloud-run/gcp_cloudrun_deployment_validator.py",
        "args": ["--project", "--config", "--strict", "--output", "--debug"],
        "requirements": None,
        "group": "cloudrun",
        "status": "ready"
    },
    "32": {
        "name": "Cloud Run Traffic Analyzer",
        "description": "Análisis de tráfico y distribución entre servicios",
        "path": "cloud-run/gcp_cloudrun_traffic_analyzer.py",
        "args": ["--project", "--region", "--service", "--period", "--output", "--debug"],
        "requirements": None,
        "group": "cloudrun",
        "status": "ready"
    },
    "33": {
        "name": "Cloud Run Dependency Mapper",
        "description": "Mapeo de dependencias y conectividad",
        "path": "cloud-run/gcp_cloudrun_dependency_mapper.py",
        "args": ["--project", "--region", "--service", "--depth", "--output", "--debug"],
        "requirements": None,
        "group": "cloudrun",
        "status": "ready"
    },
    "34": {
        "name": "Cloud Run Executive Dashboard",
        "description": "Dashboard ejecutivo consolidado de Cloud Run",
        "path": "cloud-run/gcp_cloudrun_executive_dashboard.py",
        "args": ["--project", "--region", "--period", "--format", "--output", "--debug"],
        "requirements": None,
        "group": "cloudrun",
        "status": "ready"
    },
    "35": {
        "name": "Cloud Run VPC IP Diagnostic",
        "description": "Diagnóstico de saturación IPs en VPC Connectors y planificación de rangos CIDR por ambiente (Dev/QA/Stg/Prod)",
        "path": "cloud-run/gcp_cloudrun_vpc_ip_diagnostic.py",
        "args": ["--projects", "--host-project", "--host-projects", "--auto-detect-host", "--region", "--output", "--debug", "--parallel", "--max-workers", "--timezone"],
        "requirements": "monitoring/requirements.txt",
        "group": "cloudrun",
        "status": "ready"
    },
    # ══════════ CONSOLIDATION (36-38) ══════════
    "36": {
        "name": "Cloud Functions Analyzer",
        "description": "Análisis profundo de Cloud Functions (seguridad, costos, triggers, performance)",
        "path": "cloud-functions/gcp_cloud_functions_analyzer.py",
        "args": ["--project", "--view", "--output", "--debug", "--timezone"],
        "requirements": None,
        "group": "consolidation",
        "status": "ready"
    },
    "37": {
        "name": "Infrastructure Consolidator",
        "description": "Consolida Load Balancers, Cloud Run y Cloud Functions con mapeo de relaciones",
        "path": "consolidation/gcp_infrastructure_consolidator.py",
        "args": ["--project", "--view", "--output", "--debug", "--timezone"],
        "requirements": None,
        "group": "consolidation",
        "status": "ready"
    },
    "38": {
        "name": "Unified Infrastructure Dashboard",
        "description": "Dashboard ejecutivo unificado con alertas y recomendaciones automáticas",
        "path": "consolidation/gcp_unified_infrastructure_dashboard.py",
        "args": ["--project", "--interactive", "--debug", "--timezone"],
        "requirements": None,
        "group": "consolidation",
        "status": "ready"
    },
    # ══════════ SERVICE ACCOUNTS (40) ══════════
    "40": {
        "name": "Service Accounts Multi-Project Reporter",
        "description": "Extrae, analiza y reporta service accounts de múltiples proyectos GCP con análisis de roles, permisos temporales y días restantes",
        "path": "service-accounts/gcp_sa_multi_project_reporter.py",
        "args": ["-o"],
        "requirements": None,
        "group": "iam",
        "status": "ready",
        "additional_args": ["--config", "scm/config.json"]
    },
    # ══════════ EVENT TRACKER (41) ══════════
    "41": {
        "name": "Event Tracker - Rastreo de Eventos",
        "description": "Rastreo de eventos, caídas de servicio e interrupciones en Cloud Run y Kubernetes. Busca en Cloud Logging, Monitoring, Audit Logs, Kubernetes Events y Pod Logs. Genera reportes en JSON, CSV, HTML, Markdown con análisis de causa raíz",
        "path": "event-tracker/event_tracker.py",
        "args": ["--component-name", "--project-id", "--multi-project", "--hours", "--start-time", "--end-time", "--output-format", "--output-file"],
        "requirements": "event-tracker/requirements.txt",
        "group": "monitoring",
        "status": "ready"
    },
    # ══════════ DEPLOYMENTS (42) ══════════
    "42": {
        "name": "Deployments Off Analyzer",
        "description": "Analiza deployments no running en GKE con diagnóstico automático de causa raíz y recomendaciones",
        "path": "deployments_off/gcp_deployments_off_analyzer.py",
        "args": ["--project", "--cluster", "--namespace", "-o"],
        "requirements": "deployments_off/requirements.txt",
        "group": "kubernetes",
        "status": "ready"
    },
    # ══════════ PUB/SUB MONITOR (43) ══════════
    "43": {
        "name": "Pub/Sub Monitor - Multi-Proyecto",
        "description": "Monitoreo profesional de Google Cloud Pub/Sub con soporte multi-proyecto, alertas preventivas (25+ reglas) y dashboards ejecutivos. Soporta 12 proyectos GCP de CPL (cmanager, cs-csc, cs-wms, oms)",
        "path": "pubsub_monitor/run.py",
        "args": [],
        "interactive": True,
        "requirements": "pubsub_monitor/requirements.txt",
        "group": "monitoring",
        "status": "ready",
        "additional_args": ["--config", "scm/config.json"]
    },
    # ══════════ SYSTEM (A, Q) ══════════
    "_system_options": {
        "A": {
            "name": "Ejecutar Todos (Checkers)",
            "description": "Ejecuta todos los checkers con proyecto default y output JSON",
            "type": "auto_run",
            "exclude": ["1", "2", "26", "41"],
            "reason": "Excluye: Pod Connectivity (requiere deployment), Artifact Registry (requiere CSV), Shift-Left Dashboard (requiere sistema/proyectos), Event Tracker (requiere argumentos interactivos)"
        },
        "Q": {
            "name": "Salir",
            "description": "Salir del menú",
            "type": "exit"
        }
    }
}

# ═══════════════════════════════════════════════════════════════════════════════
# SEMÁFOROS Y ESTADOS
# ═══════════════════════════════════════════════════════════════════════════════
STATUS_INDICATORS = {
    "ready": ("🟢", "green", "Listo"),
    "warning": ("🟡", "yellow", "Advertencia"),
    "error": ("🔴", "red", "Error"),
    "running": ("🔵", "blue", "Ejecutando"),
    "exit": ("🚪", "white", "Salir"),
}

# Construir opciones de sistema dinámicamente
# Esto debe ocurrir después de definir TOOLS y todas las funciones necesarias
def _init_system_options():
    """Inicializa las opciones de sistema (A, Q) dinámicamente."""
    build_system_options()

# NOTA: _init_system_options() se llama al final del archivo después de definir todas las funciones

def clear_screen():
    """Limpia la pantalla (usa base_launcher si está disponible)."""
    if BASE_LAUNCHER_AVAILABLE:
        from base_launcher import clear_screen as _clear_screen
        _clear_screen()
    else:
        import os, platform
        if platform.system() == 'Windows':
            os.system('cls')
        else:
            os.system('clear')


def print_header_rich():
    """Imprime el encabezado del menú con Rich (versión moderna)."""
    clear_screen()
    
    # Título principal con panel
    title = Text()
    title.append("☁️  ", style="bold white")
    title.append("SRE Tools for GCP Cloud Platform", style="bold cyan")
    title.append("  ☁️", style="bold white")
    
    subtitle = Text()
    subtitle.append(f"v{__version__}", style="bold green")
    subtitle.append(" | ", style="dim")
    
    header_content = Align.center(title)
    
    panel = Panel(
        Align.center(
            Text.assemble(
                title,
                "\n",
                subtitle,
                Text(__description__, style="dim white")
            )
        ),
        box=DOUBLE_EDGE,
        border_style="cyan",
        padding=(1, 2),
        expand=False,
    )
    console.print(Align.left(panel))
    console.print()

def print_header_fallback():
    """Imprime el encabezado del menú (versión fallback sin Rich)."""
    clear_screen()
    print(f"{Colors.HEADER}{'='*60}")
    print(f"{'GCP TOOLS':^60}")
    print(f"v{__version__} | by {__author__}".center(60))
    print(f"{'='*60}{Colors.ENDC}\n")

def print_header():
    """Imprime el encabezado del menú."""
    if RICH_AVAILABLE and console:
        print_header_rich()
    else:
        print_header_fallback()

def get_status_indicator(status: str) -> tuple:
    """Obtiene el indicador de estado (emoji, color, texto)."""
    return STATUS_INDICATORS.get(status, ("⚪", "white", "Desconocido"))

def _menu_sort_key(key: str) -> tuple:
    """Ordena claves numéricamente."""
    if key.isdigit():
        return (0, int(key))
    return (1, key)


def get_auto_tools(exclude_list: List[str] = None) -> List[str]:
    """Genera lista de herramientas para auto_run dinámicamente."""
    if BASE_LAUNCHER_AVAILABLE:
        from base_launcher import get_auto_tools as _get_auto_tools
        return _get_auto_tools(
            tools=TOOLS,
            group_order=GROUP_ORDER,
            exclude_list=exclude_list
        )
    else:
        exclude_list = exclude_list or []
        auto_tools = []
        for group_key in GROUP_ORDER:
            group_tools = [
                key for key, tool in TOOLS.items()
                if (tool.get("group") == group_key and 
                    key not in ("Q", "A", "_system_options") and
                    key not in exclude_list)
            ]
            group_tools.sort(key=_menu_sort_key)
            auto_tools.extend(group_tools)
        return auto_tools


def build_system_options():
    """Construye las opciones de sistema dinámicamente."""
    if BASE_LAUNCHER_AVAILABLE:
        from base_launcher import build_system_options as _build_system_options
        _build_system_options(TOOLS, GROUP_ORDER)
    else:
        system_opts = TOOLS.get("_system_options", {})
        for key, opt_config in system_opts.items():
            if opt_config.get("type") in ("auto_run", "auto_run_json"):
                exclude = opt_config.get("exclude", [])
                auto_tools = get_auto_tools(exclude)
                TOOLS[key] = {
                    "name": opt_config["name"],
                    "description": opt_config["description"],
                    "auto_tools": auto_tools,
                    "group": "system",
                    "status": "ready"
                }
            else:
                TOOLS[key] = {
                    "name": opt_config["name"],
                    "description": opt_config["description"],
                    "group": "system",
                    "status": opt_config.get("type", "exit")
                }
        if "_system_options" in TOOLS:
            del TOOLS["_system_options"]


def get_menu_order(include_exit: bool = True) -> List[str]:
    """Retorna las claves del menú ordenadas por grupo y numéricamente dentro de cada grupo."""
    ordered: List[str] = []
    for group_key in GROUP_ORDER:
        group_keys = [
            key for key, tool in TOOLS.items()
            if tool.get("group", "system") == group_key and key not in ("Q", "A")
        ]
        group_keys.sort(key=_menu_sort_key)
        ordered.extend(group_keys)
    if "A" in TOOLS:
        ordered.append("A")
    if include_exit and "Q" in TOOLS:
        ordered.append("Q")
    return ordered

def print_menu_rich():
    """Muestra el menú principal con Rich (versión moderna con tabla)."""
    # Crear tabla principal
    table = Table(
        title="🛠️  Menú Principal",
        title_style="bold white",
        box=ROUNDED,
        header_style="bold cyan",
        border_style="blue",
        show_lines=False,
        pad_edge=True,
        expand=False,
    )
    
    # Definir columnas con anchos proporcionales
    table.add_column("#", justify="center", style="bold white", width=4)
    table.add_column("Grupo", justify="left", width=18)
    table.add_column("Herramienta", justify="left", style="white")
    table.add_column("Descripción", justify="left", style="dim", min_width=40)
    
    sorted_keys = get_menu_order()

    # Agregar filas
    for key in sorted_keys:
        tool = TOOLS[key]
        group_key = tool.get("group", "system")
        group_info = TOOL_GROUPS.get(group_key, TOOL_GROUPS["system"])
        # Formato del grupo con emoji y color
        group_text = f"{group_info['emoji']} {group_info['name']}"
        
        # Estilo especial para opciones de sistema
        if key == "Q":
            key_style = "bold yellow"
            name_style = "yellow"
        elif key == "A":
            key_style = "bold magenta"
            name_style = "magenta"
        else:
            key_style = "bold cyan"
            name_style = "white"
        
        table.add_row(
            f"[{key_style}]{key}[/{key_style}]",
            f"[{group_info['color']}]{group_text}[/{group_info['color']}]",
            f"[{name_style}]{tool['name']}[/{name_style}]",
            tool.get('description', '')
        )
    
    console.print(table)
    console.print()

def print_menu_fallback():
    """Muestra el menú principal (versión fallback sin Rich)."""
    print(f"{Colors.BOLD}Menú Principal:{Colors.ENDC}\n")
    # ... (rest of the code remains the same)
    for key in get_menu_order():
        tool = TOOLS[key]
        group_key = tool.get("group", "system")
        group_info = TOOL_GROUPS.get(group_key, {"emoji": "⚙️", "name": "Sistema"})
        status_emoji = get_status_indicator(tool.get("status", "ready"))[0]
        
        if key == "Q":
            print(f"  {Colors.WARNING}[{key}]{Colors.ENDC} {status_emoji} {tool['name']}")
        else:
            print(f"  {Colors.BLUE}[{key}]{Colors.ENDC} {status_emoji} [{group_info['name']}] {tool['name']} - {tool['description']}")
    print()

def print_menu():
    """Muestra el menú principal."""
    if RICH_AVAILABLE and console:
        print_menu_rich()
    else:
        print_menu_fallback()

def get_venv_python() -> Optional[str]:
    """
    Devuelve la ruta al ejecutable de python dentro del venv.
    Si no existe el venv, lo crea usando el HOST_PYTHON.
    

    Retorna:
        str con la ruta al python del venv, o None si falla.
    """
    # Determinar ruta del python dentro del venv dependiendo de la plataforma
    if platform.system() == "Windows":
        venv_python = VENV_DIR / "Scripts" / "python.exe"
    else:
        venv_python = VENV_DIR / "bin" / "python"

    # Si ya existe el ejecutable del venv, verificar que funcione
    # (un venv creado en Linux/WSL no funciona en Windows nativo y viceversa)
    if venv_python.exists():
        try:
            result = subprocess.run(
                [str(venv_python), "--version"],
                capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                return str(venv_python)
            else:
                print(f"{Colors.WARNING}Venv existente no es funcional, recreando...{Colors.ENDC}")
        except (subprocess.SubprocessError, OSError):
            print(f"{Colors.WARNING}Venv existente no es funcional (creado en otra plataforma?), recreando...{Colors.ENDC}")
        # Eliminar venv corrupto/incompatible y su caché de requirements
        try:
            import shutil
            shutil.rmtree(str(VENV_DIR), ignore_errors=True)
        except Exception:
            pass
        # Limpiar marker de requirements instalados (el venv nuevo no tiene paquetes)
        try:
            if INSTALLED_MARKER.exists():
                INSTALLED_MARKER.unlink()
        except Exception:
            pass

    # Si no existe o no funciona, creamos el venv
    print(f"{Colors.CYAN}Creando entorno virtual en {VENV_DIR}...{Colors.ENDC}")
    try:
        subprocess.check_call([HOST_PYTHON, "-m", "venv", str(VENV_DIR)])
    except subprocess.CalledProcessError as e:
        print(f"{Colors.FAIL}Error al crear el entorno virtual: {e}{Colors.ENDC}")
        return None

    # Verificar que el ejecutable se haya creado
    if not venv_python.exists():
        print(f"{Colors.FAIL}No se encontró el ejecutable de Python en el venv: {venv_python}{Colors.ENDC}")
        return None

    print(f"{Colors.GREEN}Entorno virtual creado correctamente.{Colors.ENDC}")
    return str(venv_python)

def get_installed_requirements() -> set:
    """Obtiene el conjunto de requirements ya instalados desde el archivo marker."""
    if not INSTALLED_MARKER.exists():
        return set()
    try:
        with open(INSTALLED_MARKER, "r", encoding="utf-8") as f:
            return set(line.strip() for line in f if line.strip())
    except Exception:
        return set()

def mark_requirements_installed(requirements_path: str):
    """Marca un archivo de requirements como instalado."""
    installed = get_installed_requirements()
    installed.add(requirements_path)
    try:
        INSTALLED_MARKER.parent.mkdir(parents=True, exist_ok=True)
        with open(INSTALLED_MARKER, "w", encoding="utf-8") as f:
            f.write("\n".join(sorted(installed)))
    except Exception:
        pass  # No es crítico si falla el marker

def verify_package_installed(python_exec: str, package_name: str) -> bool:
    """Verifica si un paquete está instalado en el venv."""
    try:
        result = subprocess.run(
            [python_exec, "-c", f"import {package_name}"],
            capture_output=True, text=True
        )
        return result.returncode == 0
    except Exception:
        return False

def install_requirements(requirements_path: str, python_exec: str, force: bool = False) -> bool:
    """Instala las dependencias necesarias usando el python del venv.
    
    Args:
        requirements_path: Ruta relativa al archivo requirements.txt
        python_exec: Ruta al ejecutable de Python del venv
        force: Si es True, reinstala aunque ya estén marcadas como instaladas
    """
    req_file = BASE_DIR / requirements_path
    if not req_file.exists():
        print(f"{Colors.WARNING}Advertencia: No se encontró {req_file}{Colors.ENDC}")
        return True
    
    # Verificar si ya están instaladas (usar caché)
    if not force and requirements_path in get_installed_requirements():
        # Verificar que los paquetes clave realmente estén instalados
        needs_reinstall = False
        if "reports-viewer" in requirements_path:
            if not verify_package_installed(python_exec, "plotly"):
                print(f"{Colors.WARNING}Plotly no encontrado, reinstalando...{Colors.ENDC}")
                needs_reinstall = True
        if "inventory" in requirements_path:
            if not verify_package_installed(python_exec, "rich"):
                print(f"{Colors.WARNING}Rich no encontrado, reinstalando...{Colors.ENDC}")
                needs_reinstall = True
        if not needs_reinstall:
            print(f"{Colors.GREEN}Dependencias de {requirements_path} ya instaladas (usando caché).{Colors.ENDC}")
            return True
        force = True
        
    print(f"\n{Colors.CYAN}Instalando dependencias de {req_file} en el venv...{Colors.ENDC}")
    try:
        # Mostrar salida para debug
        subprocess.check_call([python_exec, "-m", "pip", "install", "-r", str(req_file)])
        print(f"{Colors.GREEN}Dependencias instaladas correctamente.{Colors.ENDC}")
        mark_requirements_installed(requirements_path)
        return True
    except subprocess.CalledProcessError as e:
        print(f"{Colors.FAIL}Error al instalar dependencias: {e}{Colors.ENDC}")
        return False

def get_project_id() -> Optional[str]:
    """Solicita al usuario el ID del proyecto GCP con valor por defecto.
    Soporta múltiples proyectos separados por comas."""
    print(f"\n{Colors.BOLD}Proyecto(s) GCP (separados por comas) [{Colors.CYAN}{DEFAULT_PROJECT_ID}{Colors.ENDC}{Colors.BOLD}]:{Colors.ENDC} ", end="")
    project_id = input().strip()
    if not project_id:
        project_id = DEFAULT_PROJECT_ID
        print(f"{Colors.GREEN}Usando proyecto: {project_id}{Colors.ENDC}")
    else:
        projects = [p.strip() for p in project_id.split(',')]
        print(f"{Colors.GREEN}Usando proyectos: {', '.join(projects)}{Colors.ENDC}")
    return project_id

_PLATFORM = "GCP"


def _global_config() -> dict:
    """Sección 'global' de scm/config.json. {} si no existe o falla."""
    try:
        cfg_path = BASE_DIR.parent / "config.json"
        if cfg_path.exists():
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            section = cfg.get("global")
            return section if isinstance(section, dict) else {}
    except Exception:
        pass
    return {}


def _resolve_output_dir() -> Path:
    """DEVSECOPS_OUTPUT_DIR > scm/config.json global.output_dir > scm/outcome."""
    env_dir = os.environ.get("DEVSECOPS_OUTPUT_DIR")
    if env_dir:
        return Path(env_dir)
    p = Path(_global_config().get("output_dir") or "outcome")
    return p if p.is_absolute() else (BASE_DIR.parent / p).resolve()


def log_command(cmd: List[str], status: str = "EXEC") -> None:
    """Registra el comando en el log global si log_commands está activo."""
    if os.environ.get("DEVSECOPS_LOG_COMMANDS") != "1" and not _global_config().get("log_commands"):
        return
    log_dir = _resolve_output_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.datetime.now().strftime("%Y%m%d")
    log_file = log_dir / f"commands_{today}.log"
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cmd_str = " ".join(str(c) for c in cmd)
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(f"[{ts}] [{_PLATFORM}] [{status}] {cmd_str}\n")


def _child_env() -> dict:
    """Construye el entorno para subprocess de herramientas."""
    import os as _os
    import shutil as _shutil

    env = _os.environ.copy()
    env["FORCE_COLOR"] = "1"
    env["ANSI_COLORS_ENABLED"] = "1"
    # UTF-8 en el hijo: evita UnicodeEncodeError (cp1252) con emojis/spinners
    # si alguna vez el venv es Windows-nativo en vez de WSL.
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")

    # Pasar dimensiones del terminal para que Rich del subprocess use ancho correcto
    try:
        term_width = _shutil.get_terminal_size((120, 40)).columns
        env["COLUMNS"] = str(term_width)
    except Exception:
        env["COLUMNS"] = "120"

    # Config global: propagar flags a herramientas que corren como subprocess.
    # main.py ya las inyecta; esto cubre la ejecución standalone del launcher.
    _g = _global_config()
    env.setdefault("DEVSECOPS_OUTPUT_DIR", str(_resolve_output_dir()))
    if _g.get("log_commands"):
        env.setdefault("DEVSECOPS_LOG_COMMANDS", "1")
    if _g.get("debug"):
        env.setdefault("DEVSECOPS_DEBUG", "1")
    if _g.get("verbose"):
        env.setdefault("DEVSECOPS_VERBOSE", "1")

    # Si el launcher corre en un TTY real, avisar al hijo con TTY_COMPATIBLE
    # (Rich lo honra en Console.is_terminal) para que emita secuencias ANSI de
    # animación; el relay las pasa intactas al terminal. Sin TTY
    # (CI / redirect a archivo) se fuerza 0 → salida estática limpia.
    env["TTY_COMPATIBLE"] = "1" if sys.stdout.isatty() else "0"
    return env


def _run_interactive(cmd: List[str]):
    """Ejecuta una herramienta interactiva con stdio heredado.

    A diferencia de _run_with_spinner (que captura stdout y da
    stdin=DEVNULL), aquí el hijo hereda la consola real para poder
    mostrar menús y leer input del usuario (p.ej. Pub/Sub Monitor).
    Aplica a herramientas con "interactive": true en TOOLS.

    Lanza subprocess.CalledProcessError si el proceso termina con codigo != 0.
    """
    result = subprocess.call(cmd, env=_child_env())
    if result != 0:
        raise subprocess.CalledProcessError(result, cmd)


def _run_with_spinner(cmd: List[str]):
    """Ejecuta un comando retransmitiendo su salida en tiempo real.

    Lee en chunks binarios (no por lineas): los frames ANSI que el hijo
    redibuja con \\r (Rich Live/Progress) no terminan en \\n, por lo que una
    lectura por lineas los retendria hasta el EOF y la salida pareceria
    colgada. Mientras no llega output muestra un spinner animado (TTY)
    o un mensaje estatico (pipe/CI).

    Lanza subprocess.CalledProcessError si el proceso termina con codigo != 0.
    """
    import codecs
    import itertools
    import os as _os
    import threading

    env = _child_env()

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        bufsize=0,
        env=env,
    )

    loading_msg = f"{Colors.CYAN}⏳ Cargando herramienta...{Colors.ENDC}"
    clear_line = "\r" + " " * 45 + "\r"
    first_output = threading.Event()
    io_lock = threading.Lock()

    def _emit(s: str):
        with io_lock:
            sys.stdout.write(s)
            sys.stdout.flush()

    def _spin():
        frames = itertools.cycle("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏")
        while not first_output.is_set():
            _emit(f"\r{Colors.CYAN}{next(frames)} Cargando herramienta...{Colors.ENDC}")
            first_output.wait(0.1)

    is_tty = sys.stdout.isatty()
    if is_tty:
        spinner = threading.Thread(target=_spin, daemon=True)
        spinner.start()
    else:
        _emit(loading_msg)

    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    read_chunk = getattr(proc.stdout, "read1", proc.stdout.read)
    out_parts = []
    while True:
        chunk = read_chunk(4096)
        if not chunk:
            break
        text = decoder.decode(chunk) if isinstance(chunk, bytes) else chunk
        if not first_output.is_set():
            first_output.set()
            _emit(clear_line)
        _emit(text)
        out_parts.append(text)

    first_output.set()
    if is_tty:
        spinner.join(timeout=0.3)
    if not out_parts:
        _emit(clear_line)

    proc.wait()
    if proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd, "".join(out_parts))


def run_tool(tool_key: str):
    """Ejecuta la herramienta seleccionada."""
    if tool_key not in TOOLS:
        print(f"{Colors.FAIL}Opción no válida.{Colors.ENDC}")
        return
    
    tool = TOOLS[tool_key]
    
    if tool_key == "Q":  # Salir
        print(f"\n{Colors.GREEN}Saliendo...{Colors.ENDC}")
        sys.exit(0)
    
    print(f"\n{Colors.HEADER}=== {tool['name']} ==={Colors.ENDC}")
    print(f"{tool['description']}\n")

    # Asegurarnos de tener el venv listo y obtener el python del venv
    venv_python = get_venv_python()
    if not venv_python:
        print(f"{Colors.FAIL}No se pudo preparar el entorno virtual. Abortando herramienta.{Colors.ENDC}")
        input("\nPresione Enter para continuar...")
        return
    
    # Instalar dependencias si es necesario (siempre dentro del venv)
    if tool.get("requirements"):
        if not install_requirements(tool["requirements"], venv_python):
            print(f"{Colors.FAIL}No se pudieron instalar las dependencias necesarias.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
    
    # Construir el comando para ejecutar el script usando el python del venv
    script_path = BASE_DIR / tool["path"]
    
    # Validar que el script exista
    if not script_path.exists():
        print(f"{Colors.FAIL}Error: No se encontró el script {script_path}{Colors.ENDC}")
        input("\nPresione Enter para continuar...")
        return

    # Detectar si es script shell (.sh) o Python
    is_shell_script = str(script_path).endswith('.sh')
    if is_shell_script:
        # Validar que no estemos en Windows (scripts shell requieren Linux/WSL/Git Bash)
        if platform.system() == "Windows":
            print(f"\n{Colors.FAIL}{'='*60}{Colors.ENDC}")
            print(f"{Colors.FAIL}  ⚠️  HERRAMIENTA NO COMPATIBLE CON WINDOWS{Colors.ENDC}")
            print(f"{Colors.FAIL}{'='*60}{Colors.ENDC}")
            print(f"\n{Colors.WARNING}La herramienta '{tool['name']}' es un script shell (.sh){Colors.ENDC}")
            print(f"{Colors.WARNING}y solo puede ejecutarse en sistemas Linux/Unix.{Colors.ENDC}")
            print(f"\n{Colors.CYAN}Opciones para usar esta herramienta:{Colors.ENDC}")
            print(f"  1. Ejecutar este launcher en {Colors.BOLD}WSL (Windows Subsystem for Linux){Colors.ENDC}")
            print(f"  2. Usar {Colors.BOLD}Git Bash{Colors.ENDC} si está disponible")
            print(f"  3. Ejecutar desde una máquina Linux nativa")
            print(f"\n{Colors.FAIL}Abortando ejecución.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        # Para scripts shell, usar sh directamente (no requiere venv)
        cmd = ["sh", str(script_path)]
    else:
        # Para scripts Python, usar el Python del venv
        cmd = [venv_python, str(script_path)]
    
    # Añadir argumentos necesarios
    args = []
    tool_args = tool.get("args", [])

    project_list = None
    if "--project" in tool_args or "--project-id" in tool_args or "--multi-project" in tool_args:
        script_stem = os.path.splitext(os.path.basename(tool.get("path", "")))[0]
        supports_multi = script_stem in MULTI_PROJECT_SCRIPTS
        multi_capable = supports_multi or "--multi-project" in tool_args

        print(f"\n{Colors.BOLD}Proyecto(s) GCP (separados por comas) [{Colors.CYAN}{DEFAULT_PROJECT_ID}{Colors.ENDC}{Colors.BOLD}]:{Colors.ENDC} ", end="")
        if multi_capable:
            teams = get_cloud_run_projects_by_team()
            print(f"\n{Colors.DIM}Equipos disponibles:{Colors.ENDC}")
            for team, projs in teams.items():
                print(f"{Colors.DIM}  {team.upper()}: {', '.join(projs)}{Colors.ENDC}")
            print(f"{Colors.DIM}  También puede ingresar un equipo (ej. CSC, WMS), un ambiente (dev, qa, stag) o ALL (todos){Colors.ENDC}")
            print(f"{Colors.BOLD}→ {Colors.ENDC}", end="")
        project_input = input().strip()
        if not project_input:
            project_list = [DEFAULT_PROJECT_ID]
            print(f"{Colors.GREEN}Usando proyecto: {DEFAULT_PROJECT_ID}{Colors.ENDC}")
        else:
            project_tokens = [p.strip() for p in project_input.split(',') if p.strip()]
            project_list = resolve_cloud_run_projects(project_input) if multi_capable else project_tokens
            if len(project_list) > 1 and len(project_tokens) == 1:
                alias = project_tokens[0].upper()
                if alias == "ALL":
                    label = "todos los equipos"
                elif project_tokens[0].lower() in _ENV_NORM:
                    label = f"ambiente {_ENV_NORM[project_tokens[0].lower()]}"
                else:
                    label = f"equipo {alias}"
                print(f"{Colors.GREEN}✅ Seleccionado {label}: {len(project_list)} proyecto(s){Colors.ENDC}")
            if len(project_list) == 1:
                print(f"{Colors.GREEN}Usando proyecto: {project_list[0]}{Colors.ENDC}")
            else:
                print(f"{Colors.GREEN}Usando {len(project_list)} proyectos: {', '.join(project_list)}{Colors.ENDC}")
        # Si hay multiples proyectos y la tool soporta --multi-project, usarlo
        project_flag = "--project-id" if "--project-id" in tool_args else "--project"
        if len(project_list) > 1 and "--multi-project" in tool_args:
            args.extend(["--multi-project", ','.join(project_list)])
        elif len(project_list) > 1 and supports_multi:
            args.extend([project_flag, ','.join(project_list)])
        else:
            args.extend([project_flag, project_list[0]])

    if "--cluster" in tool_args:
        tool_path = tool.get("path", "")
        cluster_required = any(x in tool_path for x in [
            "ip_addresses_checker", "deploy_dependency_checker",
            "deployment_validator", "deployments_off_analyzer"
        ])
        if cluster_required:
            print(f"\n{Colors.BOLD}Ingrese el nombre del cluster (obligatorio):{Colors.ENDC} ", end="")
            cluster = input().strip()
            if not cluster:
                print(f"{Colors.FAIL}El cluster es obligatorio para esta herramienta.{Colors.ENDC}")
                input("\nPresione Enter para continuar...")
                return
            print(f"{Colors.GREEN}Usando cluster: {cluster}{Colors.ENDC}")
            args.extend(["--cluster", cluster])
        else:
            print(f"\n{Colors.BOLD}Ingrese el nombre del cluster [{Colors.CYAN}TODOS{Colors.ENDC}{Colors.BOLD}] (vacio = todos):{Colors.ENDC} ", end="")
            cluster = input().strip()
            if cluster:
                print(f"{Colors.GREEN}Usando cluster: {cluster}{Colors.ENDC}")
                args.extend(["--cluster", cluster])
            else:
                print(f"{Colors.GREEN}Usando todos los clusters del proyecto{Colors.ENDC}")

    if "--region" in tool_args:
        print(f"\n{Colors.BOLD}Ingrese la región del cluster [us-central1]:{Colors.ENDC} ", end="")
        region = input().strip()
        if not region:
            region = "us-central1"
            print(f"{Colors.GREEN}Usando región: {region}{Colors.ENDC}")
        args.extend(["--region", region])

    # Manejo específico para Event Tracker (--component-name, --hours/--start-time/--end-time)
    if "--component-name" in tool_args:
        print(f"\n{Colors.BOLD}Nombre del componente a rastrear (servicio Cloud Run / pod / recurso):{Colors.ENDC} ", end="")
        component_name = input().strip()
        if not component_name:
            print(f"{Colors.FAIL}Se requiere el nombre del componente.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        args.extend(["--component-name", component_name])

    if "--hours" in tool_args:
        print(f"\n{Colors.BOLD}Ventana de análisis — últimas N horas [24] (o 'rango' para fechas ISO):{Colors.ENDC} ", end="")
        hours_input = input().strip().lower()
        if hours_input in ("rango", "range", "r"):
            start_in = input(f"{Colors.BOLD}Hora inicio (ISO 8601, ej 2026-10-03T00:00:00Z):{Colors.ENDC} ").strip()
            end_in = input(f"{Colors.BOLD}Hora fin (ISO 8601, ej 2026-10-04T00:00:00Z):{Colors.ENDC} ").strip()
            if not start_in or not end_in:
                print(f"{Colors.FAIL}Se requieren hora de inicio y fin.{Colors.ENDC}")
                input("\nPresione Enter para continuar...")
                return
            args.extend(["--start-time", start_in, "--end-time", end_in])
        else:
            hours_val = 24
            if hours_input:
                try:
                    hours_val = int(hours_input)
                    if hours_val <= 0:
                        raise ValueError
                except ValueError:
                    print(f"{Colors.GREEN}Valor inválido, usando: 24{Colors.ENDC}")
                    hours_val = 24
            args.extend(["--hours", str(hours_val)])
            print(f"{Colors.GREEN}Analizando últimas {hours_val} horas{Colors.ENDC}")

    if "--output-format" in tool_args:
        print(f"\n{Colors.BOLD}Formato del reporte (json/csv/html/markdown) [html]:{Colors.ENDC} ", end="")
        out_fmt = input().strip().lower()
        if out_fmt not in ["json", "csv", "html", "markdown"]:
            if out_fmt:
                print(f"{Colors.GREEN}Formato inválido, usando: html{Colors.ENDC}")
            out_fmt = "html"
        args.extend(["--output-format", out_fmt])

    # Manejo específico para Cloud Run VPC IP Diagnostic (--projects, --host-project, --host-projects)
    if "--projects" in tool_args:
        print(f"\n{Colors.CYAN}{'='*70}{Colors.ENDC}")
        print(f"{Colors.BOLD}📦 PROYECTOS DE SERVICIOS (Service Projects){Colors.ENDC}")
        print(f"{Colors.CYAN}   Donde están desplegados los servicios Cloud Run{Colors.ENDC}")
        print(f"{Colors.CYAN}{'='*70}{Colors.ENDC}")

        teams = get_cloud_run_projects_by_team()
        print(f"{Colors.BOLD}Ingrese proyectos GCP (dev,qa,stg,prod separados por comas), un equipo o ALL:{Colors.ENDC}")
        print(f"{Colors.DIM}Equipos disponibles:{Colors.ENDC}")
        for team, projs in teams.items():
            print(f"{Colors.DIM}  {team.upper()}: {', '.join(projs)}{Colors.ENDC}")
        print(f"{Colors.DIM}Ejemplos combinados:{Colors.ENDC}")
        print(f"{Colors.DIM}  1 ambiente: cpl-cs-wms-prod (o solo prod){Colors.ENDC}")
        print(f"{Colors.DIM}  3 ambientes (CSC): cpl-cs-csc-dev-16112023,cpl-cs-csc-qa-16112023,cpl-cs-csc-stag-11042025{Colors.ENDC}")
        print(f"{Colors.DIM}  También puede ingresar un equipo (ej. CSC, WMS), un ambiente (dev, qa, stag) o ALL (todos){Colors.ENDC}")
        print(f"{Colors.BOLD}→ {Colors.ENDC}", end="")
        projects_input = input().strip()
        if not projects_input:
            print(f"{Colors.FAIL}Se requiere al menos 1 proyecto o un equipo válido.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return

        project_tokens = [p.strip() for p in projects_input.split(',') if p.strip()]
        # Un alias de equipo (o ALL) selecciona automáticamente sus proyectos.
        projects_list = resolve_cloud_run_projects(projects_input)
        if projects_list != project_tokens:
            alias = project_tokens[0].upper()
            if alias == "ALL":
                label = "todos los equipos"
            elif project_tokens[0].lower() in _ENV_NORM:
                label = f"ambiente {_ENV_NORM[project_tokens[0].lower()]}"
            else:
                label = f"equipo {alias}"
            print(f"{Colors.GREEN}✅ Seleccionado {label}: {len(projects_list)} proyecto(s){Colors.ENDC}")

        max_projects = sum(len(projs) for projs in teams.values())
        if len(projects_list) < 1 or len(projects_list) > max_projects:
            print(f"{Colors.FAIL}Se esperan entre 1 y {max_projects} proyectos. Recibidos: {len(projects_list)}{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        env_names = cloud_run_env_names(projects_list)
        proj_display = ", ".join([f"{env_names[i]}={projects_list[i]}" for i in range(len(projects_list))])
        print(f"{Colors.GREEN}✅ Service Projects: {proj_display}{Colors.ENDC}")
        args.extend(["--projects", ','.join(projects_list)])

    if "--host-project" in tool_args and "--host-projects" in tool_args:
        print(f"\n{Colors.CYAN}{'='*70}{Colors.ENDC}")
        print(f"{Colors.BOLD}🌐 PROYECTO HOST (Shared VPC Host Project){Colors.ENDC}")
        print(f"{Colors.CYAN}   Donde viven los VPC Connectors, Subnets y Firewall rules{Colors.ENDC}")
        print(f"{Colors.CYAN}{'='*70}{Colors.ENDC}")

        # Ofrecer auto-detección si el script lo soporta
        if "--auto-detect-host" in tool_args:
            print(f"{Colors.BOLD}¿Auto-detectar Host Project(s) consultando Shared VPC API? (s/n) [s]:{Colors.ENDC} ", end="")
            auto_detect = input().strip().lower()
            if auto_detect != "n":
                args.append("--auto-detect-host")
                print(f"{Colors.GREEN}✅ Auto-detección activada - el script consultará la Shared VPC de cada service project{Colors.ENDC}")
            else:
                # Preguntar manualmente
                num_envs = len(projects_list)
                print(f"{Colors.BOLD}¿Usar un solo Host Project (Shared VPC) para todos los {num_envs} ambiente(s)? (s/n) [s]:{Colors.ENDC} ", end="")
                single_host = input().strip().lower()
                if single_host != "n":
                    print(f"{Colors.BOLD}Ingrese el Host Project ID (Shared VPC host):{Colors.ENDC}")
                    print(f"{Colors.DIM}Ejemplo: cpl-corp-host-prod{Colors.ENDC}")
                    print(f"{Colors.BOLD}→ {Colors.ENDC}", end="")
                    host_project = input().strip()
                    if not host_project:
                        print(f"{Colors.FAIL}Se requiere el Host Project ID.{Colors.ENDC}")
                        input("\nPresione Enter para continuar...")
                        return
                    print(f"{Colors.GREEN}✅ Host Project único: {host_project} (para {', '.join(env_names)}){Colors.ENDC}")
                    args.extend(["--host-project", host_project])
                else:
                    print(f"{Colors.BOLD}Ingrese {num_envs} Host Project(s) (uno por ambiente, separados por comas):{Colors.ENDC}")
                    print(f"{Colors.DIM}Ejemplo para {num_envs} ambiente(s): {','.join([f'cpl-corp-host-{e}' for e in env_names])}{Colors.ENDC}")
                    print(f"{Colors.BOLD}→ {Colors.ENDC}", end="")
                    host_projects_input = input().strip()
                    if not host_projects_input:
                        print(f"{Colors.FAIL}Se requieren {num_envs} host project(s).{Colors.ENDC}")
                        input("\nPresione Enter para continuar...")
                        return
                    host_projects_list = [p.strip() for p in host_projects_input.split(',') if p.strip()]
                    if len(host_projects_list) != num_envs:
                        print(f"{Colors.FAIL}Se esperan exactamente {num_envs} host project(s). Recibidos: {len(host_projects_list)}{Colors.ENDC}")
                        input("\nPresione Enter para continuar...")
                        return
                    host_display = ", ".join([f"{env_names[i]}={host_projects_list[i]}" for i in range(num_envs)])
                    print(f"{Colors.GREEN}✅ Host Projects: {host_display}{Colors.ENDC}")
                    args.extend(["--host-projects", ','.join(host_projects_list)])
        else:
            # Sin auto-detect, preguntar manualmente
            num_envs = len(projects_list)
            print(f"{Colors.BOLD}¿Usar un solo Host Project (Shared VPC) para todos los {num_envs} ambiente(s)? (s/n) [s]:{Colors.ENDC} ", end="")
            single_host = input().strip().lower()
            if single_host != "n":
                print(f"{Colors.BOLD}Ingrese el Host Project ID (Shared VPC host):{Colors.ENDC}")
                print(f"{Colors.DIM}Ejemplo: cpl-corp-host-prod{Colors.ENDC}")
                print(f"{Colors.BOLD}→ {Colors.ENDC}", end="")
                host_project = input().strip()
                if not host_project:
                    print(f"{Colors.FAIL}Se requiere el Host Project ID.{Colors.ENDC}")
                    input("\nPresione Enter para continuar...")
                    return
                print(f"{Colors.GREEN}✅ Host Project único: {host_project} (para {', '.join(env_names)}){Colors.ENDC}")
                args.extend(["--host-project", host_project])
            else:
                print(f"{Colors.BOLD}Ingrese {num_envs} Host Project(s) (uno por ambiente, separados por comas):{Colors.ENDC}")
                print(f"{Colors.DIM}Ejemplo para {num_envs} ambiente(s): {','.join([f'cpl-corp-host-{e}' for e in env_names])}{Colors.ENDC}")
                print(f"{Colors.BOLD}→ {Colors.ENDC}", end="")
                host_projects_input = input().strip()
                if not host_projects_input:
                    print(f"{Colors.FAIL}Se requieren {num_envs} host project(s).{Colors.ENDC}")
                    input("\nPresione Enter para continuar...")
                    return
                host_projects_list = [p.strip() for p in host_projects_input.split(',') if p.strip()]
                if len(host_projects_list) != num_envs:
                    print(f"{Colors.FAIL}Se esperan exactamente {num_envs} host project(s). Recibidos: {len(host_projects_list)}{Colors.ENDC}")
                    input("\nPresione Enter para continuar...")
                    return
                host_display = ", ".join([f"{env_names[i]}={host_projects_list[i]}" for i in range(num_envs)])
                print(f"{Colors.GREEN}✅ Host Projects: {host_display}{Colors.ENDC}")
                args.extend(["--host-projects", ','.join(host_projects_list)])

    # Argumentos opcionales para Cloud Run VPC IP Diagnostic
    if "--debug" in tool_args:
        print(f"\n{Colors.BOLD}¿Modo debug? (s/n) [n]:{Colors.ENDC} ", end="")
        debug_choice = input().strip().lower()
        if debug_choice == "s":
            args.append("--debug")
            print(f"{Colors.GREEN}Modo debug activado{Colors.ENDC}")

    if "--parallel" in tool_args:
        print(f"\n{Colors.BOLD}¿Ejecución paralela? (s/n) [s]:{Colors.ENDC} ", end="")
        parallel_choice = input().strip().lower()
        if parallel_choice == "n":
            # El script usa --no-parallel para desactivar
            pass  # No agregar nada, default es parallel
        else:
            print(f"{Colors.GREEN}Ejecución paralela activada (default){Colors.ENDC}")

    if "--max-workers" in tool_args:
        print(f"\n{Colors.BOLD}Max workers paralelos [4]:{Colors.ENDC} ", end="")
        max_workers = input().strip()
        if max_workers:
            try:
                mw = int(max_workers)
                if mw > 0:
                    args.extend(["--max-workers", str(mw)])
                    print(f"{Colors.GREEN}Max workers: {mw}{Colors.ENDC}")
                else:
                    print(f"{Colors.GREEN}Usando default: 4{Colors.ENDC}")
            except ValueError:
                print(f"{Colors.GREEN}Usando default: 4{Colors.ENDC}")

    if "--timezone" in tool_args:
        print(f"\n{Colors.BOLD}Timezone [America/Mazatlan]:{Colors.ENDC} ", end="")
        tz = input().strip()
        if tz:
            args.extend(["--timezone", tz])
            print(f"{Colors.GREEN}Timezone: {tz}{Colors.ENDC}")
        else:
            print(f"{Colors.GREEN}Usando default: America/Mazatlan{Colors.ENDC}")

    if "--project1" in tool_args:
        print(f"\n{Colors.BOLD}Proyecto GCP 1 - referencia [{Colors.CYAN}{DEFAULT_PROJECT_ID}{Colors.ENDC}{Colors.BOLD}]:{Colors.ENDC} ", end="")
        project1 = input().strip()
        if not project1:
            project1 = DEFAULT_PROJECT_ID
            print(f"{Colors.GREEN}Usando proyecto 1: {project1}{Colors.ENDC}")
        args.extend(["--project1", project1])

    if "--project2" in tool_args:
        print(f"\n{Colors.BOLD}Proyecto GCP 2 - a comparar:{Colors.ENDC} ", end="")
        project2 = input().strip()
        if not project2:
            print(f"{Colors.FAIL}Se requiere el ID del segundo proyecto GCP.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        args.extend(["--project2", project2])

    if "--deployment" in tool_args:
        print(f"\n{Colors.BOLD}Ingrese el nombre del deployment [{Colors.CYAN}{DEFAULT_DEPLOYMENT}{Colors.ENDC}{Colors.BOLD}]:{Colors.ENDC} ", end="")
        deployment = input().strip()
        if not deployment:
            deployment = DEFAULT_DEPLOYMENT
            print(f"{Colors.GREEN}Usando deployment: {deployment}{Colors.ENDC}")
        args.extend(["--deployment", deployment])
    
    if "--sql-instance" in tool_args:
        print(f"\n{Colors.BOLD}Ingrese el nombre de la instancia Cloud SQL:{Colors.ENDC} ", end="")
        sql_instance = input().strip()
        if not sql_instance:
            print(f"{Colors.FAIL}Se requiere el nombre de la instancia SQL.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        args.extend(["--sql-instance", sql_instance])
    
    if "--csv-file" in tool_args:
        print(f"\n{Colors.BOLD}Ingrese la ruta al archivo CSV:{Colors.ENDC} ", end="")
        csv_file = input().strip()
        if not csv_file:
            print(f"{Colors.FAIL}Se requiere la ruta al archivo CSV.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        args.append(csv_file)  # Este script usa argumento posicional
    
    if "--namespace" in tool_args:
        print(f"\n{Colors.BOLD}Ingrese el namespace (vacío para todos):{Colors.ENDC} ", end="")
        namespace = input().strip()
        if namespace:
            args.extend(["--namespace", namespace])

    if "--host" in tool_args:
        print(f"\n{Colors.BOLD}Ingrese el host a validar (ej: api.ejemplo.com):{Colors.ENDC} ", end="")
        host = input().strip()
        if not host:
            print(f"{Colors.FAIL}Se requiere el host para validar el certificado.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
            return
        args.append(host)  # Script shell usa argumento posicional para host

    if "--port" in tool_args:
        print(f"\n{Colors.BOLD}Ingrese el puerto [443]:{Colors.ENDC} ", end="")
        port = input().strip()
        if not port:
            port = "443"
            print(f"{Colors.GREEN}Usando puerto: {port}{Colors.ENDC}")
        else:
            print(f"{Colors.GREEN}Usando puerto: {port}{Colors.ENDC}")
        args.append(port)  # Script shell usa argumento posicional para puerto

    if "--validate" in tool_args:
        print(f"\n{Colors.BOLD}Validaciones a ejecutar (all/configmaps/secrets/connectivity) [all]:{Colors.ENDC} ", end="")
        validate_choice = input().strip().lower()
        if validate_choice in ["configmaps", "secrets", "connectivity"]:
            args.extend(["--validate", validate_choice])
        else:
            if validate_choice not in ("", "all"):
                print(f"{Colors.GREEN}Opción inválida, usando: all{Colors.ENDC}")

    if "--probe-mode" in tool_args:
        print(f"\n{Colors.BOLD}Seleccione modo de validación (pod/local) [pod]:{Colors.ENDC} ", end="")
        probe_mode = input().strip().lower()
        if probe_mode not in ["pod", "local"]:
            probe_mode = "pod"
            print(f"{Colors.GREEN}Usando modo: {probe_mode}{Colors.ENDC}")
        args.extend(["--probe-mode", probe_mode])

    if "--probe-image" in tool_args:
        print(f"\n{Colors.BOLD}Imagen del pod temporal [jrecord/nettools:latest]:{Colors.ENDC} ", end="")
        probe_image = input().strip()
        if not probe_image:
            probe_image = "jrecord/nettools:latest"
            print(f"{Colors.GREEN}Usando imagen: {probe_image}{Colors.ENDC}")
        args.extend(["--probe-image", probe_image])

    if "--timeout" in tool_args:
        print(f"\n{Colors.BOLD}Timeout por validación (segundos) [5]:{Colors.ENDC} ", end="")
        timeout_input = input().strip()
        try:
            timeout_val = int(timeout_input) if timeout_input else 5
            if timeout_val <= 0:
                raise ValueError
        except ValueError:
            timeout_val = 5
            print(f"{Colors.GREEN}Usando timeout: {timeout_val}{Colors.ENDC}")
        args.extend(["--timeout", str(timeout_val)])

    if "--db-probe" in tool_args:
        print(f"\n{Colors.BOLD}¿Activar DB Probe nivel 2 (verificación protocolo nativo del motor)? (s/n) [s]:{Colors.ENDC} ", end="")
        db_probe_choice = input().strip().lower()
        if db_probe_choice != "n":  # default s
            args.append("--db-probe")
            print(f"{Colors.GREEN}DB Probe activado: se verificará protocolo PostgreSQL/MySQL/Redis tras TCP OK.{Colors.ENDC}")
        else:
            print("DB Probe desactivado.")

    if "--view" in tool_args:
        # Determinar opciones de vista según la herramienta
        if "cloud-run" in tool.get("path", ""):
            view_options = "all/services/revisions/security/jobs/networking"
            valid_views = ["all", "services", "revisions", "security", "jobs", "networking"]
        elif "load-balancer" in tool.get("path", ""):
            view_options = "all/forwarding/backends/urlmaps/healthchecks/ssl/security/cdn"
            valid_views = ["all", "forwarding", "backends", "urlmaps", "healthchecks", "ssl", "security", "cdn"]
        elif "cloud-armor" in tool.get("path", ""):
            view_options = "all/policies/rules/backends/gaps"
            valid_views = ["all", "policies", "rules", "backends", "gaps"]
        elif "gateway-services" in tool.get("path", ""):
            view_options = "all/gateways/routes/services/policies/duplicates"
            valid_views = ["all", "gateways", "routes", "services", "policies", "duplicates"]
        else:
            view_options = "all/gateways/routes/services/policies"
            valid_views = ["all", "gateways", "routes", "services", "policies"]
        
        print(f"\n{Colors.BOLD}Seleccione vista ({view_options}) [all]:{Colors.ENDC} ", end="")
        view = input().strip().lower()
        if view and view in valid_views:
            args.extend(["--view", view])
    
    if "--audit" in tool_args:
        print(f"\n{Colors.BOLD}¿Ejecutar auditoría completa de seguridad? (s/n) [s]:{Colors.ENDC} ", end="")
        run_audit = input().strip().lower()
        if run_audit != "n":
            args.append("--audit")
    
    if "--severity" in tool_args:
        print(f"\n{Colors.BOLD}Filtrar hallazgos por severidad (all/critical/warning/info) [all]:{Colors.ENDC} ", end="")
        severity = input().strip().lower()
        if severity and severity in ["all", "critical", "warning", "info"]:
            args.extend(["--severity", severity])
    
    if "--compare" in tool_args:
        print(f"\n{Colors.BOLD}Comparar con otro proyecto (vacío para omitir):{Colors.ENDC} ", end="")
        compare_project = input().strip()
        if compare_project:
            args.extend(["--compare", compare_project])

    if "--instance" in tool_args:
        print(f"\n{Colors.BOLD}Filtrar por nombre de instancia (vacío para todas):{Colors.ENDC} ", end="")
        instance_filter = input().strip()
        if instance_filter:
            args.extend(["--instance", instance_filter])

    if "--all" in tool_args:
        print(f"\n{Colors.BOLD}¿Mostrar comparación de todos los atributos? (s/n) [n]:{Colors.ENDC} ", end="")
        show_all = input().strip().lower()
        if show_all == "s":
            args.append("--all")

    # Shift-Left opt-in (gcp_monitor): salud de pods, eventos K8s, errores
    # Cloud Logging, eficiencia vs requests y recomendaciones del catálogo.
    if "--shift-left" in tool_args:
        print(f"\n{Colors.BOLD}¿Incluir análisis Shift-Left? (pods, eventos K8s, errores Cloud Logging) (s/n) [n]:{Colors.ENDC} ", end="")
        sl_choice = input().strip().lower()
        if sl_choice == "s":
            args.append("--shift-left")
            print(f"{Colors.BOLD}Ventana de errores de Cloud Logging — últimas N horas [6]:{Colors.ENDC} ", end="")
            sl_hours = input().strip()
            if sl_hours:
                try:
                    sl_hv = int(sl_hours)
                    if sl_hv <= 0:
                        raise ValueError
                    args.extend(["--shift-left-hours", str(sl_hv)])
                    print(f"{Colors.GREEN}Ventana: {sl_hv} horas{Colors.ENDC}")
                except ValueError:
                    print(f"{Colors.GREEN}Valor inválido, usando: 6{Colors.ENDC}")
            print(f"{Colors.BOLD}Namespace a filtrar [todos]:{Colors.ENDC} ", end="")
            sl_ns = input().strip()
            if sl_ns:
                args.extend(["--namespace", sl_ns])
                print(f"{Colors.GREEN}Namespace: {sl_ns}{Colors.ENDC}")
            print(f"{Colors.GREEN}✅ Análisis Shift-Left activado{Colors.ENDC}")
    
    if "--output" in tool_args or "-o" in tool_args:
        # Opciones por tool (export_choices/export_default) o las genericas
        # json/csv(/html)/ninguno segun el script soporte html.
        custom_choices = tool.get("export_choices")
        if custom_choices:
            options = list(custom_choices)
            default_fmt = tool.get("export_default", options[0])
        else:
            is_gateway = "gateway-services" in tool.get("path", "")
            is_cloudrun_vpc = "gcp_cloudrun_vpc_ip_diagnostic" in tool.get("path", "")
            supports_html = is_gateway or is_cloudrun_vpc
            options = ["json", "csv"] + (["html"] if supports_html else []) + ["ninguno"]
            default_fmt = "html" if supports_html else "json"
        options_text = "/".join(options)
        valid_fmts = [o for o in options if o != "ninguno"]
        print(f"\n{Colors.BOLD}¿Exportar resultado? ({options_text}) [{default_fmt}]:{Colors.ENDC} ", end="")
        output_format = input().strip().lower()
        if output_format in valid_fmts:
            args.extend(["-o", output_format])
        elif output_format == "" or output_format == default_fmt:
            if default_fmt != "ninguno":
                args.extend(["-o", default_fmt])
    
    # Añadir argumentos adicionales si los hay
    if "additional_args" in tool:
        args.extend(tool["additional_args"])
    
    # Determinar si el script soporta multiples proyectos separados por coma
    script_name = os.path.basename(tool.get("path", ""))
    script_stem = os.path.splitext(script_name)[0]
    supports_multi = script_stem in MULTI_PROJECT_SCRIPTS
    supports_multi_param = script_stem in MULTI_PROJECT_PARAM_SCRIPTS

    if project_list and len(project_list) > 1 and not supports_multi and not supports_multi_param:
        # Script no soporta comma-separated: ejecutar una vez por proyecto
        for i, proj in enumerate(project_list):
            proj_args = list(args)
            if "--project" in proj_args:
                proj_idx = proj_args.index("--project") + 1
                proj_args[proj_idx] = proj
            else:
                proj_args.extend(["--project", proj])

            proj_cmd = list(cmd) + proj_args

            print(f"\n{Colors.CYAN}[{i+1}/{len(project_list)}] Proyecto: {proj}{Colors.ENDC}")
            print(f"{Colors.CYAN}Ejecutando (en venv):{Colors.ENDC} {' '.join(proj_cmd)}\n")

            log_command(proj_cmd)
            try:
                _run_with_spinner(proj_cmd)
            except subprocess.CalledProcessError as e:
                log_command(proj_cmd, "ERROR")
                print(f"{Colors.FAIL}Error en proyecto {proj}: {e}{Colors.ENDC}")
            except KeyboardInterrupt:
                print(f"\n{Colors.WARNING}Ejecución interrumpida por el usuario.{Colors.ENDC}")
                break
            print()
    else:
        # Script soporta comma-separated o solo hay un proyecto
        cmd.extend(args)

        print(f"\n{Colors.CYAN}Ejecutando (en venv):{Colors.ENDC} {' '.join(cmd)}\n")

        log_command(cmd)
        try:
            if tool.get("interactive"):
                # stdin real: la herramienta maneja su propio menú/prompts
                _run_interactive(cmd)
            else:
                _run_with_spinner(cmd)
        except subprocess.CalledProcessError as e:
            log_command(cmd, "ERROR")
            print(f"{Colors.FAIL}Error al ejecutar la herramienta: {e}{Colors.ENDC}")
        except KeyboardInterrupt:
            print(f"\n{Colors.WARNING}Ejecución interrumpida por el usuario.{Colors.ENDC}")
    
    # Vaciar stdin para descartar Enters acumulados durante la ejecucion
    try:
        import tty, termios, select
        fd = sys.stdin.fileno()
        old_settings = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            while select.select([sys.stdin], [], [], 0)[0]:
                sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    except Exception:
        pass

    input("\nPresione Enter para continuar...")

def print_execution_summary_rich(results: list, elapsed: float):
    """Muestra el resumen de ejecución con Rich."""
    ok_count = sum(1 for r in results if r[1] == "OK")
    error_count = sum(1 for r in results if r[1] == "ERROR")
    
    # Tabla de resultados
    table = Table(
        title="📊 Resumen de Ejecución",
        title_style="bold white",
        box=ROUNDED,
        header_style="bold cyan",
        border_style="green" if error_count == 0 else "yellow",
    )
    
    table.add_column("Estado", justify="center", width=8)
    table.add_column("Herramienta", justify="left", style="white")
    table.add_column("Mensaje", justify="left", style="dim")
    
    for name, status, msg in results:
        if status == "OK":
            table.add_row("✅", f"[green]{name}[/green]", msg)
        else:
            table.add_row("❌", f"[red]{name}[/red]", f"[red]{msg}[/red]")
    
    console.print()
    console.print(table)
    console.print()
    
    # Panel de estadísticas
    stats = Text()
    stats.append(f"✅ Exitosos: {ok_count}  ", style="bold green")
    stats.append(f"❌ Errores: {error_count}  ", style="bold red")
    stats.append(f"⏱️ Tiempo: {elapsed:.2f}s", style="bold cyan")
    
    console.print(Panel(stats, title="📈 Estadísticas", box=ROUNDED, border_style="blue"))
    console.print()
    console.print(Panel(
        "💡 Los reportes JSON se generaron en las carpetas [cyan]outcome/[/cyan] de cada checker.",
        box=ROUNDED,
        border_style="dim"
    ))

def _get_auto_run_output_args(tool: dict) -> list:
    """Determina los argumentos de salida para auto-run segun la configuracion del tool."""
    tool_args = tool.get("args", [])
    has_output = "--output" in tool_args or "-o" in tool_args
    if not has_output:
        return []
    auto_run = tool.get("auto_run", {})
    if auto_run.get("skip_output"):
        return []
    output_format = auto_run.get("output_format", "json")
    return ["-o", output_format]


def run_all_checkers():
    """Ejecuta todos los checkers de forma automática con proyecto default y output JSON."""
    import time as time_module
    
    tool_config = TOOLS.get("A")
    if not tool_config:
        print(f"{Colors.FAIL}Configuración de 'Ejecutar Todos' no encontrada.{Colors.ENDC}")
        return
    
    auto_tools = tool_config.get("auto_tools", [])
    
    # Header con Rich si está disponible
    if RICH_AVAILABLE and console:
        console.print()
        console.print(Panel(
            Align.center(Text("🚀 EJECUTAR TODOS LOS CHECKERS", style="bold cyan")),
            box=DOUBLE_EDGE,
            border_style="magenta",
        ))
        console.print()
        
        # Lista de checkers a ejecutar
        checkers_table = Table(box=ROUNDED, border_style="cyan", show_header=False)
        checkers_table.add_column("Info", style="cyan")
        for tool_key in auto_tools:
            tool = TOOLS.get(tool_key, {})
            group = TOOL_GROUPS.get(tool.get("group", "system"), {})
            checkers_table.add_row(f"{group.get('emoji', '🔧')} {tool.get('name', 'Unknown')}")
        console.print(checkers_table)
        
        console.print(f"\n[yellow]⚠️ {tool_config.get('excluded_reason', '')}[/yellow]\n")
    else:
        print(f"\n{Colors.HEADER}{'='*60}")
        print(f"{'EJECUTAR TODOS LOS CHECKERS':^60}")
        print(f"{'='*60}{Colors.ENDC}\n")
        
        print(f"{Colors.CYAN}Se ejecutarán {len(auto_tools)} checkers:{Colors.ENDC}")
        for tool_key in auto_tools:
            tool = TOOLS.get(tool_key, {})
            print(f"  • {tool.get('name', 'Unknown')}")
        
        print(f"\n{Colors.WARNING}{tool_config.get('excluded_reason', '')}{Colors.ENDC}")
    
    # Solicitar proyecto una sola vez
    print(f"\n{Colors.BOLD}Proyecto(s) GCP (separados por comas) [{Colors.CYAN}{DEFAULT_PROJECT_ID}{Colors.ENDC}{Colors.BOLD}]:{Colors.ENDC} ", end="")
    project_input = input().strip()
    if not project_input:
        project_list_all = [DEFAULT_PROJECT_ID]
        print(f"{Colors.GREEN}Usando proyecto: {DEFAULT_PROJECT_ID}{Colors.ENDC}")
    else:
        project_list_all = [p.strip() for p in project_input.split(',') if p.strip()]
        if len(project_list_all) == 1:
            print(f"{Colors.GREEN}Usando proyecto: {project_list_all[0]}{Colors.ENDC}")
        else:
            print(f"{Colors.GREEN}Usando {len(project_list_all)} proyectos: {', '.join(project_list_all)}{Colors.ENDC}")
    
    print(f"\n{Colors.BOLD}¿Continuar? (s/n) [s]:{Colors.ENDC} ", end="")
    confirm = input().strip().lower()
    if confirm == 'n':
        print(f"{Colors.WARNING}Operación cancelada.{Colors.ENDC}")
        input("\nPresione Enter para continuar...")
        return
    
    # Preparar venv
    venv_python = get_venv_python()
    if not venv_python:
        print(f"{Colors.FAIL}No se pudo preparar el entorno virtual.{Colors.ENDC}")
        input("\nPresione Enter para continuar...")
        return
    
    start_time = time_module.time()
    results = []
    
    for idx, tool_key in enumerate(auto_tools, 1):
        tool = TOOLS.get(tool_key)
        if not tool:
            continue
        
        # Progress indicator
        if RICH_AVAILABLE and console:
            group = TOOL_GROUPS.get(tool.get("group", "system"), {})
            console.print(f"\n[bold cyan]🔵 [{idx}/{len(auto_tools)}][/bold cyan] {group.get('emoji', '🔧')} [white]{tool['name']}[/white]")
            console.print(f"[dim]{'─'*50}[/dim]")
        else:
            print(f"\n{Colors.HEADER}[{idx}/{len(auto_tools)}] {tool['name']}{Colors.ENDC}")
            print(f"{Colors.CYAN}{'-'*50}{Colors.ENDC}")
        
        # Instalar dependencias si es necesario
        if tool.get("requirements"):
            if not install_requirements(tool["requirements"], venv_python):
                results.append((tool['name'], "ERROR", "Fallo instalación dependencias"))
                continue
        
        # Construir comando
        script_path = BASE_DIR / tool["path"]
        if not script_path.exists():
            results.append((tool['name'], "ERROR", f"Script no encontrado: {script_path}"))
            continue
        
        # Determinar si el script soporta multiples proyectos separados por coma
        script_name = os.path.basename(tool["path"])
        script_stem = os.path.splitext(script_name)[0]
        supports_multi = script_stem in MULTI_PROJECT_SCRIPTS
        supports_multi_param = script_stem in MULTI_PROJECT_PARAM_SCRIPTS

        if len(project_list_all) > 1 and not supports_multi and not supports_multi_param:
            # Script no soporta comma-separated: ejecutar una vez por proyecto
            for proj in project_list_all:
                output_args = _get_auto_run_output_args(tool)
                cmd = [venv_python, str(script_path), "--project", proj] + output_args
                if len(project_list_all) > 1:
                    if RICH_AVAILABLE and console:
                        console.print(f"[dim]  Proyecto: {proj}[/dim]")
                    else:
                        print(f"{Colors.CYAN}  Proyecto: {proj}{Colors.ENDC}")
                log_command(cmd)
                try:
                    result = subprocess.run(cmd, check=True)
                    results.append((tool['name'], "OK", f"Completado ({proj})"))
                except subprocess.CalledProcessError as e:
                    log_command(cmd, "ERROR")
                    results.append((tool['name'], "ERROR", f"{proj}: {e}"))
                except KeyboardInterrupt:
                    print(f"\n{Colors.WARNING}Ejecución interrumpida.{Colors.ENDC}")
                    break
        elif len(project_list_all) > 1 and supports_multi_param:
            # Script soporta --multi-project explicito
            output_args = _get_auto_run_output_args(tool)
            cmd = [venv_python, str(script_path), "--multi-project", ','.join(project_list_all)] + output_args
            log_command(cmd)
            try:
                result = subprocess.run(cmd, check=True)
                results.append((tool['name'], "OK", "Completado"))
            except subprocess.CalledProcessError as e:
                log_command(cmd, "ERROR")
                results.append((tool['name'], "ERROR", str(e)))
            except KeyboardInterrupt:
                print(f"\n{Colors.WARNING}Ejecución interrumpida.{Colors.ENDC}")
                break
        else:
            # Script soporta comma-separated en --project o solo hay un proyecto
            output_args = _get_auto_run_output_args(tool)
            cmd = [venv_python, str(script_path), "--project", ','.join(project_list_all)] + output_args
            log_command(cmd)
            try:
                result = subprocess.run(cmd, check=True)
                results.append((tool['name'], "OK", "Completado"))
            except subprocess.CalledProcessError as e:
                log_command(cmd, "ERROR")
                results.append((tool['name'], "ERROR", str(e)))
            except KeyboardInterrupt:
                print(f"\n{Colors.WARNING}Ejecución interrumpida.{Colors.ENDC}")
                break
    
    # Resumen final
    elapsed = time_module.time() - start_time
    
    if RICH_AVAILABLE and console:
        print_execution_summary_rich(results, elapsed)
    else:
        print(f"\n{Colors.HEADER}{'='*60}")
        print(f"{'RESUMEN DE EJECUCIÓN':^60}")
        print(f"{'='*60}{Colors.ENDC}\n")
        
        ok_count = sum(1 for r in results if r[1] == "OK")
        error_count = sum(1 for r in results if r[1] == "ERROR")
        
        for name, status, msg in results:
            if status == "OK":
                print(f"  {Colors.GREEN}✅ {name}{Colors.ENDC}")
            else:
                print(f"  {Colors.FAIL}❌ {name}: {msg}{Colors.ENDC}")
        
        print(f"\n{Colors.BOLD}Total: {ok_count} OK, {error_count} errores")
        print(f"Tiempo total: {elapsed:.2f} segundos{Colors.ENDC}")
        print(f"\n{Colors.CYAN}Tip: Los reportes JSON se generaron en las carpetas outcome/ de cada checker.{Colors.ENDC}")
    
    input("\nPresione Enter para continuar...")

def main():
    """Función principal del menú."""
    # --run <key>: ejecución directa sin menú (usado por la TUI k9s)
    if "--run" in sys.argv:
        _i = sys.argv.index("--run")
        _key = sys.argv[_i + 1].upper() if _i + 1 < len(sys.argv) else ""
        if _key == "A":
            run_all_checkers()
        elif _key in TOOLS:
            run_tool(_key)
        else:
            print(f"{Colors.FAIL}Opción no válida: {_key}{Colors.ENDC}")
            sys.exit(2)
        return
    while True:
        try:
            print_header()
            print_menu()
            
            choice = input(f"\n{Colors.BOLD}Seleccione una opción (o '/' para buscar): {Colors.ENDC}").strip().upper()
            
            # Opción de búsqueda
            if choice == "/":
                if SEARCH_AVAILABLE:
                    choice = search_and_select_tools(TOOLS, TOOL_GROUPS)
                    if choice is None:
                        continue
                else:
                    print(f"\n{Colors.YELLOW}⚠️  Búsqueda no disponible{Colors.ENDC}")
                    input("\nPresione Enter para continuar...")
                    continue
            
            if choice == "A":
                run_all_checkers()
            elif choice in TOOLS:
                run_tool(choice)
            else:
                print(f"\n{Colors.FAIL}Opción no válida. Por favor, intente de nuevo.{Colors.ENDC}")
                input("\nPresione Enter para continuar...")
                
        except KeyboardInterrupt:
            print(f"\n{Colors.WARNING}Saliendo...{Colors.ENDC}")
            sys.exit(0)
        except Exception as e:
            print(f"\n{Colors.FAIL}Error inesperado: {e}{Colors.ENDC}")
            input("\nPresione Enter para continuar...")

# ═══════════════════════════════════════════════════════════════════════════════
# INICIALIZACIÓN
# ═══════════════════════════════════════════════════════════════════════════════
# Inicializar opciones de sistema después de que todas las funciones estén definidas
_init_system_options()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n{Colors.WARNING}Saliendo...{Colors.ENDC}")
        sys.exit(0)