#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GCP Monitor v3 - Herramienta SRE de Monitoreo de Recursos GCP

Monitorea y genera reportes de recursos en Google Cloud Platform:
- Servicios habilitados en el proyecto
- Clusters GKE y sus nodos
- Instancias Cloud SQL y su estado
- Instancias Compute Engine

Características:
- Usa gcloud CLI (no requiere APIs de Python especiales)
- Ejecución paralela con ThreadPoolExecutor
- Validación de conexión GCP antes de ejecutar
- Exportación a TXT, CSV y JSON

El resultado se guarda en: outcome/gcp_report_<project_id>_<timestamp>.<ext>

Autor: Harold Adrian
"""

import argparse
import csv
import html as _html
import json
import os
from contextlib import contextmanager
import re
import subprocess
import sys
import logging
import warnings
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, List, Dict, Any, Tuple

# Suprimir warning de Google Cloud SDK sobre quota project
warnings.filterwarnings('ignore', message='.*quota project.*')

# Importar módulo de métricas (Fase 2)
try:
    from gcp_monitoring_metrics import (
        get_gke_metrics_parallel,
        get_compute_metrics_parallel,
        get_cloud_run_metrics_parallel,
        format_percentage,
        MONITORING_AVAILABLE
    )
except ImportError:
    MONITORING_AVAILABLE = False
    def get_gke_metrics_parallel(*args, **kwargs):
        return {}
    def get_compute_metrics_parallel(*args, **kwargs):
        return {}
    def get_cloud_run_metrics_parallel(*args, **kwargs):
        return {}
    def format_percentage(value):
        return "N/A"

# Importar enriquecimiento Shift-Left (opt-in vía --shift-left)
try:
    from gke_shiftleft_enrichment import (
        enrich_project_shiftleft,
        SHIFTLEFT_ENRICHMENT_AVAILABLE
    )
except ImportError:
    SHIFTLEFT_ENRICHMENT_AVAILABLE = False
    def enrich_project_shiftleft(*args, **kwargs):
        return {}

# --- Directorio de salida centralizado (DEVSECOPS_OUTPUT_DIR) ---
try:
    from utils import (get_output_dir, gke_kube_env, gke_context_name,
                       gke_location_flag, ensure_gke_cluster_credentials,
                       is_live_terminal)
except ImportError:
    import os as _os
    import sys as _sys
    import atexit as _ax
    import shutil as _sh
    import tempfile as _tf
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
    def is_live_terminal():
        if _sys.stdout.isatty():
            return True
        return _os.environ.get("TTY_COMPATIBLE", "").strip().lower() in {
            "1", "true", "yes", "on"}
    _KCFG_DIR = _Path(_tf.mkdtemp(prefix="gke-kubeconfig-"))
    _ax.register(lambda: _sh.rmtree(_KCFG_DIR, ignore_errors=True))
    def gke_kube_env(cluster_name, project_id=""):
        env = _os.environ.copy()
        key = f"{project_id}-{cluster_name}" if project_id else cluster_name
        env["KUBECONFIG"] = str(_KCFG_DIR / f"{key}.yaml")
        return env
    def gke_context_name(project_id, location, cluster_name):
        return f"gke_{project_id}_{location}_{cluster_name}"
    def gke_location_flag(location):
        return f"--zone={location}" if location.count("-") == 2 else f"--region={location}"
    def ensure_gke_cluster_credentials(project_id, cluster_name, location,
                                       timeout=60, debug=False, logger=None):
        cmd = (f"gcloud container clusters get-credentials {cluster_name} "
               f"--project={project_id} {gke_location_flag(location)} --quiet")
        try:
            r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                               timeout=timeout, env=gke_kube_env(cluster_name, project_id))
            return r.returncode == 0
        except Exception:
            return False
# -------------------------------------------------------------------

# --- Impresión diferida mientras hay un render en vivo (Progress/status) ---
# Rich suspende el render, imprime y re-renderiza ante cada console.print de un
# worker en paralelo → el spinner "salta" de línea. Difiriendo los prints hasta
# que el render termine, la animación queda estable.
_LIVE_DEPTH = 0
_LIVE_BUFFER: list = []


@contextmanager
def _defer_console_prints():
    """Envuelve un Progress/status para diferir console.print hasta que cierre."""
    global _LIVE_DEPTH
    _LIVE_DEPTH += 1
    try:
        yield
    finally:
        _LIVE_DEPTH -= 1
        if _LIVE_DEPTH == 0:
            while _LIVE_BUFFER:
                _console, args, kwargs = _LIVE_BUFFER.pop(0)
                _console.print(*args, **kwargs)


def _print_or_defer(console, *args, **kwargs):
    """console.print seguro bajo render en vivo: se difiere si hay uno activo."""
    if _LIVE_DEPTH:
        _LIVE_BUFFER.append((console, args, kwargs))
    else:
        console.print(*args, **kwargs)


try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.progress import Progress, SpinnerColumn, TextColumn
    from rich.markdown import Markdown
    from rich import box
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

__version__ = "1.9.1"

# ═══════════════════════════════════════════════════════════════════════════════
# MAPEO DE TIPOS DE MÁQUINA A ESPECIFICACIONES
# ═══════════════════════════════════════════════════════════════════════════════

MACHINE_SPECS = {
    # Familia N1 (General Purpose)
    'n1-standard-1': {'cpu': 1, 'memory': 3.75},
    'n1-standard-2': {'cpu': 2, 'memory': 7.5},
    'n1-standard-4': {'cpu': 4, 'memory': 15},
    'n1-standard-8': {'cpu': 8, 'memory': 30},
    'n1-standard-16': {'cpu': 16, 'memory': 60},
    'n1-standard-32': {'cpu': 32, 'memory': 120},
    'n1-standard-64': {'cpu': 64, 'memory': 240},
    'n1-standard-96': {'cpu': 96, 'memory': 360},
    'n1-highmem-2': {'cpu': 2, 'memory': 13},
    'n1-highmem-4': {'cpu': 4, 'memory': 26},
    'n1-highmem-8': {'cpu': 8, 'memory': 52},
    'n1-highmem-16': {'cpu': 16, 'memory': 104},
    'n1-highmem-32': {'cpu': 32, 'memory': 208},
    'n1-highmem-64': {'cpu': 64, 'memory': 416},
    'n1-highmem-96': {'cpu': 96, 'memory': 624},
    'n1-highcpu-2': {'cpu': 2, 'memory': 1.8},
    'n1-highcpu-4': {'cpu': 4, 'memory': 3.6},
    'n1-highcpu-8': {'cpu': 8, 'memory': 7.2},
    'n1-highcpu-16': {'cpu': 16, 'memory': 14.4},
    'n1-highcpu-32': {'cpu': 32, 'memory': 28.8},
    'n1-highcpu-64': {'cpu': 64, 'memory': 57.6},
    'n1-highcpu-96': {'cpu': 96, 'memory': 86.4},
    
    # Familia E2 (Cost-Optimized)
    'e2-micro': {'cpu': 0.25, 'memory': 1},
    'e2-small': {'cpu': 0.5, 'memory': 2},
    'e2-medium': {'cpu': 1, 'memory': 4},
    'e2-standard-2': {'cpu': 2, 'memory': 8},
    'e2-standard-4': {'cpu': 4, 'memory': 16},
    'e2-standard-8': {'cpu': 8, 'memory': 32},
    'e2-standard-16': {'cpu': 16, 'memory': 64},
    'e2-standard-32': {'cpu': 32, 'memory': 128},
    'e2-highmem-2': {'cpu': 2, 'memory': 16},
    'e2-highmem-4': {'cpu': 4, 'memory': 32},
    'e2-highmem-8': {'cpu': 8, 'memory': 64},
    'e2-highmem-16': {'cpu': 16, 'memory': 128},
    'e2-highcpu-2': {'cpu': 2, 'memory': 2},
    'e2-highcpu-4': {'cpu': 4, 'memory': 4},
    'e2-highcpu-8': {'cpu': 8, 'memory': 8},
    'e2-highcpu-16': {'cpu': 16, 'memory': 16},
    'e2-highcpu-32': {'cpu': 32, 'memory': 32},
    
    # Familia C2 (Compute-Optimized)
    'c2-standard-4': {'cpu': 4, 'memory': 16},
    'c2-standard-8': {'cpu': 8, 'memory': 32},
    'c2-standard-16': {'cpu': 16, 'memory': 64},
    'c2-standard-30': {'cpu': 30, 'memory': 120},
    'c2-standard-60': {'cpu': 60, 'memory': 240},
    
    # Familia M1 (Memory-Optimized)
    'm1-megamem-96': {'cpu': 96, 'memory': 1433.6},
    'm1-ultramem-40': {'cpu': 40, 'memory': 961},
    'm1-ultramem-80': {'cpu': 80, 'memory': 1922},
    'm1-ultramem-160': {'cpu': 160, 'memory': 3844},
    
    # Familia T2D (AMD-based)
    't2d-standard-1': {'cpu': 1, 'memory': 4},
    't2d-standard-2': {'cpu': 2, 'memory': 8},
    't2d-standard-4': {'cpu': 4, 'memory': 16},
    't2d-standard-8': {'cpu': 8, 'memory': 32},
    't2d-standard-16': {'cpu': 16, 'memory': 64},
    't2d-standard-32': {'cpu': 32, 'memory': 128},
    't2d-standard-48': {'cpu': 48, 'memory': 192},
    't2d-standard-60': {'cpu': 60, 'memory': 240},

    # Familia N2 (General Purpose)
    'n2-standard-2': {'cpu': 2, 'memory': 8},
    'n2-standard-4': {'cpu': 4, 'memory': 16},
    'n2-standard-8': {'cpu': 8, 'memory': 32},
    'n2-standard-16': {'cpu': 16, 'memory': 64},
    'n2-standard-32': {'cpu': 32, 'memory': 128},
    'n2-standard-48': {'cpu': 48, 'memory': 192},
    'n2-standard-64': {'cpu': 64, 'memory': 256},
    'n2-standard-96': {'cpu': 96, 'memory': 384},
    'n2-highmem-2': {'cpu': 2, 'memory': 16},
    'n2-highmem-4': {'cpu': 4, 'memory': 32},
    'n2-highmem-8': {'cpu': 8, 'memory': 64},
    'n2-highmem-16': {'cpu': 16, 'memory': 128},
    'n2-highmem-32': {'cpu': 32, 'memory': 256},
    'n2-highmem-48': {'cpu': 48, 'memory': 384},
    'n2-highmem-64': {'cpu': 64, 'memory': 512},
    'n2-highmem-96': {'cpu': 96, 'memory': 768},
    'n2-highcpu-2': {'cpu': 2, 'memory': 2},
    'n2-highcpu-4': {'cpu': 4, 'memory': 4},
    'n2-highcpu-8': {'cpu': 8, 'memory': 8},
    'n2-highcpu-16': {'cpu': 16, 'memory': 16},
    'n2-highcpu-32': {'cpu': 32, 'memory': 32},
    'n2-highcpu-48': {'cpu': 48, 'memory': 48},
    'n2-highcpu-64': {'cpu': 64, 'memory': 64},
    'n2-highcpu-96': {'cpu': 96, 'memory': 96},

    # Familia N2D (AMD EPYC)
    'n2d-standard-2': {'cpu': 2, 'memory': 8},
    'n2d-standard-4': {'cpu': 4, 'memory': 16},
    'n2d-standard-8': {'cpu': 8, 'memory': 32},
    'n2d-standard-16': {'cpu': 16, 'memory': 64},
    'n2d-standard-32': {'cpu': 32, 'memory': 128},
    'n2d-standard-48': {'cpu': 48, 'memory': 192},
    'n2d-standard-64': {'cpu': 64, 'memory': 256},
    'n2d-standard-96': {'cpu': 96, 'memory': 384},
    'n2d-standard-128': {'cpu': 128, 'memory': 512},
    'n2d-standard-224': {'cpu': 224, 'memory': 896},
    'n2d-highmem-2': {'cpu': 2, 'memory': 16},
    'n2d-highmem-4': {'cpu': 4, 'memory': 32},
    'n2d-highmem-8': {'cpu': 8, 'memory': 64},
    'n2d-highmem-16': {'cpu': 16, 'memory': 128},
    'n2d-highmem-32': {'cpu': 32, 'memory': 256},
    'n2d-highmem-48': {'cpu': 48, 'memory': 384},
    'n2d-highmem-64': {'cpu': 64, 'memory': 512},
    'n2d-highmem-96': {'cpu': 96, 'memory': 768},
    'n2d-highcpu-2': {'cpu': 2, 'memory': 2},
    'n2d-highcpu-4': {'cpu': 4, 'memory': 4},
    'n2d-highcpu-8': {'cpu': 8, 'memory': 8},
    'n2d-highcpu-16': {'cpu': 16, 'memory': 16},
    'n2d-highcpu-32': {'cpu': 32, 'memory': 32},
    'n2d-highcpu-48': {'cpu': 48, 'memory': 48},
    'n2d-highcpu-64': {'cpu': 64, 'memory': 64},
    'n2d-highcpu-96': {'cpu': 96, 'memory': 96},

    # Familia C2D (AMD Compute-Optimized)
    'c2d-standard-2': {'cpu': 2, 'memory': 8},
    'c2d-standard-4': {'cpu': 4, 'memory': 16},
    'c2d-standard-8': {'cpu': 8, 'memory': 32},
    'c2d-standard-16': {'cpu': 16, 'memory': 64},
    'c2d-standard-32': {'cpu': 32, 'memory': 128},
    'c2d-standard-56': {'cpu': 56, 'memory': 224},
    'c2d-standard-112': {'cpu': 112, 'memory': 448},
    'c2d-highcpu-2': {'cpu': 2, 'memory': 2},
    'c2d-highcpu-4': {'cpu': 4, 'memory': 4},
    'c2d-highcpu-8': {'cpu': 8, 'memory': 8},
    'c2d-highcpu-16': {'cpu': 16, 'memory': 16},
    'c2d-highcpu-32': {'cpu': 32, 'memory': 32},
    'c2d-highcpu-56': {'cpu': 56, 'memory': 56},
    'c2d-highcpu-112': {'cpu': 112, 'memory': 112},

    # Familia C3 (Intel Sapphire Rapids)
    'c3-standard-4': {'cpu': 4, 'memory': 16},
    'c3-standard-8': {'cpu': 8, 'memory': 32},
    'c3-standard-22': {'cpu': 22, 'memory': 88},
    'c3-standard-44': {'cpu': 44, 'memory': 176},
    'c3-standard-88': {'cpu': 88, 'memory': 352},
    'c3-highcpu-8': {'cpu': 8, 'memory': 7},
    'c3-highcpu-22': {'cpu': 22, 'memory': 19},
    'c3-highcpu-44': {'cpu': 44, 'memory': 38},
    'c3-highcpu-88': {'cpu': 88, 'memory': 76},
    'c3-highmem-8': {'cpu': 8, 'memory': 64},
    'c3-highmem-22': {'cpu': 22, 'memory': 176},
    'c3-highmem-44': {'cpu': 44, 'memory': 352},
    'c3-highmem-88': {'cpu': 88, 'memory': 704},

    # Familia M2 (Memory-Optimized)
    'm2-ultramem-208': {'cpu': 208, 'memory': 5888},
    'm2-ultramem-416': {'cpu': 416, 'memory': 11776},

    # Familia M3 (Memory-Optimized)
    'm3-ultramem-32': {'cpu': 32, 'memory': 905},
    'm3-ultramem-64': {'cpu': 64, 'memory': 1810},
    'm3-ultramem-128': {'cpu': 128, 'memory': 3620},
    'm3-megamem-64': {'cpu': 64, 'memory': 905},
    'm3-megamem-128': {'cpu': 128, 'memory': 1810},
}

def get_machine_specs(machine_type: str) -> Dict[str, float]:
    """Obtiene especificaciones de CPU y memoria para un tipo de máquina.
    
    Args:
        machine_type: Tipo de máquina (ej: 'n1-standard-4' o 'zones/us-central1-a/machineTypes/n1-standard-4')
    
    Returns:
        Dict con 'cpu' y 'memory' en GB, o valores por defecto si no se encuentra
    """
    # Extraer solo el nombre de la máquina si viene con path completo
    if '/' in machine_type:
        machine_type = machine_type.split('/')[-1]
    
    machine_type = machine_type.strip()
    
    # Buscar en el diccionario
    if machine_type in MACHINE_SPECS:
        return MACHINE_SPECS[machine_type]
    
    # Intentar parsear tipos personalizados (e2-custom-N-MEM, n2-custom-N-MEM, etc.)
    # Formato: {family}-custom-{cpu}-{memory_mb}
    import re
    custom_match = re.match(r'^([a-z0-9]+)-custom-(\d+)-(\d+)$', machine_type)
    if custom_match:
        cpu = int(custom_match.group(2))
        memory_mb = int(custom_match.group(3))
        return {'cpu': cpu, 'memory': round(memory_mb / 1024, 1)}
    
    # Intentar parsear tipos con sufijo (n1-standard-4-gpu, etc.)
    base_match = re.match(r'^([a-z0-9]+-(?:standard|highmem|highcpu)-\d+)', machine_type)
    if base_match:
        base = base_match.group(1)
        if base in MACHINE_SPECS:
            return MACHINE_SPECS[base]
    
    # Si no se encuentra, retornar valores por defecto
    return {'cpu': 0, 'memory': 0}


def get_health_status(cpu_percent: Optional[float], memory_percent: Optional[float],
                     warning_threshold: float = 75.0, critical_threshold: float = 90.0,
                     pods_running: Optional[Any] = None,
                     pods_not_running: Optional[Any] = None) -> str:
    """Calcula el estado de salud basado en CPU, memoria y pods.

    Basado en la lógica del script gcp-project-cluster-health.sh

    Args:
        cpu_percent: Porcentaje de CPU utilizado (0-1 o None)
        memory_percent: Porcentaje de memoria utilizado (0-1 o None)
        warning_threshold: Umbral de advertencia (default: 75%)
        critical_threshold: Umbral crítico (default: 90%)
        pods_running: Pods en fase Running (int o 'N/A')
        pods_not_running: Pods en otra fase (int o 'N/A')

    Returns:
        String con emoji y estado: '🟢 OK', '🟡 ADVERTENCIA', '🔴 CRÍTICO', '⚪ SIN DATOS'
    """
    # Si no hay datos
    if cpu_percent is None or memory_percent is None:
        base_status = '⚪ SIN DATOS'
    else:
        # Convertir a porcentaje si están en rango 0-1
        cpu_pct = cpu_percent * 100 if cpu_percent <= 1 else cpu_percent
        mem_pct = memory_percent * 100 if memory_percent <= 1 else memory_percent

        # Obtener el máximo de ambas métricas
        max_util = max(cpu_pct, mem_pct)

        # Determinar estado
        if max_util >= critical_threshold:
            base_status = '🔴 CRÍTICO'
        elif max_util >= warning_threshold:
            base_status = '🟡 ADVERTENCIA'
        else:
            base_status = '🟢 OK'

    # Escalar a ADVERTENCIA si hay más pods no running que running
    try:
        pods_alert = (pods_running is not None and pods_not_running is not None
                      and int(pods_not_running) > int(pods_running))
    except (TypeError, ValueError):
        pods_alert = False

    if pods_alert and base_status != '🔴 CRÍTICO':
        return '🟡 ADVERTENCIA'
    return base_status

# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURACIÓN DE LOGGING
# ═══════════════════════════════════════════════════════════════════════════════

def setup_logger(project_id: str, output_dir: str = "outcome") -> logging.Logger:
    """Configura el logger para registrar comandos ejecutados."""
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(output_dir, f"gcp_monitor_{project_id}_{timestamp}.log")
    
    logger = logging.getLogger("gcp_monitor")
    logger.setLevel(logging.INFO)
    
    # Handler para archivo
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    
    # Formato del log
    formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(formatter)
    
    # Evitar duplicados
    if not logger.handlers:
        logger.addHandler(file_handler)
    
    return logger, log_file

try:
    from export_manager import ExportManager
    EXPORT_MANAGER_AVAILABLE = True
except ImportError:
    EXPORT_MANAGER_AVAILABLE = False

def run_gcloud_command(cmd: str, debug: bool = False, console=None, logger=None, timeout: int = 60) -> Optional[Any]:
    """Ejecuta un comando gcloud y retorna el resultado como JSON."""
    try:
        # Registrar comando en log
        if logger:
            logger.info(f"Ejecutando: {cmd}")
        
        if debug and console and RICH_AVAILABLE:
            _print_or_defer(console, f"[dim]DEBUG: {cmd}[/dim]")
        elif debug:
            print(f"DEBUG: {cmd}")
        
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        
        if result.returncode != 0:
            if logger:
                logger.error(f"Error en comando: {cmd} - {result.stderr[:200]}")
            if debug:
                if console and RICH_AVAILABLE:
                    _print_or_defer(console, f"[dim]Error: {result.stderr[:200]}[/dim]")
                else:
                    print(f"DEBUG Error: {result.stderr[:200]}")
            return None
        
        if logger:
            logger.info(f"Comando exitoso: {cmd[:80]}...")
        
        if not result.stdout.strip():
            return []
        
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        if logger:
            logger.warning(f"No se pudo parsear JSON en: {cmd[:80]}...")
        return result.stdout.strip() if result.stdout else None
    except subprocess.TimeoutExpired:
        if logger:
            logger.error(f"Timeout (>{timeout}s) en comando: {cmd[:80]}...")
        if console and RICH_AVAILABLE:
            _print_or_defer(console, f"[yellow]⚠ Timeout en: {cmd[:60]}...[/yellow]")
        return None
    except Exception as e:
        if logger:
            logger.error(f"Excepción en comando: {cmd} - {str(e)}")
        if debug:
            if console and RICH_AVAILABLE:
                _print_or_defer(console, f"[dim]Exception: {e}[/dim]")
            else:
                print(f"DEBUG Exception: {e}")
        return None


def get_enabled_services(project_id: str, debug: bool, console, logger=None) -> List[Dict]:
    """Obtiene servicios habilitados en el proyecto."""
    cmd = f'gcloud services list --project={project_id} --format=json'
    result = run_gcloud_command(cmd, debug, console, logger)
    return result if isinstance(result, list) else []


def get_gke_clusters(project_id: str, debug: bool, console, logger=None) -> List[Dict]:
    """Obtiene clusters GKE del proyecto."""
    cmd = f'gcloud container clusters list --project={project_id} --format=json'
    result = run_gcloud_command(cmd, debug, console, logger)
    return result if isinstance(result, list) else []


def get_cloud_sql_instances(project_id: str, debug: bool, console, logger=None) -> List[Dict]:
    """Obtiene instancias Cloud SQL del proyecto."""
    cmd = f'gcloud sql instances list --project={project_id} --format=json'
    result = run_gcloud_command(cmd, debug, console, logger)
    return result if isinstance(result, list) else []


def get_cloud_sql_database_count(project_id: str, instance_name: str, debug: bool = False, console=None, logger=None) -> str:
    """Obtiene la cantidad de bases de datos de una instancia Cloud SQL."""
    cmd = f'gcloud sql databases list --instance={instance_name} --project={project_id} --format=json'
    result = run_gcloud_command(cmd, debug, console, logger, timeout=30)
    if isinstance(result, list):
        return str(len(result))
    return "N/A"


def get_compute_instances(project_id: str, debug: bool, console, logger=None) -> List[Dict]:
    """Obtiene instancias Compute Engine del proyecto."""
    cmd = f'gcloud compute instances list --project={project_id} --format=json'
    result = run_gcloud_command(cmd, debug, console, logger)
    return result if isinstance(result, list) else []


def get_pubsub_topics(project_id: str, debug: bool, console, logger=None) -> List[Dict]:
    """Obtiene topics de Pub/Sub del proyecto."""
    cmd = f'gcloud pubsub topics list --project={project_id} --format=json'
    result = run_gcloud_command(cmd, debug, console, logger)
    return result if isinstance(result, list) else []


def get_cloud_functions(project_id: str, debug: bool, console, logger=None) -> List[Dict]:
    """Obtiene Cloud Functions del proyecto."""
    cmd = f'gcloud functions list --project={project_id} --format=json'
    result = run_gcloud_command(cmd, debug, console, logger)
    return result if isinstance(result, list) else []


def get_cloud_run_services(project_id: str, debug: bool, console, logger=None) -> List[Dict]:
    """Obtiene servicios Cloud Run del proyecto."""
    cmd = f'gcloud run services list --project={project_id} --format=json'
    result = run_gcloud_command(cmd, debug, console, logger)
    return result if isinstance(result, list) else []


def check_gcp_connection(project_id: str, console, debug: bool = False) -> bool:
    """Verifica la conexión a GCP antes de ejecutar el script."""
    try:
        if RICH_AVAILABLE and console and is_live_terminal():
            with _defer_console_prints(), console.status("[bold cyan]Verificando conexión a GCP...[/]"):
                return _verify_gcp_auth(project_id, console, debug)
        else:
            return _verify_gcp_auth(project_id, console, debug)
    except Exception as e:
        if RICH_AVAILABLE and console:
            console.print(f"[red]❌ Error verificando conexión: {e}[/]")
        else:
            print(f"❌ Error verificando conexión: {e}")
        return False


_account_checked = False


def _verify_gcp_auth(project_id: str, console, debug: bool) -> bool:
    """Función interna para verificar autenticación GCP."""
    global _account_checked
    auth_cmd = 'gcloud auth list --filter=status:ACTIVE --format="value(account)"'
    if debug:
        if RICH_AVAILABLE and console:
            _print_or_defer(console, f"[dim]DEBUG: {auth_cmd}[/]")
        else:
            print(f"DEBUG: {auth_cmd}")
    
    auth_result = subprocess.run(auth_cmd, shell=True, capture_output=True, text=True)
    
    if auth_result.returncode != 0 or not auth_result.stdout.strip():
        if RICH_AVAILABLE and console:
            _print_or_defer(console, "[red]❌ No hay sesión activa de gcloud. Ejecuta: gcloud auth login[/]")
        else:
            print("❌ No hay sesión activa de gcloud. Ejecuta: gcloud auth login")
        return False
    
    active_account = auth_result.stdout.strip().split('\n')[0]
    if not _account_checked:
        if RICH_AVAILABLE and console:
            _print_or_defer(console, f"[green]✓[/] Cuenta activa: [cyan]{active_account}[/]")
        else:
            print(f"✓ Cuenta activa: {active_account}")
        _account_checked = True
    
    project_cmd = f'gcloud projects describe {project_id} --format="value(projectId)" 2>&1'
    if debug:
        if RICH_AVAILABLE and console:
            _print_or_defer(console, f"[dim]DEBUG: {project_cmd}[/]")
        else:
            print(f"DEBUG: {project_cmd}")
    
    project_result = subprocess.run(project_cmd, shell=True, capture_output=True, text=True)
    
    if project_result.returncode != 0:
        if RICH_AVAILABLE and console:
            _print_or_defer(console, f"[red]❌ No tienes acceso al proyecto: {project_id}[/]")
        else:
            print(f"❌ No tienes acceso al proyecto: {project_id}")
        return False
    
    if RICH_AVAILABLE and console:
        _print_or_defer(console, f"[green]✓[/] Proyecto válido: [cyan]{project_id}[/]")
    else:
        print(f"✓ Proyecto válido: {project_id}")
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# FUNCIONES ADICIONALES GKE / IP CAPACITY (integradas de opciones 13 y 14)
# ═══════════════════════════════════════════════════════════════════════════════

def run_kubectl_command(command: str, debug: bool = False, logger=None, timeout: int = 30, env: Optional[Dict[str, str]] = None) -> Optional[str]:
    """Ejecuta un comando kubectl y retorna el resultado como texto."""
    try:
        if logger:
            logger.info(f"Ejecutando kubectl: {command}")
        if debug:
            print(f"DEBUG kubectl: {command}")
        result = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout, env=env)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
        return None
    except subprocess.TimeoutExpired:
        if logger:
            logger.warning(f"Timeout (>{timeout}s) en kubectl: {command[:80]}...")
        return None
    except Exception as e:
        if logger:
            logger.warning(f"Error en kubectl: {e}")
        return None


def get_cluster_network_info(project_id: str, cluster_name: str, location: str, debug: bool = False, logger=None) -> Optional[Dict[str, str]]:
    """Obtiene metadatos de red desde GCP (pods CIDR, services CIDR, subred)."""
    location_flag = f'--zone={location}' if location.count('-') == 2 else f'--region={location}'
    cmd = (f'gcloud container clusters describe {cluster_name} {location_flag} --project={project_id} '
           f'--format="value(ipAllocationPolicy.clusterIpv4CidrBlock, ipAllocationPolicy.servicesIpv4CidrBlock, networkConfig.subnetwork)"')
    try:
        if logger:
            logger.info(f"Ejecutando: {cmd}")
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            if logger:
                logger.warning(f"Error obteniendo network info: {result.stderr[:200]}")
            return None
        if not result.stdout.strip():
            return None
        parts = result.stdout.strip().split()
        if len(parts) < 3:
            return None
        return {'pods_cidr': parts[0], 'services_cidr': parts[1], 'subnet': parts[2]}
    except subprocess.TimeoutExpired:
        if logger:
            logger.warning(f"Timeout (>120s) obteniendo network info para {cluster_name}")
        return None
    except Exception as e:
        if logger:
            logger.warning(f"Error obteniendo network info: {e}")
        return None


def get_pod_count(project_id: str, cluster_name: str, location: str, debug: bool = False, logger=None, skip_credentials: bool = False):
    """Obtiene el conteo de pods running y not running del cluster."""
    context_name = gke_context_name(project_id, location, cluster_name)
    try:
        # ensure_gke_cluster_credentials usa KUBECONFIG aislado por cluster y
        # cachea el resultado (seguro en paralelo)
        creds_ok = ensure_gke_cluster_credentials(project_id, cluster_name, location, debug=debug, logger=logger)
        if not creds_ok:
            return None, None
        cmd_all_pods = f'kubectl --context={context_name} get pods --all-namespaces -o json'
        result = subprocess.run(cmd_all_pods, shell=True, capture_output=True, text=True,
                                timeout=30, env=gke_kube_env(cluster_name, project_id))
        if debug and logger:
            logger.info(f"kubectl get pods returncode: {result.returncode}, stdout length: {len(result.stdout)}")
        # kubectl falló (auth plugin ausente, RBAC, contexto inexistente, etc.):
        # devolver N/A en vez de ceros falsos que simulan un cluster vacio
        if result.returncode != 0 or not result.stdout.strip():
            if logger:
                stderr_hint = (result.stderr or "").strip().splitlines()
                hint = stderr_hint[0][:200] if stderr_hint else "sin stderr"
                logger.warning(
                    f"kubectl get pods falló para {cluster_name} "
                    f"(rc={result.returncode}): {hint}"
                )
            return None, None
        running = 0
        not_running = 0
        try:
            data = json.loads(result.stdout)
            items = data.get('items', [])
            for pod in items:
                phase = pod.get('status', {}).get('phase', 'Unknown')
                if phase == 'Running':
                    running += 1
                else:
                    not_running += 1
        except json.JSONDecodeError:
            if logger:
                logger.warning(f"kubectl get pods devolvió JSON inválido para {cluster_name}")
            return None, None
        return running, not_running
    except subprocess.TimeoutExpired:
        if logger:
            logger.warning(f"Timeout obteniendo pods para {cluster_name}")
        return None, None
    except Exception as e:
        if debug and logger:
            logger.warning(f"Pod count error: {e}")
        return None, None


def get_services_count(project_id: str, cluster_name: str, location: str, debug: bool = False, logger=None, skip_credentials: bool = False) -> Optional[int]:
    """Cuenta servicios con ClusterIP usando kubectl."""
    context_name = gke_context_name(project_id, location, cluster_name)
    try:
        creds_ok = ensure_gke_cluster_credentials(project_id, cluster_name, location, debug=debug, logger=logger)
        if not creds_ok:
            return None
        cmd = f'kubectl --context={context_name} get svc --all-namespaces --no-headers'
        result = run_kubectl_command(cmd, debug, logger, timeout=30, env=gke_kube_env(cluster_name, project_id))
        if not result:
            return None
        lines = result.strip().split('\n')
        services_with_ip = 0
        for line in lines:
            if not line.strip():
                continue
            parts = line.split()
            if len(parts) >= 4:
                cluster_ip = parts[3]
                if re.match(r'^(\d{1,3}\.){3}\d{1,3}$', cluster_ip):
                    services_with_ip += 1
        return services_with_ip
    except subprocess.TimeoutExpired:
        if logger:
            logger.warning(f"Timeout obteniendo services para {cluster_name}")
        return None
    except Exception as e:
        if debug and logger:
            logger.warning(f"Services count error: {e}")
        return None


def _pct_to_float(value) -> float:
    """'45%' -> 45.0; cualquier otro valor -> 0.0."""
    try:
        return float(str(value).replace("%", "").strip())
    except (TypeError, ValueError):
        return 0.0


def get_node_resources(project_id: str, cluster_name: str, location: str,
                       debug: bool = False, logger=None,
                       skip_credentials: bool = False) -> Optional[list]:
    """CPU/memoria por nodo del cluster (kubectl, kubeconfig aislado).

    Devuelve lista de dicts (name, zone, cpu/mem alloc/used/pct, pods_max)
    o None si el cluster no es accesible.
    """
    context_name = gke_context_name(project_id, location, cluster_name)
    env = gke_kube_env(cluster_name, project_id)
    try:
        if not skip_credentials and not ensure_gke_cluster_credentials(
                project_id, cluster_name, location, debug=debug, logger=logger):
            return None

        nodes_out = run_kubectl_command(
            f'kubectl --context={context_name} get nodes -o json',
            debug, logger, timeout=30, env=env)
        if not nodes_out:
            return None
        try:
            items = json.loads(nodes_out).get('items', [])
        except json.JSONDecodeError:
            return None

        top_out = run_kubectl_command(
            f'kubectl --context={context_name} top nodes --no-headers',
            debug, logger, timeout=30, env=env) or ''
        usage = {}
        for line in top_out.splitlines():
            parts = line.split()
            if len(parts) >= 5:
                usage[parts[0]] = {'cpu_used': parts[1], 'cpu_pct': parts[2],
                                   'mem_used': parts[3], 'mem_pct': parts[4]}

        rows = []
        for item in items:
            meta = item.get('metadata', {}) or {}
            alloc = item.get('status', {}).get('allocatable', {}) or {}
            name = meta.get('name', '')
            labels = meta.get('labels', {}) or {}
            u = usage.get(name, {})
            rows.append({
                'name': name,
                'zone': labels.get('topology.kubernetes.io/zone', 'N/A'),
                'cpu_alloc': alloc.get('cpu', 'N/A'),
                'cpu_used': u.get('cpu_used', 'N/A'),
                'cpu_pct': u.get('cpu_pct', 'N/A'),
                'mem_alloc': alloc.get('memory', 'N/A'),
                'mem_used': u.get('mem_used', 'N/A'),
                'mem_pct': u.get('mem_pct', 'N/A'),
                'pods_max': alloc.get('pods', 'N/A'),
            })
        return rows
    except Exception as e:
        if logger:
            logger.warning(f"get_node_resources {cluster_name}: {e}")
        return None


def _deployment_status(pod_phases: set, desired: int, ready: int) -> str:
    """Estado del deployment segun fases de pods (misma logica que opcion 2)."""
    if desired == 0:
        return "ScaledToZero"
    if ready == desired and pod_phases == {"Running"}:
        return "Running"
    if "Failed" in pod_phases:
        return "Degraded"
    if "Pending" in pod_phases and ready < desired:
        return "Progressing"
    if not pod_phases:
        return "Unknown"
    if "Unknown" in pod_phases:
        return "Unknown"
    return ",".join(sorted(pod_phases))


def get_deployments_summary(project_id: str, cluster_name: str, location: str,
                            debug: bool = False, logger=None,
                            skip_credentials: bool = False) -> Optional[list]:
    """Deployments del cluster: pods ready/desired, status y restarts.

    Usa `kubectl get deployments` + `kubectl get pods` con kubeconfig aislado;
    los restarts se suman de los pods que matchean el selector del deployment.
    Devuelve None si el cluster no es accesible.
    """
    context_name = gke_context_name(project_id, location, cluster_name)
    env = gke_kube_env(cluster_name, project_id)
    try:
        if not skip_credentials and not ensure_gke_cluster_credentials(
                project_id, cluster_name, location, debug=debug, logger=logger):
            return None

        deps_out = run_kubectl_command(
            f'kubectl --context={context_name} get deployments --all-namespaces -o json',
            debug, logger, timeout=30, env=env)
        if not deps_out:
            return None
        pods_out = run_kubectl_command(
            f'kubectl --context={context_name} get pods --all-namespaces -o json',
            debug, logger, timeout=30, env=env)

        try:
            deps = json.loads(deps_out).get('items', [])
            pods = json.loads(pods_out).get('items', []) if pods_out else []
        except json.JSONDecodeError:
            return None

        rows = []
        for dep in deps:
            meta = dep.get('metadata', {}) or {}
            spec = dep.get('spec', {}) or {}
            ns = meta.get('namespace', 'default')
            desired = spec.get('replicas') or 0
            sel = (spec.get('selector') or {}).get('matchLabels') or {}

            ready = 0
            restarts = 0
            phases = set()
            for pod in pods:
                pmeta = pod.get('metadata', {}) or {}
                if pmeta.get('namespace') != ns:
                    continue
                labels = pmeta.get('labels', {}) or {}
                if not sel or not all(labels.get(k) == v for k, v in sel.items()):
                    continue
                pstatus = pod.get('status', {}) or {}
                phases.add(pstatus.get('phase') or 'Unknown')
                for cond in pstatus.get('conditions') or []:
                    if cond.get('type') == 'Ready' and cond.get('status') == 'True':
                        ready += 1
                        break
                for cs in pstatus.get('containerStatuses') or []:
                    restarts += cs.get('restartCount') or 0

            rows.append({
                'namespace': ns,
                'deployment': meta.get('name', ''),
                'pods': f'{ready}/{desired}',
                'ready': ready,
                'desired': desired,
                'restarts': restarts,
                'status': _deployment_status(phases, desired, ready),
            })
        return rows
    except Exception as e:
        if logger:
            logger.warning(f"get_deployments_summary {cluster_name}: {e}")
        return None


def calculate_total_ips(cidr: str) -> int:
    """Calcula el total de IPs disponibles en un rango CIDR."""
    if not cidr or '/' not in cidr:
        return 0
    try:
        mask = int(cidr.split('/')[1])
        if mask < 0 or mask > 32:
            return 0
        return (2 ** (32 - mask)) - 2
    except (ValueError, IndexError):
        return 0


def get_utilization_status(pods_pct: float, services_pct: float):
    """Determina el estado de alerta basado en porcentajes de utilización."""
    alerts = []
    if services_pct > 90:
        alerts.append("[CRÍTICO] IPs de Servicios agotadas. No se pueden desplegar más Apps.")
    if pods_pct > 80:
        alerts.append("[WARNING] IPs de Pods cerca del límite.")
    if not alerts:
        alerts.append("[OK] Capacidad dentro de rangos normales.")
    if services_pct > 90:
        status = "CRITICAL"
        status_style = "red"
    elif pods_pct > 80:
        status = "WARNING"
        status_style = "yellow"
    else:
        status = "OK"
        status_style = "green"
    return status, status_style, alerts


def get_version_status(current_version, release_channel):
    """Determina el estado de la versión del cluster."""
    if not current_version:
        return "UNKNOWN"
    version_parts = current_version.split('.')
    if len(version_parts) >= 2:
        minor_version = int(version_parts[1]) if version_parts[1].isdigit() else 0
        if minor_version < 27:
            return "OUTDATED"
        elif minor_version < 29:
            return "UPDATE_AVAILABLE"
    if release_channel and release_channel.get('channel') == 'UNSPECIFIED':
        return "NO_CHANNEL"
    return "CURRENT"


def get_status_summary(cluster_status, version_status, autopilot):
    """Lógica de Semáforo SRE para Clusters GKE."""
    if cluster_status != 'RUNNING':
        return "[bold white on red] NOT RUNNING [/]"
    if version_status == 'OUTDATED':
        return "[bold white on red] OUTDATED [/]"
    if version_status == 'UPDATE_AVAILABLE':
        return "[bold black on yellow] UPDATE [/]"
    if version_status == 'NO_CHANNEL':
        return "[bold cyan] NO CHANNEL [/]"
    if autopilot:
        return "[bold green] AUTOPILOT ✨ [/]"
    return "[bold green] HEALTHY [/]"


def get_status_text(cluster_status, version_status, autopilot):
    """Retorna el estado en texto plano para exportación."""
    if cluster_status != 'RUNNING':
        return "NOT_RUNNING"
    if version_status == 'OUTDATED':
        return "OUTDATED"
    if version_status == 'UPDATE_AVAILABLE':
        return "UPDATE_AVAILABLE"
    if version_status == 'NO_CHANNEL':
        return "NO_CHANNEL"
    if autopilot:
        return "AUTOPILOT"
    return "HEALTHY"


def build_gke_cluster_enrichment(project_id: str, cluster: Dict[str, Any], debug: bool = False, logger=None) -> Dict[str, Any]:
    """Calcula metadatos adicionales de un cluster GKE para tablas de monitor."""
    cluster_name = cluster.get('name', 'UNKNOWN')
    location = cluster.get('location', 'N/A')
    current_version = cluster.get('currentMasterVersion', 'N/A')
    cluster_status = cluster.get('status', 'UNKNOWN')
    is_autopilot = cluster.get('autopilot', {}).get('enabled', False)
    release_channel = cluster.get('releaseChannel', {})
    channel_name = release_channel.get('channel', 'UNSPECIFIED') if release_channel else 'UNSPECIFIED'
    version_status = get_version_status(current_version, release_channel)
    status_text = get_status_text(cluster_status, version_status, is_autopilot)
    status_summary = get_status_summary(cluster_status, version_status, is_autopilot)

    # Obtener credenciales una sola vez por cluster (evita gcloud get-credentials duplicado)
    ensure_gke_cluster_credentials(project_id, cluster_name, location, debug=debug, logger=logger)

    # Ejecutar las 5 consultas (pods, red, servicios, nodos, deployments) en paralelo
    with ThreadPoolExecutor(max_workers=5) as executor:
        fut_pods = executor.submit(get_pod_count, project_id, cluster_name, location, debug, logger, True)
        fut_network = executor.submit(get_cluster_network_info, project_id, cluster_name, location, debug, logger)
        fut_services = executor.submit(get_services_count, project_id, cluster_name, location, debug, logger, True)
        fut_nodes = executor.submit(get_node_resources, project_id, cluster_name, location, debug, logger, True)
        fut_deploys = executor.submit(get_deployments_summary, project_id, cluster_name, location, debug, logger, True)
        pods_running, pods_not_running = fut_pods.result()
        network_info = fut_network.result()
        services_used = fut_services.result()
        try:
            nodes = fut_nodes.result()
        except Exception:
            nodes = None
        try:
            deployments = fut_deploys.result()
        except Exception:
            deployments = None

    nodes = nodes or []
    deployments = deployments or []
    nodes_cpu_high = sum(1 for n in nodes if _pct_to_float(n.get('cpu_pct')) > 80)
    nodes_mem_high = sum(1 for n in nodes if _pct_to_float(n.get('mem_pct')) > 80)
    deploy_restarts_high = sum(1 for d in deployments if (d.get('restarts') or 0) > 10)
    deploy_restarts_warn = sum(1 for d in deployments if 4 < (d.get('restarts') or 0) <= 10)

    pods_cidr = network_info.get('pods_cidr', 'N/A') if network_info else 'N/A'
    services_cidr = network_info.get('services_cidr', 'N/A') if network_info else 'N/A'
    subnet = network_info.get('subnet', 'N/A') if network_info else 'N/A'

    pods_total = calculate_total_ips(pods_cidr)
    services_total = calculate_total_ips(services_cidr)
    pods_used = pods_running if pods_running is not None else 0
    services_used_count = services_used if services_used is not None else 0
    pods_pct = (pods_used / pods_total * 100) if pods_total > 0 else 0.0
    services_pct = (services_used_count / services_total * 100) if services_total > 0 else 0.0
    ip_status, ip_status_style, _ = get_utilization_status(pods_pct, services_pct)

    return {
        'cluster_name': cluster_name,
        'location': location,
        'release_channel': channel_name,
        'autopilot': is_autopilot,
        'master_version': current_version,
        'version_status': version_status,
        'status_text': status_text,
        'status_summary': status_summary,
        'pods_running': pods_running if pods_running is not None else 'N/A',
        'pods_not_running': pods_not_running if pods_not_running is not None else 'N/A',
        'pods_used': pods_used,
        'pods_total': pods_total,
        'pods_pct': pods_pct,
        'services_used': services_used_count,
        'services_total': services_total,
        'services_pct': services_pct,
        'pods_cidr': pods_cidr,
        'services_cidr': services_cidr,
        'subnet': subnet,
        'ip_status': ip_status,
        'ip_status_style': ip_status_style,
        'nodes': nodes,
        'nodes_count': len(nodes),
        'nodes_cpu_high': nodes_cpu_high,
        'nodes_mem_high': nodes_mem_high,
        'deployments': deployments,
        'deploy_total': len(deployments),
        'deploy_restarts_high': deploy_restarts_high,
        'deploy_restarts_warn': deploy_restarts_warn,
    }


def create_consolidated_detailed_tables(all_data: Dict[str, Dict[str, Any]], console, logger=None) -> Optional[List[Dict[str, str]]]:
    """Crea y muestra tablas detalladas consolidadas de múltiples proyectos
    con columna de proyecto. Devuelve los work items del plan de trabajo
    (None si no se ejecutó el renderizado detallado)."""
    if not RICH_AVAILABLE or not console:
        return None
    
    # Tabla resumen de Servicios Habilitados por proyecto
    service_summary = []
    for project_id, data in all_data.items():
        services = data.get('services', [])
        enabled = sum(1 for svc in services if svc.get('state', 'ENABLED') == 'ENABLED')
        total = len(services)
        if enabled == total:
            estado = "[green]✅ Todos habilitados[/]"
        elif enabled > 0:
            estado = f"[yellow]⚠️ {total - enabled} con estado distinto[/]"
        else:
            estado = "[red]❌ Sin servicios[/]"
        service_summary.append((project_id, str(enabled), estado))

    if service_summary:
        table = Table(title="📌 Servicios Habilitados (Resumen)", box=box.ROUNDED)
        table.add_column("Proyecto", style="magenta")
        table.add_column("Habilitados", style="cyan", justify="right")
        table.add_column("Estado", style="green")
        for project, count, estado in service_summary:
            table.add_row(project, count, estado)
        total_services = sum(int(s[1]) for s in service_summary)
        table.add_row("[bold]TOTAL[/]", f"[bold]{total_services}[/]", "")
        console.print(table)
        console.print()
    
    # Tabla consolidada de Clusters GKE con métricas de uso (Fase 2)
    all_clusters = []
    all_network_capacity = []
    all_nodes = []
    all_deploy_attention = []
    all_deploy_restarts = []   # solo deployments con restarts > 0
    total_deployments = 0
    gke_metrics_all = {}
    # (gke_extra, health_status) por proyecto → tabla '🩺 Salud GKE'
    project_gke_rows: Dict[str, List] = {}
    
    # Obtener métricas de uso para todos los clusters en paralelo (Fase 2)
    if MONITORING_AVAILABLE:
        all_clusters_list = []
        for project_id, data in all_data.items():
            clusters = data.get('gke_clusters', [])
            for cluster in clusters:
                all_clusters_list.append({
                    'project_id': project_id,
                    'name': cluster.get('name'),
                    'location': cluster.get('location')
                })
        
        if all_clusters_list:
            if logger:
                logger.info(f"Obteniendo métricas de {len(all_clusters_list)} clusters GKE en paralelo...")
            with ThreadPoolExecutor(max_workers=min(6, len(all_clusters_list))) as executor:
                futures = {
                    executor.submit(
                        get_gke_metrics_parallel,
                        ci['project_id'],
                        [{'name': ci['name'], 'location': ci['location']}],
                        1,
                        logger
                    ): ci
                    for ci in all_clusters_list
                }
                for fut in as_completed(futures):
                    try:
                        gke_metrics_all.update(fut.result())
                    except Exception as e:
                        ci = futures[fut]
                        if logger:
                            logger.warning(f"Error obteniendo métricas de {ci.get('name', 'N/A')}: {e}")
    
    # Pre-calcular enriquecimientos de clusters GKE en paralelo (opciones 13 y 14)
    all_cluster_keys = []
    for project_id, data in all_data.items():
        for cluster in data.get('gke_clusters', []):
            all_cluster_keys.append((project_id, cluster))
    gke_extras = {}
    if all_cluster_keys:
        if logger:
            logger.info(f"Pre-calculando enriquecimiento de {len(all_cluster_keys)} clusters GKE en paralelo...")
        with ThreadPoolExecutor(max_workers=min(6, len(all_cluster_keys))) as executor:
            futures = {
                executor.submit(build_gke_cluster_enrichment, pid, cl, False, logger): (pid, cl)
                for pid, cl in all_cluster_keys
            }
            for fut in as_completed(futures):
                pid, cl = futures[fut]
                try:
                    gke_extras[(pid, cl.get('name', 'N/A'))] = fut.result()
                except Exception as e:
                    if logger:
                        logger.warning(f"Error enriqueciendo cluster {cl.get('name', 'UNKNOWN')}: {e}")
    
    for project_id, data in all_data.items():
        clusters = data.get('gke_clusters', [])
        for cluster in clusters:
            node_count = cluster.get('currentNodeCount', 0)
            cluster_name = cluster.get('name', 'N/A')
            
            # Obtener métricas de uso Y capacidad (Fase 2)
            metrics = gke_metrics_all.get(cluster_name, {})
            cpu_used_percent = metrics.get('cpu_used_percent')
            memory_used_percent = metrics.get('memory_used_percent')
            cpu_total = metrics.get('cpu_total')
            memory_total_gb = metrics.get('memory_total_gb')
            
            # Formatear CPU y Memoria Total desde métricas
            cpu_str = f"{int(cpu_total)} vCPU" if cpu_total and cpu_total > 0 else "N/A"
            memory_str = f"{int(memory_total_gb)} GB" if memory_total_gb and memory_total_gb > 0 else "N/A"
            
            # Formatear uso
            cpu_used = format_percentage(cpu_used_percent)
            memory_used = format_percentage(memory_used_percent)
            
            # Enriquecer con datos de opciones 13 y 14 (pre-calculado en paralelo)
            gke_extra = gke_extras.get((project_id, cluster_name), {})
            if not gke_extra:
                gke_extra = build_gke_cluster_enrichment(project_id, cluster, debug=False, logger=logger)

            # Calcular estado de salud basado en umbrales y pods
            health_status = get_health_status(
                cpu_used_percent, memory_used_percent,
                pods_running=gke_extra.get('pods_running'),
                pods_not_running=gke_extra.get('pods_not_running')
            )
            project_gke_rows.setdefault(project_id, []).append(
                (gke_extra, health_status))
            
            # Formatear Version Status con color
            version_status = gke_extra['version_status']
            if version_status == 'OUTDATED':
                version_status_fmt = f"[red]{version_status}[/]"
            elif version_status == 'UPDATE_AVAILABLE':
                version_status_fmt = f"[yellow]{version_status}[/]"
            elif version_status == 'NO_CHANNEL':
                version_status_fmt = f"[cyan]{version_status}[/]"
            else:
                version_status_fmt = f"[green]{version_status}[/]"
            
            # Formatear conteo de pods
            pods_fmt = str(gke_extra['pods_running']) if gke_extra['pods_running'] != 'N/A' else 'N/A'
            not_running_fmt = str(gke_extra['pods_not_running']) if gke_extra['pods_not_running'] != 'N/A' else 'N/A'
            if not_running_fmt != 'N/A' and gke_extra['pods_not_running'] and int(gke_extra['pods_not_running']) > 0:
                not_running_fmt = f"[red]{not_running_fmt}[/]"
            
            # Formatear IPs de pods y servicios con color de semaforo segun porcentaje
            if gke_extra['pods_total'] > 0:
                pods_pct_val = gke_extra['pods_pct']
                pods_ip_str = f"{gke_extra['pods_used']}/{gke_extra['pods_total']} ({pods_pct_val:.2f}%)"
                if pods_pct_val > 90:
                    pods_ip_fmt = f"[red]{pods_ip_str}[/]"
                elif pods_pct_val > 80:
                    pods_ip_fmt = f"[yellow]{pods_ip_str}[/]"
                else:
                    pods_ip_fmt = f"[green]{pods_ip_str}[/]"
            else:
                pods_ip_fmt = "N/A"
            if gke_extra['services_total'] > 0:
                svcs_pct_val = gke_extra['services_pct']
                services_ip_str = f"{gke_extra['services_used']}/{gke_extra['services_total']} ({svcs_pct_val:.2f}%)"
                if svcs_pct_val > 90:
                    services_ip_fmt = f"[red]{services_ip_str}[/]"
                elif svcs_pct_val > 80:
                    services_ip_fmt = f"[yellow]{services_ip_str}[/]"
                else:
                    services_ip_fmt = f"[green]{services_ip_str}[/]"
            else:
                services_ip_fmt = "N/A"
            
            ip_status_fmt = f"[{gke_extra['ip_status_style']}]{gke_extra['ip_status']}[/{gke_extra['ip_status_style']}]"
            autopilot_fmt = "✓" if gke_extra['autopilot'] else ""
            
            all_clusters.append((
                project_id,
                cluster_name[:30],
                gke_extra['location'],
                cpu_str,
                memory_str,
                cpu_used,
                memory_used,
                gke_extra['release_channel'],
                autopilot_fmt,
                gke_extra['master_version'][:15],
                version_status_fmt,
                pods_fmt,
                not_running_fmt,
                health_status,
                gke_extra['status_summary']
            ))
            
            all_network_capacity.append((
                project_id,
                cluster_name[:30],
                gke_extra['location'],
                gke_extra['subnet'][:40],
                gke_extra['pods_cidr'],
                gke_extra['services_cidr'],
                pods_ip_fmt,
                services_ip_fmt,
                ip_status_fmt
            ))

            # Nodos del cluster (opcion 24)
            for node in gke_extra.get('nodes', []) or []:
                cpu_pct = _pct_to_float(node.get('cpu_pct'))
                mem_pct = _pct_to_float(node.get('mem_pct'))
                cpu_pct_fmt = node.get('cpu_pct', 'N/A')
                mem_pct_fmt = node.get('mem_pct', 'N/A')
                if cpu_pct > 80:
                    cpu_pct_fmt = f"[red]{cpu_pct_fmt}[/]"
                elif cpu_pct > 50:
                    cpu_pct_fmt = f"[yellow]{cpu_pct_fmt}[/]"
                if mem_pct > 80:
                    mem_pct_fmt = f"[red]{mem_pct_fmt}[/]"
                elif mem_pct > 50:
                    mem_pct_fmt = f"[yellow]{mem_pct_fmt}[/]"
                all_nodes.append((
                    project_id,
                    cluster_name[:25],
                    node.get('name', '')[:38],
                    node.get('zone', 'N/A'),
                    str(node.get('cpu_alloc', 'N/A')),
                    str(node.get('cpu_used', 'N/A')),
                    cpu_pct_fmt,
                    str(node.get('mem_alloc', 'N/A')),
                    str(node.get('mem_used', 'N/A')),
                    mem_pct_fmt,
                    str(node.get('pods_max', 'N/A')),
                ))

            # Deployments que requieren atencion (opcion 2)
            deployments = gke_extra.get('deployments', []) or []
            total_deployments += len(deployments)
            for dep in deployments:
                restarts = dep.get('restarts') or 0
                dep_status = dep.get('status', 'Unknown')
                if restarts == 0 and dep_status == 'Running':
                    continue
                if restarts > 10:
                    restarts_fmt = f"[white on red]{restarts}[/]"
                elif restarts > 4:
                    restarts_fmt = f"[black on yellow]{restarts}[/]"
                else:
                    restarts_fmt = str(restarts)
                dep_status_styles = {
                    'Running': 'green',
                    'Degraded': 'red',
                    'Progressing': 'yellow',
                    'ScaledToZero': 'cyan',
                    'Unknown': 'red',
                }
                dep_status_style = dep_status_styles.get(dep_status)
                dep_status_fmt = f"[{dep_status_style}]{dep_status}[/{dep_status_style}]" if dep_status_style else dep_status
                all_deploy_attention.append((
                    project_id,
                    cluster_name[:25],
                    dep.get('namespace', 'default'),
                    dep.get('deployment', '')[:40],
                    dep.get('pods', '0/0'),
                    restarts_fmt,
                    dep_status_fmt,
                ))
                if restarts > 0:
                    all_deploy_restarts.append((
                        project_id,
                        cluster_name[:25],
                        dep.get('namespace', 'default'),
                        dep.get('deployment', '')[:40],
                        dep.get('pods', '0/0'),
                        restarts,
                        restarts_fmt,
                        dep_status_fmt,
                    ))
    
    if all_clusters:
        table = Table(title="☸️  Clusters GKE", box=box.ROUNDED)
        table.add_column("PROYECTO", style="magenta")
        table.add_column("CLUSTER", style="cyan")
        table.add_column("UBICACION", style="yellow")
        table.add_column("CPU TOTAL", style="cyan", justify="right")
        table.add_column("MEMORIA TOTAL", style="cyan", justify="right")
        table.add_column("CPU PROM.", style="yellow", justify="right")
        table.add_column("MEMORIA PROM.", style="yellow", justify="right")
        table.add_column("RELEASE CHANNEL", style="magenta", justify="center")
        table.add_column("AUTOPILOT", style="cyan", justify="center")
        table.add_column("MASTER VERSION", style="yellow")
        table.add_column("VERSION STATUS", style="white", justify="center")
        table.add_column("PODS", style="cyan", justify="right")
        table.add_column("NOT RUNNING", style="red", justify="right")
        table.add_column("ESTADO", style="white", justify="center")
        table.add_column("STATUS SUMMARY", style="green", justify="center")
        for row in all_clusters:
            table.add_row(*row)
        console.print(table)
        console.print()

    # Tabla de recursos por nodo GKE (opcion 24)
    if all_nodes:
        table = Table(title="🖥️  Nodos GKE", box=box.ROUNDED)
        table.add_column("PROYECTO", style="magenta")
        table.add_column("CLUSTER", style="cyan")
        table.add_column("NODO", style="yellow")
        table.add_column("ZONA", style="magenta")
        table.add_column("CPU", style="cyan", justify="right")
        table.add_column("CPU USADO", style="cyan", justify="right")
        table.add_column("CPU %", style="yellow", justify="right")
        table.add_column("MEMORIA", style="cyan", justify="right")
        table.add_column("MEM USADO", style="cyan", justify="right")
        table.add_column("MEM %", style="yellow", justify="right")
        table.add_column("PODS MAX", style="blue", justify="right")
        for row in all_nodes:
            table.add_row(*row)
        console.print(table)
        console.print()

    # Deployments GKE que requieren atencion (opcion 2)
    if total_deployments:
        if all_deploy_attention:
            table = Table(
                title=f"🚀 Deployments GKE — atención requerida ({len(all_deploy_attention)} de {total_deployments})",
                box=box.ROUNDED)
            table.add_column("PROYECTO", style="magenta")
            table.add_column("CLUSTER", style="cyan")
            table.add_column("NAMESPACE", style="yellow")
            table.add_column("DEPLOYMENT", style="cyan")
            table.add_column("PODS", style="blue", justify="center")
            table.add_column("RESTARTS", style="red", justify="right")
            table.add_column("STATUS", justify="center")
            for row in all_deploy_attention:
                table.add_row(*row)
            console.print(table)
        else:
            console.print(f"[green]✓ {total_deployments} deployments GKE en ejecución sin restarts ni incidencias[/green]")
        console.print()

    # Tabla de Capacidad de Red de Clusters GKE
    if all_network_capacity:
        table = Table(title="🌐 Capacidad de Red de Clusters GKE", box=box.ROUNDED)
        table.add_column("PROYECTO", style="magenta")
        table.add_column("CLUSTER", style="cyan")
        table.add_column("UBICACION", style="yellow")
        table.add_column("SUBRED", style="magenta")
        table.add_column("CIDR PODS", style="cyan")
        table.add_column("CIDR SERVICES", style="cyan")
        table.add_column("PODs USADAS/TOTAL/%", style="blue", justify="right")
        table.add_column("SVCS USADAS/TOTAL/%", style="blue", justify="right")
        table.add_column("ESTADO", style="green", justify="center")
        for row in all_network_capacity:
            table.add_row(*row)
        console.print(table)
        console.print()
    
    # Tabla consolidada de Cloud SQL
    all_sql = []
    sql_db_counts = {}
    sql_tasks = []
    for project_id, data in all_data.items():
        sql_instances = data.get('sql_instances', [])
        for instance in sql_instances[:10]:
            inst_name = instance.get('name', 'N/A')
            sql_tasks.append((project_id, inst_name))

    # Preferir los conteos ya recolectados en process_project; solo consultar
    # lazily los que falten (p. ej. datos que no pasaron por ese flujo).
    sql_db_counts = {}
    missing_tasks = []
    for pid, iname in sql_tasks:
        cached = all_data.get(pid, {}).get('sql_db_counts', {}).get(iname)
        if cached is not None:
            sql_db_counts[(pid, iname)] = cached
        else:
            missing_tasks.append((pid, iname))

    if missing_tasks:
        if logger:
            logger.info(f"Obteniendo conteo de bases de datos de {len(missing_tasks)} instancias Cloud SQL en paralelo...")
        with ThreadPoolExecutor(max_workers=min(10, len(missing_tasks))) as executor:
            futures = {
                executor.submit(get_cloud_sql_database_count, pid, iname, False, None, logger): (pid, iname)
                for pid, iname in missing_tasks
            }
            for fut in as_completed(futures):
                pid, iname = futures[fut]
                try:
                    sql_db_counts[(pid, iname)] = fut.result()
                except Exception as e:
                    if logger:
                        logger.warning(f"Error obteniendo BDs de {iname}: {e}")
                    sql_db_counts[(pid, iname)] = "N/A"

    for project_id, data in all_data.items():
        sql_instances = data.get('sql_instances', [])
        for instance in sql_instances[:10]:
            disk = instance.get('settings', {}).get('dataDiskSizeGb', 'N/A')
            inst_name = instance.get('name', 'N/A')
            db_count = sql_db_counts.get((project_id, inst_name), "N/A")
            all_sql.append((
                project_id,
                inst_name[:30],
                format_status_color(instance.get('state', 'N/A')),
                instance.get('databaseVersion', 'N/A')[:20],
                instance.get('settings', {}).get('tier', 'N/A')[:20],
                str(disk),
                db_count
            ))

    if all_sql:
        table = Table(title="🗄️  Instancias Cloud SQL", box=box.ROUNDED)
        table.add_column("Proyecto", style="magenta")
        table.add_column("Nombre", style="cyan")
        table.add_column("Estado", style="green")
        table.add_column("Versión", style="yellow")
        table.add_column("Tier", style="magenta")
        table.add_column("Disco (GB)", style="blue", justify="right")
        table.add_column("BDs", style="cyan", justify="right")
        for row in all_sql:
            table.add_row(*row)
        console.print(table)
        console.print()
    
    # Tabla consolidada de Compute Engine
    all_compute = []

    for project_id, data in all_data.items():
        compute_instances = data.get('compute_instances', [])
        for vm in compute_instances:
            machine = vm.get('machineType', '').split('/')[-1] if vm.get('machineType') else 'N/A'
            zone = vm.get('zone', '').split('/')[-1] if vm.get('zone') else 'N/A'
            
            # Obtener especificaciones de CPU y Memoria
            specs = get_machine_specs(machine)
            cpu_str = str(int(specs.get('cpu', 0))) if specs.get('cpu', 0) > 0 else "N/A"
            memory_str = f"{int(specs.get('memory', 0))} GB" if specs.get('memory', 0) > 0 else "N/A"
            
            # Obtener disco raíz
            disks = vm.get('disks', [])
            disk_size = "N/A"
            if disks:
                boot_disk = next((d for d in disks if d.get('boot', False)), disks[0])
                disk_gb = boot_disk.get('diskSizeGb') or boot_disk.get('sizeGb') or 'N/A'
                disk_size = f"{disk_gb} GB" if disk_gb != 'N/A' else "N/A"
            
            all_compute.append((
                project_id,
                vm.get('name', 'N/A'),
                machine,
                zone,
                cpu_str,
                memory_str,
                disk_size,
                format_status_color(vm.get('status', 'N/A'))
            ))
    
    if all_compute:
        table = Table(title="💻 Instancias Compute Engine", box=box.ROUNDED)
        table.add_column("Proyecto", style="magenta")
        table.add_column("Nombre", style="cyan")
        table.add_column("Tipo", style="yellow")
        table.add_column("Zona", style="magenta")
        table.add_column("CPUs", style="cyan", justify="right")
        table.add_column("Memoria", style="cyan", justify="right")
        table.add_column("Disco Raíz", style="cyan", justify="right")
        table.add_column("Estado", style="green")
        for row in all_compute:
            table.add_row(*row)
        console.print(table)
        console.print()
    
    # Tabla consolidada de Cloud Run con info + métricas
    all_run = []
    cloudrun_metrics_all = {}
    
    # Obtener métricas de Cloud Run en paralelo
    if MONITORING_AVAILABLE:
        for project_id, data in all_data.items():
            run_services = data.get('cloud_run', [])
            svc_list = []
            for svc in run_services:
                metadata = svc.get('metadata', {})
                name = metadata.get('name', '')
                region = metadata.get('namespace', '').split('--')[0] if metadata.get('namespace') else ''
                if name and region:
                    svc_list.append({'name': name, 'region': region})
            if svc_list:
                metrics = get_cloud_run_metrics_parallel(
                    project_id, svc_list, max_workers=6, logger=logger
                )
                cloudrun_metrics_all.update(metrics)
    
    for project_id, data in all_data.items():
        run_services = data.get('cloud_run', [])
        for svc in run_services:
            metadata = svc.get('metadata', {})
            spec = svc.get('spec', {})
            template = spec.get('template', {})
            containers = template.get('spec', {}).get('containers', [])
            annotations = metadata.get('annotations', {})
            template_annotations = (template.get('metadata') or {}).get('annotations', {})
            
            name = metadata.get('name', 'N/A')
            region = metadata.get('namespace', 'N/A')
            url = svc.get('status', {}).get('url', 'N/A')
            if url and url != 'N/A':
                url = url.replace('https://', '')[:50]
            
            concurrency = template.get('spec', {}).get('containerConcurrency', 'N/A')
            
            # CPU y memoria limits
            cpu_limit = 'N/A'
            mem_limit = 'N/A'
            if containers:
                limits = containers[0].get('resources', {}).get('limits', {})
                cpu_limit = limits.get('cpu', 'N/A')
                mem_limit = limits.get('memory', 'N/A')
            
            ingress = annotations.get('run.googleapis.com/ingress', 'all')
            
            # VPC connector
            vpc = (template_annotations.get('run.googleapis.com/vpc-access-connector')
                   or annotations.get('run.googleapis.com/vpc-access-connector')
                   or 'N/A')
            if vpc != 'N/A' and '/' in str(vpc):
                vpc = str(vpc).split('/')[-1]
            
            # Estado: grave si tiene URL publica (ingress=all)
            if ingress == 'all' and url and url != 'N/A':
                run_status = format_status_color('PUBLIC_URL')
            elif ingress in ('internal', 'internal-and-cloud-load-balancing'):
                run_status = format_status_color('INTERNAL')
            else:
                run_status = format_status_color('ACTIVE')
            
            all_run.append((
                project_id,
                name[:40],
                region[:20],
                url,
                str(concurrency),
                cpu_limit,
                mem_limit,
                ingress,
                vpc[:30] if vpc != 'N/A' else 'N/A',
                run_status
            ))
    
    if all_run:
        table = Table(title="🚀 Servicios Cloud Run", box=box.ROUNDED, show_lines=False)
        table.add_column("Proyecto", style="magenta", no_wrap=False)
        table.add_column("Nombre", style="cyan", no_wrap=False)
        table.add_column("Región", style="yellow")
        table.add_column("URL", style="blue", no_wrap=False)
        table.add_column("Conc.", style="white", justify="right")
        table.add_column("CPU Lim", style="white", justify="right")
        table.add_column("Mem Lim", style="white", justify="right")
        table.add_column("Ingress", style="white")
        table.add_column("VPC", style="magenta")
        table.add_column("Estado", style="green", justify="center")
        for row in all_run:
            table.add_row(*row)
        console.print(table)
        console.print()
    
    # Tabla consolidada de Pub/Sub
    all_topics = []
    for project_id, data in all_data.items():
        topics = data.get('pubsub_topics', [])
        for topic in topics:
            name = topic.get('name', '').split('/')[-1] if topic.get('name') else 'N/A'
            all_topics.append((project_id, name, "✅ Activo"))
    
    if all_topics:
        table = Table(title="📬 Topics Pub/Sub", box=box.ROUNDED)
        table.add_column("Proyecto", style="magenta")
        table.add_column("Nombre", style="cyan")
        table.add_column("Estado", style="green")
        for row in all_topics:
            table.add_row(*row)
        console.print(table)
        console.print()

    # Tabla consolidada de salud GKE por proyecto — agrega los datos
    # enriquecidos de los clusters (pods, deploys atención, nodos altos,
    # peor % IPs, salud peor) sin llamadas API adicionales.
    if project_gke_rows:
        project_health = {
            pid: aggregate_gke_project_health(rows)
            for pid, rows in project_gke_rows.items()}
        console.print(create_consolidated_gke_health_table(project_health))
        console.print()

    # 🔄 Deployments/pods con reinicios — antes del plan de trabajo.
    # Reusa los datos ya recolectados (sin nuevas consultas); ordenado
    # de mayor a menor número de restarts.
    if all_deploy_restarts:
        console.print(create_gke_restarts_table(all_deploy_restarts))
        console.print()

    # 📋 Plan de Trabajo — consolida los hallazgos accionables de todas
    # las tablas (NOT RUNNING, PUBLIC, STOPPED, advertencias GKE).
    work_items = collect_work_items(all_data, project_gke_rows)
    if work_items:
        counts = work_items_summary(work_items)
        console.print(create_work_planning_table(work_items))
        resumen = " | ".join(
            f"{_SEVERITY_LABEL[s]}: {n}" for s, n in counts.items() if n)
        console.print(f"[dim]   Total hallazgos: {len(work_items)} — {resumen}[/]")
    else:
        console.print("[green]📋 PLAN DE TRABAJO: ✅ Sin hallazgos — "
                      "todos los recursos saludables.[/]")
    console.print()
    return work_items


def print_consolidated_report(all_data: Dict[str, Dict[str, Any]], console, skipped_projects: Optional[List[str]] = None) -> None:
    """Imprime el reporte consolidado usando Rich Tables cuando está disponible."""
    now_local = datetime.now()

    if RICH_AVAILABLE and console:
        console.print()
        console.print(f"[bold cyan]📊 REPORTE CONSOLIDADO DE MONITOREO GCP - {len(all_data)} proyecto(s)[/]")
        console.print(f"[dim]🕐 Fecha: {now_local.strftime('%Y-%m-%d %H:%M:%S')} | 📦 Versión: {__version__}[/]")
        console.print()

        # Tabla de resumen por proyecto
        table = Table(title="📌 Resumen por Proyecto", box=box.ROUNDED, show_lines=True)
        table.add_column("Proyecto", style="magenta", no_wrap=False)
        table.add_column("Servicios", style="cyan", justify="right")
        table.add_column("GKE", style="cyan", justify="right")
        table.add_column("Cloud SQL", style="cyan", justify="right")
        table.add_column("Compute", style="cyan", justify="right")
        table.add_column("Cloud Run", style="cyan", justify="right")
        table.add_column("Pub/Sub", style="cyan", justify="right")
        table.add_column("Total", style="bold yellow", justify="right")

        for project_id, data in all_data.items():
            services = len(data.get('services', []))
            gke = len(data.get('gke_clusters', []))
            sql = len(data.get('sql_instances', []))
            compute = len(data.get('compute_instances', []))
            cloud_run = len(data.get('cloud_run', []))
            pubsub = len(data.get('pubsub_topics', []))
            total = services + gke + sql + compute + cloud_run + pubsub
            table.add_row(project_id, str(services), str(gke), str(sql),
                          str(compute), str(cloud_run), str(pubsub), str(total))

        # Fila de totales
        t_srv = sum(len(d.get('services', [])) for d in all_data.values())
        t_gke = sum(len(d.get('gke_clusters', [])) for d in all_data.values())
        t_sql = sum(len(d.get('sql_instances', [])) for d in all_data.values())
        t_cmp = sum(len(d.get('compute_instances', [])) for d in all_data.values())
        t_run = sum(len(d.get('cloud_run', [])) for d in all_data.values())
        t_pub = sum(len(d.get('pubsub_topics', [])) for d in all_data.values())
        t_all = t_srv + t_gke + t_sql + t_cmp + t_run + t_pub
        table.add_row("[bold]TOTAL[/]", f"[bold]{t_srv}[/]", f"[bold]{t_gke}[/]",
                       f"[bold]{t_sql}[/]", f"[bold]{t_cmp}[/]", f"[bold]{t_run}[/]",
                       f"[bold]{t_pub}[/]", f"[bold]{t_all}[/]")

        console.print(table)

        # Proyectos omitidos
        if skipped_projects:
            console.print()
            skip_table = Table(title=f"⚠️  Proyectos Omitidos ({len(skipped_projects)})", box=box.ROUNDED)
            skip_table.add_column("Proyecto", style="yellow")
            skip_table.add_column("Motivo", style="red")
            for pid in skipped_projects:
                skip_table.add_row(pid, "Sin acceso")
            console.print(skip_table)

        console.print()
    else:
        print(generate_consolidated_report(all_data, skipped_projects))


def generate_consolidated_report(all_data: Dict[str, Dict[str, Any]], skipped_projects: Optional[List[str]] = None, work_items: Optional[List[Dict[str, str]]] = None) -> str:
    """Genera un reporte consolidado simplificado para todos los proyectos."""
    lines = []
    now_local = datetime.now()

    lines.append("=" * 80)
    lines.append(f"📊 REPORTE CONSOLIDADO DE MONITOREO GCP - {len(all_data)} proyecto(s)")
    lines.append(f"🕐 Fecha: {now_local.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"📦 Versión: {__version__}")
    lines.append("=" * 80)
    lines.append("")

    # Resumen por proyecto
    lines.append("📌 RESUMEN POR PROYECTO:")
    lines.append("-" * 80)
    for project_id, data in all_data.items():
        services = len(data.get('services', []))
        gke = len(data.get('gke_clusters', []))
        sql = len(data.get('sql_instances', []))
        compute = len(data.get('compute_instances', []))
        cloud_run = len(data.get('cloud_run', []))
        pubsub = len(data.get('pubsub_topics', []))
        total = services + gke + sql + compute + cloud_run + pubsub
        lines.append(f"  📦 {project_id}")
        lines.append(f"     Servicios: {services} | GKE: {gke} | Cloud SQL: {sql} | "
                      f"Compute: {compute} | Cloud Run: {cloud_run} | Pub/Sub: {pubsub}")
        lines.append(f"     Total recursos: {total}")
        lines.append("")

    # Proyectos omitidos
    if skipped_projects:
        lines.append(f"⚠️  PROYECTOS OMITIDOS ({len(skipped_projects)}):")
        lines.append("-" * 80)
        for pid in skipped_projects:
            lines.append(f"  • {pid} (sin acceso)")
        lines.append("")

    # Totales consolidados
    total_services = sum(len(d.get('services', [])) for d in all_data.values())
    total_gke = sum(len(d.get('gke_clusters', [])) for d in all_data.values())
    total_sql = sum(len(d.get('sql_instances', [])) for d in all_data.values())
    total_compute = sum(len(d.get('compute_instances', [])) for d in all_data.values())
    total_run = sum(len(d.get('cloud_run', [])) for d in all_data.values())
    total_pubsub = sum(len(d.get('pubsub_topics', [])) for d in all_data.values())
    grand_total = total_services + total_gke + total_sql + total_compute + total_run + total_pubsub

    lines.append("📊 TOTALES CONSOLIDADOS:")
    lines.append("-" * 80)
    lines.append(f"  Proyectos procesados: {len(all_data)}")
    lines.append(f"  Servicios habilitados: {total_services}")
    lines.append(f"  Clusters GKE: {total_gke}")
    lines.append(f"  Instancias Cloud SQL: {total_sql}")
    lines.append(f"  Instancias Compute Engine: {total_compute}")
    lines.append(f"  Servicios Cloud Run: {total_run}")
    lines.append(f"  Topics Pub/Sub: {total_pubsub}")
    lines.append(f"  ─────────────────────────")
    lines.append(f"  TOTAL recursos: {grand_total}")
    lines.append("")

    # Plan de trabajo — hallazgos accionables ordenados por severidad
    if work_items is not None:
        lines.append("📋 PLAN DE TRABAJO (WORK PLANNING):")
        lines.append("-" * 80)
        if work_items:
            counts = work_items_summary(work_items)
            resumen = " | ".join(
                f"{_SEVERITY_LABEL[s]} {n}" for s, n in counts.items() if n)
            lines.append(f"  Hallazgos: {len(work_items)} — {resumen}")
            lines.append("")
            for n, i in enumerate(work_items, 1):
                lines.append(
                    f"  {n:>2}. {_SEVERITY_LABEL.get(i['severity'], i['severity'])}"
                    f" | {i['project']} | {i['area']} | {i['resource']}")
                lines.append(f"      Hallazgo: {i['finding']}")
                lines.append(f"      Acción:   {i['action']}")
        else:
            lines.append("  ✅ Sin hallazgos — todos los recursos saludables.")
        lines.append("")

    lines.append("=" * 80)
    return "\n".join(lines)


def generate_report(project_id: str, data: Dict[str, Any]) -> str:
    """Genera el reporte como string."""
    lines = []
    now_local = datetime.now()
    
    lines.append("=" * 80)
    lines.append(f"📊 REPORTE DE MONITOREO GCP - Proyecto: {project_id}")
    lines.append(f"🕐 Fecha: {now_local.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"📦 Versión: {__version__}")
    lines.append("=" * 80)
    lines.append("")

    # Servicios habilitados
    services = data.get('services', [])
    lines.append("📌 SERVICIOS HABILITADOS:")
    lines.append("-" * 80)
    lines.append(f"✅ {len(services)} servicios activos en el proyecto")
    if services and len(services) <= 20:
        for svc in services[:10]:
            name = svc.get('config', {}).get('title', svc.get('name', 'N/A'))
            lines.append(f"   • {name}")
        if len(services) > 10:
            lines.append(f"   ... y {len(services) - 10} más")
    lines.append("")

    # Clusters GKE
    clusters = data.get('gke_clusters', [])
    lines.append("☸️  CLUSTERS GKE:")
    lines.append("-" * 80)
    if clusters:
        lines.append(f"📊 Total de clusters: {len(clusters)}")
        for cluster in clusters:
            lines.append(f"   📦 {cluster.get('name', 'N/A')}")
            lines.append(f"      Ubicación: {cluster.get('location', 'N/A')}")
            lines.append(f"      Estado: {cluster.get('status', 'N/A')}")
            lines.append(f"      Versión: {cluster.get('currentMasterVersion', 'N/A')}")
            nodes = cluster.get('currentNodeCount', 0)
            lines.append(f"      Nodos: {nodes}")
            lines.append("")
    else:
        lines.append("ℹ️  No se encontraron clusters GKE")
    lines.append("")

    # Cloud SQL
    sql_instances = data.get('sql_instances', [])
    lines.append("🗄️  INSTANCIAS CLOUD SQL:")
    lines.append("-" * 80)
    if sql_instances:
        lines.append(f"📊 Total de instancias: {len(sql_instances)}")
        for instance in sql_instances:
            lines.append(f"   📦 {instance.get('name', 'N/A')}")
            lines.append(f"      Estado: {instance.get('state', 'N/A')}")
            lines.append(f"      Versión: {instance.get('databaseVersion', 'N/A')}")
            lines.append(f"      Tier: {instance.get('settings', {}).get('tier', 'N/A')}")
            disk_size = instance.get('settings', {}).get('dataDiskSizeGb', 'N/A')
            lines.append(f"      Disco: {disk_size} GB")
            lines.append("")
    else:
        lines.append("ℹ️  No se encontraron instancias Cloud SQL")
    lines.append("")

    # Compute Engine
    compute_instances = data.get('compute_instances', [])
    lines.append("💻 INSTANCIAS COMPUTE ENGINE:")
    lines.append("-" * 80)
    if compute_instances:
        lines.append(f"📊 Total de instancias: {len(compute_instances)}")
        for vm in compute_instances:
            lines.append(f"   📦 {vm.get('name', 'N/A')}")
            lines.append(f"      Estado: {vm.get('status', 'N/A')}")
            machine = vm.get('machineType', '').split('/')[-1] if vm.get('machineType') else 'N/A'
            lines.append(f"      Tipo: {machine}")
            zone = vm.get('zone', '').split('/')[-1] if vm.get('zone') else 'N/A'
            lines.append(f"      Zona: {zone}")
            lines.append("")
    else:
        lines.append("ℹ️  No se encontraron instancias Compute Engine")
    lines.append("")

    # Cloud Run
    run_services = data.get('cloud_run', [])
    lines.append("🚀 SERVICIOS CLOUD RUN:")
    lines.append("-" * 80)
    if run_services:
        lines.append(f"📊 Total de servicios: {len(run_services)}")
        for svc in run_services:
            metadata = svc.get('metadata', {})
            lines.append(f"   📦 {metadata.get('name', 'N/A')}")
            lines.append("")
    else:
        lines.append("ℹ️  No se encontraron servicios Cloud Run")
    lines.append("")

    # Pub/Sub
    topics = data.get('pubsub_topics', [])
    lines.append("📬 TOPICS PUB/SUB:")
    lines.append("-" * 80)
    if topics:
        lines.append(f"📊 Total de topics: {len(topics)}")
        for topic in topics[:10]:
            name = topic.get('name', '').split('/')[-1] if topic.get('name') else 'N/A'
            lines.append(f"   • {name}")
        if len(topics) > 10:
            lines.append(f"   ... y {len(topics) - 10} más")
    else:
        lines.append("ℹ️  No se encontraron topics Pub/Sub")
    lines.append("")

    lines.append("=" * 80)
    return "\n".join(lines)


def get_status_semaphore(count: int, resource_type: str) -> str:
    """
    Retorna un semáforo (🟢🟡🔴) basado en el count y tipo de recurso.
    Esquema de semáforo:
    - 🟢 Verde: Cantidad óptima
    - 🟡 Amarillo: Cantidad moderada (requiere revisión)
    - 🔴 Rojo: Cantidad crítica o cero
    """
    thresholds = {
        'services': {'green': (1, float('inf')), 'yellow': (1, 50), 'red': (0, 0)},
        'gke_clusters': {'green': (1, float('inf')), 'yellow': (1, 5), 'red': (0, 0)},
        'sql_instances': {'green': (1, float('inf')), 'yellow': (1, 10), 'red': (0, 0)},
        'compute_instances': {'green': (1, float('inf')), 'yellow': (1, 20), 'red': (0, 0)},
        'cloud_run': {'green': (1, float('inf')), 'yellow': (1, 10), 'red': (0, 0)},
        'pubsub_topics': {'green': (1, float('inf')), 'yellow': (1, 50), 'red': (0, 0)},
    }
    
    thresholds_config = thresholds.get(resource_type, {'green': (1, float('inf')), 'yellow': (1, 100), 'red': (0, 0)})
    
    if count == 0:
        return "🔴"  # Rojo: sin recursos
    elif count >= thresholds_config['green'][0]:
        return "🟢"  # Verde: cantidad óptima
    elif count >= thresholds_config['yellow'][0]:
        return "🟡"  # Amarillo: cantidad moderada
    else:
        return "🔴"  # Rojo: crítico


_RESOURCE_KEYS = [
    ('services', "Servicios"),
    ('gke_clusters', "GKE"),
    ('sql_instances', "Cloud SQL"),
    ('compute_instances', "Compute"),
    ('cloud_run', "Cloud Run"),
    ('pubsub_topics', "Pub/Sub"),
]


def project_issue_counts(data: Dict[str, Any]) -> Dict[str, int]:
    """Alertas de salud derivables de las listas ya recolectadas (sin
    llamadas API extra): VMs detenidas, SQL no-RUNNABLE, servicios no
    habilitados y servicios Cloud Run con URL pública (ingress=all)."""
    compute_down = sum(
        1 for vm in data.get('compute_instances', [])
        if str(vm.get('status', 'RUNNING')).upper() not in
        ('RUNNING', 'PROVISIONING', 'STAGING'))
    sql_bad = sum(
        1 for i in data.get('sql_instances', [])
        if str(i.get('state', 'RUNNABLE')).upper() != 'RUNNABLE')
    svc_off = sum(
        1 for s in data.get('services', [])
        if s.get('state', 'ENABLED') != 'ENABLED')
    run_public = sum(
        1 for s in data.get('cloud_run', [])
        if (s.get('metadata', {}).get('annotations', {})
            .get('run.googleapis.com/ingress') == 'all'))
    return {'compute_down': compute_down, 'sql_bad': sql_bad,
            'svc_off': svc_off, 'run_public': run_public,
            'total': compute_down + sql_bad + svc_off + run_public}


def create_consolidated_summary_table(all_data: Dict[str, Dict[str, Any]], console) -> Table:
    """Tabla consolidada matriz: una fila por proyecto con conteos por
    recurso, columna de alertas y fila TOTAL (reemplaza las 6 filas por
    proyecto del formato anterior)."""
    table = Table(title="📊 Resumen de Recursos GCP (CONSOLIDADO)", box=box.ROUNDED)
    table.add_column("Proyecto", style="magenta")
    for _key, label in _RESOURCE_KEYS:
        table.add_column(label, style="cyan", justify="right")
    table.add_column("⚠ Alertas", style="yellow", justify="center")
    table.add_column("Total", style="bold green", justify="right")

    totals = {k: 0 for k, _ in _RESOURCE_KEYS}
    tot_alerts = 0
    for project_id, data in all_data.items():
        counts = [len(data.get(k, [])) for k, _ in _RESOURCE_KEYS]
        issues = project_issue_counts(data)['total']
        row = [project_id]
        for (k, _l), c in zip(_RESOURCE_KEYS, counts):
            totals[k] += c
            row.append(f"[green]{c}[/]" if c else "[dim]0[/]")
        row.append(f"[yellow]{issues}[/]" if issues else "[green]0[/]")
        row.append(f"[bold]{sum(counts)}[/]")
        table.add_row(*row)
        tot_alerts += issues

    table.add_row(
        "[bold]TOTAL[/]",
        *[f"[bold]{totals[k]}[/]" for k, _ in _RESOURCE_KEYS],
        f"[bold]{tot_alerts}[/]",
        f"[bold]{sum(totals.values())}[/]")
    return table


def create_consolidated_health_table(all_data: Dict[str, Dict[str, Any]], console) -> Table:
    """Tabla consolidada de salud: una fila por proyecto con señales
    accionables tomadas de los datos ya recolectados (sin llamadas API)."""
    table = Table(title="🏥 Salud General del Proyecto (CONSOLIDADO)", box=box.ROUNDED)
    table.add_column("Proyecto", style="magenta")
    table.add_column("Recursos", style="cyan", justify="right")
    table.add_column("Infraestructura", style="cyan")
    table.add_column("VM detenidas", style="yellow", justify="right")
    table.add_column("SQL no-RUNNABLE", style="yellow", justify="right")
    table.add_column("Svc no habilitados", style="yellow", justify="right")
    table.add_column("Run URL pública", style="yellow", justify="right")
    table.add_column("Valoración", style="white", justify="center")

    for project_id, data in all_data.items():
        total = sum(len(data.get(k, [])) for k, _ in _RESOURCE_KEYS)
        clusters = len(data.get('gke_clusters', []))
        compute = len(data.get('compute_instances', []))
        sql = len(data.get('sql_instances', []))
        issues = project_issue_counts(data)
        val = ("🔴 ATENCIÓN" if issues['total'] > 0 else "🟢 OK")
        table.add_row(
            project_id, str(total),
            f"{clusters} GKE + {compute} VM + {sql} SQL",
            f"[red]{issues['compute_down']}[/]" if issues['compute_down'] else "0",
            f"[red]{issues['sql_bad']}[/]" if issues['sql_bad'] else "0",
            f"[yellow]{issues['svc_off']}[/]" if issues['svc_off'] else "0",
            f"[red]{issues['run_public']}[/]" if issues['run_public'] else "0",
            val)
    return table


def _to_int(v) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


_HEALTH_RANK = {"🔴": 3, "🟡": 2, "🟢": 1, "⚪": 0}


def aggregate_gke_project_health(rows: List[Tuple[Dict[str, Any], str]]) -> Dict[str, Any]:
    """Agrega la salud GKE de un proyecto a partir de sus clusters.

    `rows` = lista de (gke_extra, health_status) — los mismos dicts de
    `build_gke_cluster_enrichment` usados en la tabla de clusters.
    Regla de pods (consistente con get_health_status): si los pods
    no-running superan a los running → '🟡 ADVERTENCIA'.
    """
    pods_r = pods_nr = 0
    pods_known = False
    dep_total = dep_attn = nodes_high = 0
    worst_ip = 0.0
    worst_rank, worst_health = -1, "⚪ SIN DATOS"

    for extra, health in rows:
        pr, pnr = _to_int(extra.get('pods_running')), _to_int(extra.get('pods_not_running'))
        if pr is not None or pnr is not None:
            pods_known = True
            pods_r += pr or 0
            pods_nr += pnr or 0
        dep_total += extra.get('deploy_total') or 0
        for d in extra.get('deployments') or []:
            if not ((d.get('restarts') or 0) == 0
                    and d.get('status') == 'Running'):
                dep_attn += 1
        nodes_high += ((extra.get('nodes_cpu_high') or 0)
                       + (extra.get('nodes_mem_high') or 0))
        worst_ip = max(worst_ip, extra.get('pods_pct') or 0,
                       extra.get('services_pct') or 0)
        r = _HEALTH_RANK.get((health or "⚪")[:1], 0)
        if r > worst_rank:
            worst_rank, worst_health = r, health

    if not pods_known:
        pods_state = "⚪ S/D"
    elif pods_nr > pods_r:
        pods_state = "🟡 ADVERTENCIA"
    elif pods_nr > 0:
        pods_state = "⚠️ ATENCIÓN"
    else:
        pods_state = "🟢 OK"

    return {
        'clusters': len(rows), 'pods_running': pods_r,
        'pods_not_running': pods_nr, 'pods_known': pods_known,
        'pods_state': pods_state, 'deploy_total': dep_total,
        'deploy_attention': dep_attn, 'nodes_high': nodes_high,
        'worst_ip_pct': worst_ip,
        'worst_health': worst_health if rows else "⚪ SIN DATOS",
    }


def create_consolidated_gke_health_table(
        project_health: Dict[str, Dict[str, Any]]) -> Table:
    """Tabla '🩺 Salud GKE Consolidada': una fila por proyecto con el
    agregado de sus clusters (pods, deploys con atención, nodos altos,
    peor % IPs y salud peor)."""
    table = Table(title="🩺 Salud GKE (CONSOLIDADA POR PROYECTO)", box=box.ROUNDED)
    table.add_column("PROYECTO", style="magenta")
    table.add_column("CLUSTERS", style="cyan", justify="right")
    table.add_column("PODS RUN", style="green", justify="right")
    table.add_column("NO RUN", style="red", justify="right")
    table.add_column("ESTADO PODS", justify="center")
    table.add_column("DEPLOYS ATENCIÓN", style="yellow", justify="right")
    table.add_column("NODOS CPU/MEM ALTOS", style="yellow", justify="right")
    table.add_column("IP % PEOR", style="blue", justify="right")
    table.add_column("SALUD PEOR", justify="center")

    tot = {'clusters': 0, 'pods_running': 0, 'pods_not_running': 0,
           'deploy_attention': 0, 'nodes_high': 0}
    for project_id, h in project_health.items():
        for k in tot:
            tot[k] += h[k]
        nr = h['pods_not_running']
        table.add_row(
            project_id, str(h['clusters']),
            str(h['pods_running']) if h['pods_known'] else 'N/A',
            f"[red]{nr}[/]" if nr else ("0" if h['pods_known'] else 'N/A'),
            h['pods_state'],
            str(h['deploy_attention']),
            f"[red]{h['nodes_high']}[/]" if h['nodes_high'] else "0",
            f"{h['worst_ip_pct']:.1f}%",
            h['worst_health'])
    if len(project_health) > 1:
        table.add_row(
            "[bold]TOTAL[/]", f"[bold]{tot['clusters']}[/]",
            f"[bold]{tot['pods_running']}[/]",
            f"[bold]{tot['pods_not_running']}[/]", "",
            f"[bold]{tot['deploy_attention']}[/]",
            f"[bold]{tot['nodes_high']}[/]", "", "")
    return table


def create_gke_restarts_table(rows: List[tuple]) -> Table:
    """Tabla '🔄 Pods/Deployments con reinicios': solo los deployments
    con restarts > 0, ordenados de mayor a menor. Reusa los datos ya
    consultados por la tabla de atención (sin nuevas consultas).

    rows: (project, cluster, namespace, deployment, pods, restarts_int,
           restarts_fmt, status_fmt)
    """
    rows = sorted(rows, key=lambda r: (-r[5], r[0], r[1], r[3]))
    table = Table(
        title=f"🔄 Pods/Deployments GKE con reinicios "
              f"({len(rows)} — orden descendente)",
        box=box.ROUNDED)
    table.add_column("PROYECTO", style="magenta")
    table.add_column("CLUSTER", style="cyan")
    table.add_column("NAMESPACE", style="yellow")
    table.add_column("DEPLOYMENT", style="cyan")
    table.add_column("PODS", style="blue", justify="center")
    table.add_column("RESTARTS", style="red", justify="right")
    table.add_column("STATUS", justify="center")
    for project_id, cname, ns, dep, pods, _r, restarts_fmt, st_fmt in rows:
        table.add_row(project_id, cname, ns, dep, pods,
                      restarts_fmt, st_fmt)
    return table


def print_shiftleft_report(all_data: Dict[str, Dict[str, Any]], console,
                           logger=None) -> None:
    """Imprime las tablas del enriquecimiento Shift-Left (--shift-left).

    Reusa los datos ya recolectados por enrich_project_shiftleft:
    salud por cluster (score, severidad de pods, eficiencia vs requests),
    hotspots críticos, eventos Warning y errores de Cloud Logging.
    """
    summary = Table(
        title="🧪 Shift-Left: salud de pods por cluster",
        box=box.ROUNDED)
    summary.add_column("PROYECTO", style="magenta")
    summary.add_column("CLUSTER", style="cyan")
    summary.add_column("SCORE", justify="center")
    summary.add_column("PODS", justify="right", style="blue")
    summary.add_column("OK", justify="right", style="green")
    summary.add_column("ALERTA", justify="right", style="yellow")
    summary.add_column("CRÍTICO", justify="right", style="red")
    summary.add_column("RESTARTS", justify="right", style="red")
    summary.add_column("EFIC CPU", justify="right")
    summary.add_column("EFIC MEM", justify="right")

    hotspots = []
    total_events = 0
    total_logs = 0
    recommendations = []
    any_cluster = False

    for project_id, data in (all_data or {}).items():
        sl = data.get('shift_left') or {}
        total_logs += len(sl.get('error_logs') or [])
        recommendations.extend(sl.get('recommendations') or [])
        for cname, cdata in (sl.get('clusters') or {}).items():
            ph = cdata.get('pod_health') or {}
            events = cdata.get('events') or []
            total_events += len(events)
            any_cluster = True
            score = ph.get('health_score', 'N/D')
            score_fmt = (f"[red]{score}[/]" if isinstance(score, int) and score < 60
                         else f"[yellow]{score}[/]" if isinstance(score, int) and score < 90
                         else f"[green]{score}[/]")
            eff_cpu = ph.get('cpu_eff')
            eff_mem = ph.get('mem_eff')
            summary.add_row(
                project_id, cname, score_fmt,
                str(ph.get('pods', 0)), str(ph.get('healthy', 0)),
                str(ph.get('warning', 0)), str(ph.get('critical', 0)),
                str(ph.get('restarts', 0)),
                f"{eff_cpu}%" if eff_cpu is not None else "N/D",
                f"{eff_mem}%" if eff_mem is not None else "N/D")
            for row in (ph.get('rows') or []):
                if row.get('severity') == 'critical':
                    hotspots.append((project_id, cname, row))

    if not any_cluster and not total_logs:
        console.print("[dim]Shift-left: sin clusters GKE ni errores recolectados.[/]")
        return

    console.print()
    console.print(summary)

    if hotspots:
        hotspots.sort(key=lambda item: -item[2].get('restarts', 0))
        hot = Table(
            title=f"🔥 Pods críticos ({len(hotspots)})",
            box=box.ROUNDED)
        hot.add_column("PROYECTO", style="magenta")
        hot.add_column("CLUSTER", style="cyan")
        hot.add_column("POD", style="white")
        hot.add_column("RAZÓN", style="red")
        hot.add_column("RESTARTS", justify="right", style="red")
        for project_id, cname, row in hotspots[:15]:
            hot.add_row(project_id, cname, row.get('name', '?'),
                        row.get('reason', '?'), str(row.get('restarts', 0)))
        console.print()
        console.print(hot)

    console.print()
    console.print(
        f"[bold cyan]📋 Señales Shift-Left:[/] "
        f"{total_events} evento(s) Warning · "
        f"{total_logs} error(es) en Cloud Logging")
    for rec in recommendations[:6]:
        console.print(
            f"  [yellow]• {rec.get('service', '?')}[/] — "
            f"{rec.get('why', '')} [dim]({rec.get('correct', '')})[/]")


# ═══════════════════════════════════════════════════════════════════════════════
# PLAN DE TRABAJO (work planning) — hallazgos accionables
# ═══════════════════════════════════════════════════════════════════════════════

_SEVERITY_ORDER = {"CRÍTICO": 0, "ALTO": 1, "MEDIO": 2, "INFO": 3}
_SEVERITY_LABEL = {
    "CRÍTICO": "🔴 CRÍTICO", "ALTO": "🟠 ALTO",
    "MEDIO": "🟡 MEDIO", "INFO": "⚪ INFO"}


def _work_item(severity: str, area: str, project: str, resource: str,
               finding: str, action: str) -> Dict[str, str]:
    return {'severity': severity, 'area': area, 'project': project,
            'resource': str(resource)[:60], 'finding': finding,
            'action': action}


def collect_work_items(all_data: Dict[str, Dict[str, Any]],
                       project_gke_rows: Optional[Dict[str, List]] = None
                       ) -> List[Dict[str, str]]:
    """Genera el plan de trabajo a partir de los hallazgos ya recolectados.

    Cubre: VMs detenidas/STOPPED, Cloud SQL no-RUNNABLE, Cloud Run con URL
    pública (ingress=all), servicios no habilitados y, por cluster GKE
    (cuando `project_gke_rows` está disponible — lista de
    (gke_extra, health_status) por proyecto): pods no-running, deployments
    con atención, nodos con CPU/MEM >80%, IPs agotándose, versiones
    desactualizadas y salud crítica.
    """
    items: List[Dict[str, str]] = []
    for project_id, data in (all_data or {}).items():
        # Compute Engine — VMs no running
        for vm in data.get('compute_instances', []):
            st = str(vm.get('status', 'RUNNING')).upper()
            if st not in ('RUNNING', 'PROVISIONING', 'STAGING'):
                items.append(_work_item(
                    "MEDIO", "Compute", project_id,
                    vm.get('name', 'N/A'),
                    f"VM en estado {st}",
                    "Verificar si debe encenderse o eliminarse (costo)"))

        # Cloud SQL — instancias no operativas
        for inst in data.get('sql_instances', []):
            st = str(inst.get('state', 'RUNNABLE')).upper()
            if st != 'RUNNABLE':
                items.append(_work_item(
                    "ALTO", "Cloud SQL", project_id,
                    inst.get('name', 'N/A'),
                    f"Instancia en estado {st}",
                    "Revisar estado y reiniciar/depurar la instancia"))

        # Cloud Run — URL pública expuesta
        for svc in data.get('cloud_run', []):
            md = svc.get('metadata') or {}
            ann = md.get('annotations') or {}
            url = (svc.get('status') or {}).get('url')
            if ann.get('run.googleapis.com/ingress') == 'all' and url:
                items.append(_work_item(
                    "MEDIO", "Cloud Run", project_id,
                    md.get('name', 'N/A'),
                    "URL pública expuesta (ingress=all)",
                    "Evaluar ingress internal / IAM invoker"))

        # Servicios — APIs no habilitadas
        for svc in data.get('services', []):
            if svc.get('state', 'ENABLED') != 'ENABLED':
                name = ((svc.get('config') or {}).get('title')
                        or svc.get('name', 'N/A'))
                items.append(_work_item(
                    "INFO", "Servicios", project_id, name,
                    f"Servicio en estado {svc.get('state', '?')}",
                    "Revisar si la API debe estar habilitada"))

        # GKE — hallazgos por cluster (enriquecimiento ya calculado)
        for extra, health in (project_gke_rows or {}).get(project_id, []):
            cname = extra.get('cluster_name', 'N/A')
            pr = _to_int(extra.get('pods_running'))
            pnr = _to_int(extra.get('pods_not_running'))
            if pr is not None and pnr is not None:
                if pnr > pr:
                    items.append(_work_item(
                        "ALTO", "GKE", project_id, cname,
                        f"{pnr} pods no-running superan a {pr} running",
                        "Revisar pods stuck/CrashLoopBackOff y eventos"))
                elif pnr > 0:
                    items.append(_work_item(
                        "MEDIO", "GKE", project_id, cname,
                        f"{pnr} pods no-running",
                        "Revisar pods fuera de estado Running"))
            if (health or '').startswith('🔴'):
                items.append(_work_item(
                    "CRÍTICO", "GKE", project_id, cname,
                    "Cluster en salud CRÍTICA",
                    "Revisar CPU/memoria, nodos y estado del cluster"))
            ipst = extra.get('ip_status')
            if ipst == 'CRITICAL':
                items.append(_work_item(
                    "CRÍTICO", "GKE Red", project_id, cname,
                    "IPs de Services agotadas (>90%)",
                    "Ampliar CIDR de services — no se pueden desplegar apps"))
            elif ipst == 'WARNING':
                items.append(_work_item(
                    "MEDIO", "GKE Red", project_id, cname,
                    "IPs de Pods cerca del límite (>80%)",
                    "Planear ampliación de rango CIDR de pods"))
            vs = extra.get('version_status')
            if vs == 'OUTDATED':
                items.append(_work_item(
                    "MEDIO", "GKE", project_id, cname,
                    "Master version desactualizada (OUTDATED)",
                    "Programar upgrade del control plane"))
            elif vs == 'UPDATE_AVAILABLE':
                items.append(_work_item(
                    "INFO", "GKE", project_id, cname,
                    "Actualización de versión disponible",
                    "Agendar upgrade del cluster"))
            for n in extra.get('nodes') or []:
                cpu = _pct_to_float(n.get('cpu_pct'))
                mem = _pct_to_float(n.get('mem_pct'))
                if cpu > 80 or mem > 80:
                    items.append(_work_item(
                        "ALTO", "GKE Nodos", project_id,
                        f"{cname}/{n.get('name', '?')}",
                        f"Nodo saturado: CPU {cpu:.0f}% / MEM {mem:.0f}%",
                        "Escalar node pool o redistribuir carga"))
            for d in extra.get('deployments') or []:
                r = d.get('restarts') or 0
                st = d.get('status', 'Unknown')
                ref = f"{d.get('namespace', 'default')}/{d.get('deployment', '?')}"
                if st in ('Degraded', 'Unknown') or r > 10:
                    items.append(_work_item(
                        "ALTO", "GKE Deploy", project_id, ref,
                        f"Estado {st}, {r} restarts",
                        "Revisar logs y liveness/readiness probes"))
                elif st == 'Progressing' or r > 4:
                    items.append(_work_item(
                        "MEDIO", "GKE Deploy", project_id, ref,
                        f"Estado {st}, {r} restarts",
                        "Monitorear rollout y restarts"))
                elif st == 'ScaledToZero':
                    items.append(_work_item(
                        "INFO", "GKE Deploy", project_id, ref,
                        "Escalado a 0 réplicas",
                        "Verificar si el scale-down es intencional"))

        # Shift-Left — pods críticos, eficiencia y errores (opt-in --shift-left)
        sl = data.get('shift_left') or {}
        sl_hours = sl.get('hours', 6)
        for cname, cdata in (sl.get('clusters') or {}).items():
            ph = cdata.get('pod_health') or {}
            crit = ph.get('critical', 0)
            warn = ph.get('warning', 0)
            if crit:
                items.append(_work_item(
                    "CRÍTICO", "GKE Pods", project_id, cname,
                    f"{crit} pod(s) críticos (CrashLoopBackOff/OOMKilled/etc.)",
                    "Revisar logs del pod y corregir causa raíz"))
            elif warn:
                items.append(_work_item(
                    "MEDIO", "GKE Pods", project_id, cname,
                    f"{warn} pod(s) en alerta",
                    "Monitorear pods con estados transitorios o restarts"))
            eff_flags = [
                f"CPU {ph['cpu_eff']}%" if ph.get('cpu_eff') is not None
                and ph['cpu_eff'] < 30 else None,
                f"MEM {ph['mem_eff']}%" if ph.get('mem_eff') is not None
                and ph['mem_eff'] < 50 else None,
            ]
            eff_flags = [f for f in eff_flags if f]
            if eff_flags:
                items.append(_work_item(
                    "INFO", "GKE FinOps", project_id, cname,
                    f"Requests sobredimensionados ({' / '.join(eff_flags)})",
                    "Rightsizing de requests tras validar varios días"))
        n_logs = len(sl.get('error_logs') or [])
        if n_logs:
            items.append(_work_item(
                "MEDIO", "Cloud Logging", project_id,
                f"k8s_container (últimas {sl_hours}h)",
                f"{n_logs} entradas con severity>=ERROR",
                "Revisar errores de aplicación y permisos en logs"))

    items.sort(key=lambda i: (_SEVERITY_ORDER.get(i['severity'], 9),
                              i['project'], i['area'], i['resource']))
    return items


def work_items_summary(items: List[Dict[str, str]]) -> Dict[str, int]:
    """Conteo de work items por severidad."""
    counts = {k: 0 for k in _SEVERITY_ORDER}
    for i in items:
        counts[i['severity']] = counts.get(i['severity'], 0) + 1
    return counts


def create_work_planning_table(items: List[Dict[str, str]]) -> Table:
    """Tabla '📋 Plan de Trabajo': hallazgos ordenados por severidad con
    la acción sugerida para cada recurso afectado."""
    table = Table(title="📋 PLAN DE TRABAJO (Work Planning)", box=box.ROUNDED)
    table.add_column("#", style="dim", justify="right")
    table.add_column("SEVERIDAD", justify="center")
    table.add_column("PROYECTO", style="magenta")
    table.add_column("ÁREA", style="cyan")
    table.add_column("RECURSO", style="white")
    table.add_column("HALLAZGO", style="yellow")
    table.add_column("ACCIÓN SUGERIDA", style="green")

    for n, i in enumerate(items, 1):
        table.add_row(str(n), _SEVERITY_LABEL.get(i['severity'], i['severity']),
                      i['project'], i['area'], i['resource'],
                      i['finding'], i['action'])
    return table


_SEV_CSS = {
    "CRÍTICO": ("#ff6b6b", "rgba(255,107,107,.15)"),
    "ALTO": ("#ff9f43", "rgba(255,159,67,.15)"),
    "MEDIO": ("#f9ca24", "rgba(249,202,36,.15)"),
    "INFO": ("#95a5a6", "rgba(149,165,166,.15)")}


def export_work_planning_html(items: List[Dict[str, str]],
                              output_dir: str,
                              projects: Optional[List[str]] = None,
                              tz_name: str = "America/Mazatlan") -> str:
    """Genera el HTML standalone del Plan de Trabajo (self-contained, sin
    dependencias) con badges por severidad y tabla de hallazgos."""
    e = _html.escape
    ts = datetime.now(ZoneInfo(tz_name))
    counts = work_items_summary(items)
    badge = lambda s: (  # noqa: E731
        f'<span class="sev" style="color:{_SEV_CSS[s][0]};'
        f'background:{_SEV_CSS[s][1]}">'
        f'{e(_SEVERITY_LABEL.get(s, s))}</span>')
    chips = " ".join(
        f'<span class="chip" style="border-color:{_SEV_CSS[s][0]}">'
        f'{e(_SEVERITY_LABEL[s])} <b>{n}</b></span>'
        for s, n in counts.items() if n)

    if items:
        rows = "".join(
            "<tr>"
            f"<td class='num'>{n}</td>"
            f"<td>{badge(i['severity'])}</td>"
            f"<td class='proj'>{e(i['project'])}</td>"
            f"<td class='area'>{e(i['area'])}</td>"
            f"<td class='res'>{e(i['resource'])}</td>"
            f"<td>{e(i['finding'])}</td>"
            f"<td class='act'>{e(i['action'])}</td>"
            "</tr>"
            for n, i in enumerate(items, 1))
        body = (
            "<table><thead><tr>"
            "<th>#</th><th>Severidad</th><th>Proyecto</th><th>Área</th>"
            "<th>Recurso</th><th>Hallazgo</th><th>Acción sugerida</th>"
            f"</tr></thead><tbody>{rows}</tbody></table>")
    else:
        body = ('<div class="ok">✅ Sin hallazgos — todos los recursos '
                "saludables.</div>")

    projs = ", ".join(e(p) for p in (projects or [])) or "—"
    doc = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<title>Plan de Trabajo — GCP Monitor v{__version__}</title>
<style>
body{{background:#0d1117;color:#c9d1d9;font-family:'Segoe UI',Consolas,
monospace;margin:0;padding:28px}}
h1{{color:#58d1eb;margin:0 0 4px;font-size:22px}}
.meta{{color:#8b949e;font-size:12px;margin-bottom:18px}}
.chips{{margin-bottom:18px}}
.chip{{display:inline-block;border:1px solid;border-radius:14px;
padding:3px 12px;margin-right:8px;font-size:13px}}
.sev{{border-radius:10px;padding:2px 8px;font-weight:700;font-size:12px;
white-space:nowrap}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th{{background:#161b22;color:#58d1eb;text-align:left;padding:9px 10px;
border:1px solid #30363d;position:sticky;top:0}}
td{{padding:8px 10px;border:1px solid #30363d;vertical-align:top}}
tr:nth-child(even){{background:#141920}}
.num{{text-align:right;color:#8b949e}}
.proj{{color:#d2a8ff;white-space:nowrap}}
.area{{color:#58d1eb;white-space:nowrap}}
.res{{color:#e6edf3;word-break:break-all}}
.act{{color:#7ee787}}
.ok{{background:rgba(126,231,135,.12);border:1px solid #3fb950;
color:#7ee787;border-radius:8px;padding:18px;font-size:15px}}
.foot{{margin-top:18px;color:#8b949e;font-size:11px}}
</style></head><body>
<h1>📋 Plan de Trabajo (Work Planning)</h1>
<div class="meta">GCP Monitor v{__version__} · Generado:
{ts.strftime('%Y-%m-%d %H:%M:%S')} ({tz_name}) ·
Hallazgos: <b>{len(items)}</b> · Proyectos: {projs}</div>
<div class="chips">{chips}</div>
{body}
<div class="foot">Ordenado por severidad: 🔴 CRÍTICO → 🟠 ALTO →
🟡 MEDIO → ⚪ INFO. Generado por devsecops-toolbox (opción 1 GCP).</div>
</body></html>"""

    os.makedirs(output_dir, exist_ok=True)
    filepath = os.path.join(
        output_dir, f"gcp_work_planning_{ts.strftime('%Y%m%d_%H%M%S')}.html")
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(doc)
    return filepath


def create_summary_table(data: Dict[str, Any], console, project_id: str = None) -> Table:
    """Crea tabla resumen de recursos."""
    table = Table(title="📊 Resumen de Recursos GCP", box=box.ROUNDED)
    if project_id:
        table.add_column("Proyecto", style="magenta")
    table.add_column("Recurso", style="cyan")
    table.add_column("Cantidad", style="green", justify="right")
    table.add_column("Estado", style="yellow")
    
    # Datos de recursos
    resources = [
        ("Servicios habilitados", 'services', "Servicios activos"),
        ("Clusters GKE", 'gke_clusters', "Orquestación"),
        ("Instancias Cloud SQL", 'sql_instances', "Bases de datos"),
        ("Instancias Compute", 'compute_instances', "Máquinas virtuales"),
        ("Servicios Cloud Run", 'cloud_run', "Serverless"),
        ("Topics Pub/Sub", 'pubsub_topics', "Mensajería"),
    ]
    
    for label, key, description in resources:
        count = len(data.get(key, []))
        status = "✅ Activo" if count > 0 else "⚠️ Inactivo"
        if project_id:
            table.add_row(project_id, label, str(count), status)
        else:
            table.add_row(label, str(count), status)
    
    return table


def create_health_table(data: Dict[str, Any], console) -> Table:
    """Crea tabla de salud general del proyecto."""
    table = Table(title="🏥 Salud General del Proyecto", box=box.ROUNDED)
    table.add_column("Aspecto", style="cyan")
    table.add_column("Valor", style="green", justify="right")
    
    # Calcular métricas de salud
    total_resources = sum(len(v) for v in data.values() if isinstance(v, list))
    services_count = len(data.get('services', []))
    clusters_count = len(data.get('gke_clusters', []))
    sql_count = len(data.get('sql_instances', []))
    compute_count = len(data.get('compute_instances', []))
    
    table.add_row("Recursos Totales", str(total_resources))
    table.add_row("Infraestructura", f"{clusters_count} clusters + {compute_count} máquinas")
    table.add_row("Datos", f"{sql_count} instancias SQL")
    table.add_row("Servicios Activos", str(services_count))
    
    return table


def get_performance_semaphore(duration: float) -> str:
    """
    Retorna semáforo basado en tiempo de ejecución.
    - 🟢 Verde: < 10 segundos (excelente)
    - 🟡 Amarillo: 10-30 segundos (aceptable)
    - 🔴 Rojo: > 30 segundos (lento)
    """
    if duration < 10:
        return "🟢"  # Excelente
    elif duration < 30:
        return "🟡"  # Aceptable
    else:
        return "🔴"  # Lento


def format_duration(seconds: float) -> str:
    """Convierte segundos a formato legible: s, m+s o h+m+s según la magnitud."""
    if seconds < 60:
        return f"{seconds:.2f}s"
    elif seconds < 3600:
        minutes = int(seconds // 60)
        secs = seconds % 60
        return f"{minutes}m {secs:.0f}s"
    else:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = seconds % 60
        return f"{hours}h {minutes}m {secs:.0f}s"


def format_status_color(status: str) -> str:
    """Aplica color Rich a un estado: STOPPED/PUBLIC_URL en rojo, RUNNING/RUNNABLE/INTERNAL en verde."""
    if not status or status == 'N/A':
        return status
    upper = status.upper()
    if 'STOPPED' in upper or 'TERMINATED' in upper or 'SUSPENDED' in upper or 'PUBLIC_URL' in upper:
        return f"[red]{status}[/red]"
    if 'RUNNING' in upper or 'RUNNABLE' in upper or 'ACTIVE' in upper or 'INTERNAL' in upper:
        return f"[green]{status}[/green]"
    return status


def print_execution_summary(start_time: datetime, console, project_id: str, data: Dict[str, Any]) -> None:
    """Imprime tabla resumen de ejecución para un proyecto."""
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()
    total_resources = sum(len(v) for v in data.values() if isinstance(v, list))
    
    if RICH_AVAILABLE and console:
        table = Table(title="⏱️ Resumen de Ejecución", box=box.ROUNDED)
        table.add_column("Métrica", style="cyan")
        table.add_column("Valor", style="green")
        
        table.add_row("Proyecto", project_id)
        table.add_row("Tiempo de ejecución", format_duration(duration))
        table.add_row("Recursos encontrados", str(total_resources))
        
        console.print()
        console.print(Panel(table, border_style="blue"))
    else:
        print(f"\n⏱️ Resumen de Ejecución")
        print(f"  Proyecto: {project_id}")
        print(f"  Tiempo: {format_duration(duration)}")
        print(f"  Recursos: {total_resources}")


def print_consolidated_execution_summary(start_time: datetime, console, all_data: Dict[str, Dict[str, Any]],
                                         skipped_projects: Optional[List[str]] = None) -> None:
    """Imprime tabla resumen consolidado de ejecución para múltiples proyectos."""
    end_time = datetime.now()
    total_duration = (end_time - start_time).total_seconds()
    skipped_projects = skipped_projects or []
    
    if RICH_AVAILABLE and console:
        table = Table(title="⏱️ Resumen de Ejecución (CONSOLIDADO)", box=box.ROUNDED)
        table.add_column("Métrica", style="cyan")
        table.add_column("Valor", style="green")
        
        # Información general
        table.add_row("Proyectos procesados", str(len(all_data)))
        if skipped_projects:
            table.add_row("Proyectos omitidos (sin acceso)", f"[yellow]{len(skipped_projects)}[/]")
        table.add_row("Tiempo total de ejecución", format_duration(total_duration))
        
        # Información por proyecto
        total_resources_all = 0
        for project_id, data in all_data.items():
            total_resources = sum(len(v) for v in data.values() if isinstance(v, list))
            total_resources_all += total_resources
            table.add_row(f"Recursos en {project_id[:30]}", str(total_resources))
        
        table.add_row("Recursos totales encontrados", str(total_resources_all))
        
        console.print()
        console.print(Panel(table, border_style="blue"))
        
        if skipped_projects:
            console.print("[yellow]⚠ Proyectos omitidos por falta de acceso:[/]")
            for pid in skipped_projects:
                console.print(f"  [yellow]• {pid}[/]")
            console.print()
    else:
        print(f"\n⏱️ Resumen de Ejecución (CONSOLIDADO)")
        print(f"  Proyectos procesados: {len(all_data)}")
        if skipped_projects:
            print(f"  Proyectos omitidos (sin acceso): {len(skipped_projects)}")
        print(f"  Tiempo total: {format_duration(total_duration)}")
        total_resources_all = 0
        for project_id, data in all_data.items():
            total_resources = sum(len(v) for v in data.values() if isinstance(v, list))
            total_resources_all += total_resources
            print(f"  Recursos en {project_id}: {total_resources}")
        print(f"  Recursos totales: {total_resources_all}")
        if skipped_projects:
            print(f"  Proyectos omitidos: {', '.join(skipped_projects)}")


def _enrich_data_with_metrics(all_data: Dict[str, Dict[str, Any]], logger=None) -> Dict[str, Dict[str, Any]]:
    """Enriquece los datos con métricas de uso (CPU, Memoria, Disco) y enriquecimiento de GKE/Cloud SQL.

    Agrega a cada recurso los campos que el dashboard HTML necesita para mostrar
    pods, bases de datos, capacidad de red, versiones, etc.:
      - GKE clusters: usage_metrics + pods_running, pods_not_running, pods_used,
        pods_total, pods_pct, services_used, services_total, services_pct,
        pods_cidr, services_cidr, subnet, ip_status, version_status, status_text
      - Cloud SQL instances: databases (conteo de bases de datos)
      - Compute instances: usage_metrics (CPU, memoria, disco)
    """
    import copy
    enriched_data = {}

    for project_id, proj_data in all_data.items():
        # Hacer copia profunda para no modificar datos originales
        enriched_proj = copy.deepcopy(proj_data)

        # Enriquecer GKE clusters con métricas de uso + enriquecimiento (pods, red, versiones)
        if 'gke_clusters' in enriched_proj:
            clusters = enriched_proj.get('gke_clusters', [])
            if clusters:
                # Métricas de uso (CPU/memoria) en paralelo
                if MONITORING_AVAILABLE:
                    if logger:
                        logger.info(f"Obteniendo métricas de {len(clusters)} clusters GKE en {project_id}...")
                    gke_metrics = get_gke_metrics_parallel(project_id, clusters, max_workers=6, logger=logger)
                    for cluster in enriched_proj['gke_clusters']:
                        cluster_name = cluster.get('name')
                        metrics = gke_metrics.get(cluster_name, {})
                        cluster['usage_metrics'] = {
                            'cpu_used_percent': metrics.get('cpu_used_percent'),
                            'memory_used_percent': metrics.get('memory_used_percent'),
                            'status': metrics.get('status', 'unavailable')
                        }

                # Enriquecimiento de pods, red, versiones en paralelo
                if logger:
                    logger.info(f"Enriqueciendo {len(clusters)} clusters GKE en {project_id} (pods, red, versiones)...")
                cluster_keys = [(project_id, c) for c in clusters]
                gke_extras = {}
                if cluster_keys:
                    with ThreadPoolExecutor(max_workers=min(6, len(cluster_keys))) as executor:
                        futures = {
                            executor.submit(build_gke_cluster_enrichment, pid, cl, False, logger): (pid, cl)
                            for pid, cl in cluster_keys
                        }
                        for fut in as_completed(futures):
                            pid, cl = futures[fut]
                            try:
                                gke_extras[(pid, cl.get('name', 'N/A'))] = fut.result()
                            except Exception as e:
                                if logger:
                                    logger.warning(f"Error enriqueciendo cluster {cl.get('name', 'UNKNOWN')}: {e}")

                for cluster in enriched_proj['gke_clusters']:
                    cluster_name = cluster.get('name', 'N/A')
                    extra = gke_extras.get((project_id, cluster_name), {})
                    if extra:
                        cluster['pods_running'] = extra.get('pods_running', 'N/A')
                        cluster['pods_not_running'] = extra.get('pods_not_running', 'N/A')
                        cluster['pods_used'] = extra.get('pods_used', 0)
                        cluster['pods_total'] = extra.get('pods_total', 0)
                        cluster['pods_pct'] = extra.get('pods_pct', 0.0)
                        cluster['services_used'] = extra.get('services_used', 0)
                        cluster['services_total'] = extra.get('services_total', 0)
                        cluster['services_pct'] = extra.get('services_pct', 0.0)
                        cluster['pods_cidr'] = extra.get('pods_cidr', 'N/A')
                        cluster['services_cidr'] = extra.get('services_cidr', 'N/A')
                        cluster['subnet'] = extra.get('subnet', 'N/A')
                        cluster['ip_status'] = extra.get('ip_status', 'N/A')
                        cluster['version_status'] = extra.get('version_status', 'UNKNOWN')
                        cluster['status_text'] = extra.get('status_text', 'UNKNOWN')
                        cluster['nodes'] = extra.get('nodes', [])
                        cluster['nodes_count'] = extra.get('nodes_count', 0)
                        cluster['nodes_cpu_high'] = extra.get('nodes_cpu_high', 0)
                        cluster['nodes_mem_high'] = extra.get('nodes_mem_high', 0)
                        cluster['deployments'] = extra.get('deployments', [])
                        cluster['deploy_total'] = extra.get('deploy_total', 0)
                        cluster['deploy_restarts_high'] = extra.get('deploy_restarts_high', 0)
                        cluster['deploy_restarts_warn'] = extra.get('deploy_restarts_warn', 0)

        # Enriquecer Cloud SQL instances con conteo de bases de datos
        if 'sql_instances' in enriched_proj:
            sql_instances = enriched_proj.get('sql_instances', [])
            if sql_instances:
                if logger:
                    logger.info(f"Obteniendo conteo de bases de datos de {len(sql_instances)} instancias Cloud SQL en {project_id}...")
                sql_tasks = [(inst.get('name', 'N/A')) for inst in sql_instances[:50]]
                sql_db_counts = {}
                if sql_tasks:
                    with ThreadPoolExecutor(max_workers=min(6, len(sql_tasks))) as executor:
                        futures = {
                            executor.submit(get_cloud_sql_database_count, project_id, iname, False, None, logger): iname
                            for iname in sql_tasks
                        }
                        for fut in as_completed(futures):
                            iname = futures[fut]
                            try:
                                sql_db_counts[iname] = fut.result()
                            except Exception:
                                sql_db_counts[iname] = "N/A"
                for instance in enriched_proj['sql_instances']:
                    inst_name = instance.get('name', 'N/A')
                    instance['databases'] = sql_db_counts.get(inst_name, "N/A")

        # Enriquecer Compute instances con métricas de uso
        if MONITORING_AVAILABLE and 'compute_instances' in enriched_proj:
            instances = enriched_proj.get('compute_instances', [])
            if instances:
                if logger:
                    logger.info(f"Obteniendo métricas de {len(instances)} instancias Compute en {project_id}...")
                compute_metrics = get_compute_metrics_parallel(project_id, instances, max_workers=6, logger=logger)

                for instance in enriched_proj['compute_instances']:
                    instance_name = instance.get('name')
                    metrics = compute_metrics.get(instance_name, {})
                    instance['usage_metrics'] = {
                        'cpu_used_percent': metrics.get('cpu_used_percent'),
                        'memory_used_percent': metrics.get('memory_used_percent'),
                        'disk_used_percent': metrics.get('disk_used_percent'),
                        'status': metrics.get('status', 'unavailable')
                    }

        enriched_data[project_id] = enriched_proj

    return enriched_data


def export_to_json(data: Dict[str, Any], project_id: str, output_dir: str, tz_name: str = "America/Mazatlan", all_data: Dict[str, Dict[str, Any]] = None, logger=None, work_items: Optional[List[Dict[str, str]]] = None) -> str:
    """Exporta datos a archivo JSON con metadatos completos y métricas de uso.
    
    Si all_data es proporcionado, exporta todos los proyectos consolidados.
    Si no, exporta solo un proyecto.
    """
    tz = ZoneInfo(tz_name)
    now = datetime.now(tz)
    timestamp = now.strftime("%Y%m%d_%H%M%S")
    
    # Enriquecer datos con métricas de uso
    if all_data:
        enriched_all_data = _enrich_data_with_metrics(all_data, logger)
    else:
        enriched_all_data = _enrich_data_with_metrics({project_id: data}, logger)
    
    # Si tenemos múltiples proyectos, exportar consolidado
    if all_data and len(all_data) > 1:
        filepath = os.path.join(output_dir, f"gcp_report_consolidated_{timestamp}.json")
        
        # Calcular resumen consolidado
        consolidated_summary = {
            "total_projects": len(enriched_all_data),
            "total_services": 0,
            "total_gke_clusters": 0,
            "total_sql_instances": 0,
            "total_compute_instances": 0,
            "total_cloud_run_services": 0,
            "total_pubsub_topics": 0,
            "projects": {}
        }
        
        # Procesar cada proyecto
        for proj_id, proj_data in enriched_all_data.items():
            proj_summary = {
                "total_services": len(proj_data.get('enabled_services', [])),
                "total_gke_clusters": len(proj_data.get('gke_clusters', [])),
                "total_sql_instances": len(proj_data.get('sql_instances', [])),
                "total_compute_instances": len(proj_data.get('compute_instances', [])),
                "total_cloud_run_services": len(proj_data.get('cloud_run', [])),
                "total_pubsub_topics": len(proj_data.get('pubsub_topics', []))
            }
            consolidated_summary["projects"][proj_id] = proj_summary
            
            # Sumar totales
            consolidated_summary["total_services"] += proj_summary["total_services"]
            consolidated_summary["total_gke_clusters"] += proj_summary["total_gke_clusters"]
            consolidated_summary["total_sql_instances"] += proj_summary["total_sql_instances"]
            consolidated_summary["total_compute_instances"] += proj_summary["total_compute_instances"]
            consolidated_summary["total_cloud_run_services"] += proj_summary["total_cloud_run_services"]
            consolidated_summary["total_pubsub_topics"] += proj_summary["total_pubsub_topics"]
        
        export_data = {
            "report_metadata": {
                "tool_name": "GCP Monitor",
                "version": __version__,
                "report_type": "consolidated",
                "generated_at": now.isoformat(),
                "timezone": tz_name,
                "timestamp_utc": datetime.now(timezone.utc).isoformat()
            },
            "summary": consolidated_summary,
            "work_planning": {
                "total": len(work_items or []),
                "by_severity": work_items_summary(work_items or []),
                "items": work_items or []
            },
            "data": enriched_all_data
        }
    else:
        # Exportar un solo proyecto
        filepath = os.path.join(output_dir, f"gcp_report_{project_id}_{timestamp}.json")
        enriched_data = enriched_all_data.get(project_id, data)
        
        export_data = {
            "report_metadata": {
                "tool_name": "GCP Monitor",
                "version": __version__,
                "report_type": "single_project",
                "project_id": project_id,
                "generated_at": now.isoformat(),
                "timezone": tz_name,
                "timestamp_utc": datetime.now(timezone.utc).isoformat()
            },
            "summary": {
                "total_services": len(enriched_data.get('enabled_services', [])),
                "total_gke_clusters": len(enriched_data.get('gke_clusters', [])),
                "total_sql_instances": len(enriched_data.get('sql_instances', [])),
                "total_compute_instances": len(enriched_data.get('compute_instances', [])),
                "total_cloud_run_services": len(enriched_data.get('cloud_run', [])),
                "total_pubsub_topics": len(enriched_data.get('pubsub_topics', []))
            },
            "work_planning": {
                "total": len(work_items or []),
                "by_severity": work_items_summary(work_items or []),
                "items": work_items or []
            },
            "data": {project_id: enriched_data}
        }
    
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(export_data, f, indent=2, ensure_ascii=False, default=str)
    
    return filepath


def export_to_csv(data: Dict[str, Any], project_id: str, output_dir: str) -> str:
    """Exporta datos a archivo CSV."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = os.path.join(output_dir, f"gcp_report_{project_id}_{timestamp}.csv")
    
    with open(filepath, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['project_id', 'resource_type', 'name', 'status', 'details'])
        
        for cluster in data.get('gke_clusters', []):
            writer.writerow([project_id, 'gke_cluster', cluster.get('name'), cluster.get('status'), cluster.get('location')])
        
        for instance in data.get('sql_instances', []):
            writer.writerow([project_id, 'cloud_sql', instance.get('name'), instance.get('state'), instance.get('databaseVersion')])
        
        for vm in data.get('compute_instances', []):
            writer.writerow([project_id, 'compute_instance', vm.get('name'), vm.get('status'), vm.get('machineType', '').split('/')[-1]])
    
    return filepath


def export_to_txt(report: str, project_id: str, output_dir: str) -> str:
    """Exporta reporte a archivo TXT."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = os.path.join(output_dir, f"gcp_report_{project_id}_{timestamp}.txt")
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(report)
    
    return filepath


def generate_html_dashboard_file(json_filepath: str, output_dir: str, logger=None) -> str:
    """Genera un dashboard HTML a partir del JSON exportado."""
    try:
        # Importar el módulo de generación de dashboard
        from generate_gcp_dashboard import generate_html_dashboard, load_json_file
        
        # Cargar JSON
        json_data = load_json_file(json_filepath)
        if not json_data:
            raise Exception("No se pudo cargar el archivo JSON")
        
        # Generar HTML
        html_content = generate_html_dashboard(json_data, "")
        
        # Guardar HTML
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        html_filepath = os.path.join(output_dir, f"gcp_infrastructure_dashboard_{timestamp}.html")
        
        with open(html_filepath, 'w', encoding='utf-8') as f:
            f.write(html_content)
        
        if logger:
            logger.info(f"Dashboard HTML generado: {html_filepath}")
        
        return html_filepath
    
    except ImportError:
        if logger:
            logger.warning("Módulo generate_gcp_dashboard no disponible. Saltando generación de HTML.")
        raise
    except Exception as e:
        if logger:
            logger.error(f"Error generando dashboard HTML: {e}")
        raise


def get_args():
    """Parsea argumentos de línea de comandos."""
    parser = argparse.ArgumentParser(
        description="SRE Tool: GCP Monitor - Monitoreo de recursos GCP",
        add_help=False
    )
    parser.add_argument(
        "--project", "-p",
        type=str,
        default="cpl-cs-wms-dev-30112023",
        help="ID del proyecto GCP (Default: cpl-cs-wms-dev-30112023)"
    )
    parser.add_argument(
        "--multi-project",
        type=str,
        default=None,
        help="IDs de multiples proyectos GCP separados por comas (ej: proj1,proj2,proj3)"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Activa modo debug para ver información adicional"
    )
    parser.add_argument(
        "--help", "-h",
        action="store_true",
        help="Muestra documentación completa del script"
    )
    parser.add_argument(
        "--output", "-o",
        type=str,
        choices=["csv", "json", "txt"],
        default="json",
        help="Formato de exportación (default: json)"
    )
    parser.add_argument(
        "--parallel",
        action="store_true",
        default=True,
        help="Ejecuta consultas en paralelo (default: activado)"
    )
    parser.add_argument(
        "--no-parallel",
        action="store_true",
        help="Desactiva ejecución paralela"
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=6,
        help="Número máximo de workers para ejecución paralela (default: 6)"
    )
    parser.add_argument(
        "--shift-left",
        action="store_true",
        help="Enriquecimiento Shift-Left: severidad por pod, eventos Warning, errores de Cloud Logging y recomendaciones del catálogo"
    )
    parser.add_argument(
        "--shift-left-hours",
        type=int,
        default=6,
        help="Ventana de errores de Cloud Logging en horas (default: 6)"
    )
    parser.add_argument(
        "--namespace",
        type=str,
        default=None,
        help="Filtra pods, eventos y errores del enriquecimiento --shift-left por namespace"
    )
    return parser.parse_args()


def show_help(console) -> None:
    """Muestra la documentación completa del script leyendo el README.md."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    readme_path = os.path.join(script_dir, "README.md")
    
    try:
        with open(readme_path, 'r', encoding='utf-8') as f:
            readme_content = f.read()
        
        if RICH_AVAILABLE and console:
            md = Markdown(readme_content)
            console.print(md)
        else:
            print(readme_content)
    except FileNotFoundError:
        if RICH_AVAILABLE and console:
            console.print(f"[red]❌ No se encontró el archivo README.md en {script_dir}[/red]")
        else:
            print(f"❌ No se encontró el archivo README.md en {script_dir}")
    except Exception as e:
        if RICH_AVAILABLE and console:
            console.print(f"[red]❌ Error leyendo README.md: {e}[/red]")
        else:
            print(f"❌ Error leyendo README.md: {e}")


def main() -> int:
    """Función principal del script."""
    args = get_args()
    
    if not RICH_AVAILABLE:
        print("⚠️ Rich no disponible. Usando salida básica.")
        console = None
    else:
        console = Console()
    
    if args.help:
        show_help(console)
        return 0
    
    start_time = datetime.now()
    # Determinar lista de proyectos: --multi-project tiene prioridad sobre --project
    if args.multi_project:
        project_ids = [p.strip() for p in args.multi_project.split(',') if p.strip()]
    else:
        project_ids = [p.strip() for p in args.project.split(',') if p.strip()]
    debug = args.debug
    use_parallel = args.parallel and not args.no_parallel
    max_workers = args.max_workers
    shift_left_enabled = args.shift_left
    if shift_left_enabled and not SHIFTLEFT_ENRICHMENT_AVAILABLE:
        print("⚠️  --shift-left: módulo gke_shiftleft_enrichment no disponible; "
              "se omite el enriquecimiento.")
        shift_left_enabled = False

    # Inicializar logger
    outcome_dir = str(get_output_dir("outcome"))
    logger, log_file = setup_logger(project_ids[0], outcome_dir)
    logger.info(f"═══════════════════════════════════════════════════════════════")
    logger.info(f"GCP Monitor v{__version__} - Inicio de ejecución")
    logger.info(f"Proyectos: {', '.join(project_ids)}")
    logger.info(f"Modo debug: {debug}")
    logger.info(f"Ejecución paralela: {use_parallel}")
    logger.info(f"═══════════════════════════════════════════════════════════════")
    
    if RICH_AVAILABLE and console:
        console.print(Panel(
            f"[bold cyan]GCP Monitor v{__version__}[/bold cyan]\n"
            f"Proyectos: [yellow]{', '.join(project_ids)}[/yellow]",
            border_style="blue"
        ))
    else:
        print(f"GCP Monitor v{__version__}")
        print(f"Proyectos: {', '.join(project_ids)}")
    
    # Verificar conexión para cada proyecto (saltar inaccesibles, no abortar)
    skipped_projects = []
    valid_project_ids = []
    for project_id in project_ids:
        if not check_gcp_connection(project_id, console, debug):
            skipped_projects.append(project_id)
        else:
            valid_project_ids.append(project_id)

    if skipped_projects:
        if RICH_AVAILABLE and console:
            console.print(f"\n[yellow]⚠ {len(skipped_projects)} proyecto(s) sin acceso - se omitirán:[/]")
            for pid in skipped_projects:
                console.print(f"  [yellow]• {pid}[/]")
            console.print()
        else:
            print(f"\n⚠ {len(skipped_projects)} proyecto(s) sin acceso - se omitirán:")
            for pid in skipped_projects:
                print(f"  • {pid}")
            print()

    if not valid_project_ids:
        if RICH_AVAILABLE and console:
            console.print("[red]❌ No hay proyectos accesibles. Abortando.[/]")
        else:
            print("❌ No hay proyectos accesibles. Abortando.")
        return 1

    project_ids = valid_project_ids

    all_data: Dict[str, Dict[str, Any]] = {}

    try:
        # Función auxiliar para procesar un proyecto
        def process_project(project_id: str) -> tuple[str, Dict[str, Any]]:
            """Procesa un proyecto y retorna (project_id, data)."""
            data: Dict[str, Any] = {}
            if use_parallel:
                with ThreadPoolExecutor(max_workers=max_workers) as executor:
                    futures = {
                        executor.submit(get_enabled_services, project_id, debug, console, logger): 'services',
                        executor.submit(get_gke_clusters, project_id, debug, console, logger): 'gke_clusters',
                        executor.submit(get_cloud_sql_instances, project_id, debug, console, logger): 'sql_instances',
                        executor.submit(get_compute_instances, project_id, debug, console, logger): 'compute_instances',
                        executor.submit(get_cloud_run_services, project_id, debug, console, logger): 'cloud_run',
                        executor.submit(get_pubsub_topics, project_id, debug, console, logger): 'pubsub_topics',
                    }
                    
                    for future in as_completed(futures, timeout=120):
                        key = futures[future]
                        try:
                            data[key] = future.result(timeout=120)
                        except Exception as e:
                            logger.error(f"Error en {key} para {project_id}: {e}")
                            data[key] = []
            else:
                data['services'] = get_enabled_services(project_id, debug, console, logger)
                data['gke_clusters'] = get_gke_clusters(project_id, debug, console, logger)
                data['sql_instances'] = get_cloud_sql_instances(project_id, debug, console, logger)
                data['compute_instances'] = get_compute_instances(project_id, debug, console, logger)
                data['cloud_run'] = get_cloud_run_services(project_id, debug, console, logger)
                data['pubsub_topics'] = get_pubsub_topics(project_id, debug, console, logger)

            # Conteo de BDs por instancia Cloud SQL — se adelanta aquí (paralelo
            # dentro del proyecto) para que las tablas detalladas no re-consulten
            # al final, que era la pausa donde la consola parecía colgada.
            sql_db_counts = {}
            sql_task_names = [i.get('name', 'N/A') for i in data.get('sql_instances', [])[:10]]
            if sql_task_names:
                with ThreadPoolExecutor(max_workers=min(10, len(sql_task_names))) as executor:
                    futures = {
                        executor.submit(get_cloud_sql_database_count, project_id, iname, False, None, logger): iname
                        for iname in sql_task_names
                    }
                    for fut in as_completed(futures):
                        iname = futures[fut]
                        try:
                            sql_db_counts[iname] = fut.result()
                        except Exception:
                            sql_db_counts[iname] = "N/A"
            data['sql_db_counts'] = sql_db_counts

            # Enriquecimiento Shift-Left (opt-in): severidad por pod,
            # eventos Warning, errores de Cloud Logging y recomendaciones.
            if shift_left_enabled:
                try:
                    data['shift_left'] = enrich_project_shiftleft(
                        project_id, data.get('gke_clusters', []),
                        namespace=args.namespace,
                        hours=args.shift_left_hours,
                        debug=debug, logger=logger)
                except Exception as e:
                    logger.error(f"Error en enriquecimiento shift-left "
                                 f"de {project_id}: {e}")
                    data['shift_left'] = {'enabled': True, 'error': str(e)}

            return project_id, data
        
        # Procesar proyectos en paralelo si hay múltiples
        if len(project_ids) > 1 and use_parallel:
            if RICH_AVAILABLE and console and is_live_terminal():
                with _defer_console_prints(), Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
                    task = progress.add_task(f"[cyan]Procesando {len(project_ids)} proyectos en paralelo...", total=len(project_ids))
                    
                    with ThreadPoolExecutor(max_workers=min(len(project_ids), max_workers)) as executor:
                        futures = {executor.submit(process_project, pid): pid for pid in project_ids}
                        
                        for future in as_completed(futures, timeout=300):
                            project_id, data = future.result(timeout=300)
                            all_data[project_id] = data
                            progress.update(task, advance=1, description=f"[green]✓ {len(all_data)}/{len(project_ids)} proyectos procesados")
            else:
                print(f"Procesando {len(project_ids)} proyectos en paralelo...")
                with ThreadPoolExecutor(max_workers=min(len(project_ids), max_workers)) as executor:
                    futures = {executor.submit(process_project, pid): pid for pid in project_ids}
                    
                    for future in as_completed(futures, timeout=300):
                        project_id, data = future.result(timeout=300)
                        all_data[project_id] = data
                        print(f"✓ {len(all_data)}/{len(project_ids)} proyectos procesados")
        else:
            # Procesar proyectos secuencialmente
            for project_id in project_ids:
                if RICH_AVAILABLE and console and is_live_terminal():
                    with _defer_console_prints(), Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
                        task = progress.add_task(f"[cyan]Recopilando recursos de {project_id}...", total=None)
                        _, data = process_project(project_id)
                        all_data[project_id] = data
                        progress.update(task, description=f"[green]✓ Recursos recopilados de {project_id}")
                else:
                    print(f"Recopilando recursos de {project_id}...")
                    _, data = process_project(project_id)
                    all_data[project_id] = data
        
        # Mostrar tablas consolidadas de resumen y salud
        if RICH_AVAILABLE and console:
            console.print()
            console.print(create_consolidated_summary_table(all_data, console))
            console.print()
            console.print(create_consolidated_health_table(all_data, console))
            console.print()
            
            # Mostrar tablas detalladas de recursos consolidadas
            console.print("[bold cyan]═══════════════════════════════════════════════════════════════[/]")
            console.print("[bold cyan]📊 DETALLES DE RECURSOS (CONSOLIDADOS)[/]")
            console.print("[bold cyan]═══════════════════════════════════════════════════════════════[/]")
            console.print()
            # La fase de detalles consulta BDs por instancia Cloud SQL (puede tardar);
            # se muestra un spinner para que la consola no parezca colgada.
            if is_live_terminal():
                with _defer_console_prints(), console.status("[bold cyan]Generando detalles consolidados (contando bases de datos Cloud SQL)...[/]"):
                    work_items = create_consolidated_detailed_tables(all_data, console, logger)
            else:
                work_items = create_consolidated_detailed_tables(all_data, console, logger)

            if shift_left_enabled:
                print_shiftleft_report(all_data, console, logger)
        else:
            # Sin Rich no hay tablas detalladas ni enriquecimiento GKE;
            # el plan de trabajo cubre igual los hallazgos de all_data.
            work_items = collect_work_items(all_data)

        # Generar reporte consolidado para todos los proyectos
        print_consolidated_report(all_data, console, skipped_projects)
        report = generate_consolidated_report(all_data, skipped_projects,
                                              work_items)

        # Guardar en archivo
        script_dir = os.path.dirname(os.path.abspath(__file__))
        outcome_dir = str(get_output_dir("outcome"))
        os.makedirs(outcome_dir, exist_ok=True)
        
        filepaths = []
        
        # Generar JSON (siempre) - usar todos los proyectos
        json_filepath = export_to_json(
            all_data.get(project_ids[0], {}),
            project_ids[0],
            outcome_dir,
            "America/Mazatlan",
            all_data,
            logger,
            work_items
        )
        filepaths.append(json_filepath)

        # HTML standalone del Plan de Trabajo (siempre)
        try:
            wp_filepath = export_work_planning_html(
                work_items or [], outcome_dir, list(all_data.keys()))
            filepaths.append(wp_filepath)
        except Exception as e:
            if logger:
                logger.warning(f"No se pudo generar HTML del plan de trabajo: {e}")

        # Generar formato adicional si se especifica
        if args.output == "csv":
            csv_filepath = export_to_csv(all_data.get(project_ids[0], {}), project_ids[0], outcome_dir)
            filepaths.append(csv_filepath)
        elif args.output == "txt":
            txt_filepath = export_to_txt(report, project_ids[0], outcome_dir)
            filepaths.append(txt_filepath)
        
        # Generar HTML (siempre)
        try:
            if RICH_AVAILABLE and console and is_live_terminal():
                with console.status("[bold cyan]Generando dashboard HTML...[/]"):
                    html_filepath = generate_html_dashboard_file(json_filepath, outcome_dir, logger)
            else:
                html_filepath = generate_html_dashboard_file(json_filepath, outcome_dir, logger)
            filepaths.append(html_filepath)
        except Exception as e:
            if logger:
                logger.warning(f"No se pudo generar dashboard HTML: {e}")

        if RICH_AVAILABLE and console:
            console.print(f"\n[green]📁 Reportes guardados en:[/]")
            for fp in filepaths:
                console.print(f"  [green]✓[/] {fp}")
            console.print(f"[green]📋 Log de comandos:[/] {log_file}")
        else:
            print(f"\n📁 Reportes guardados en:")
            for fp in filepaths:
                print(f"  ✓ {fp}")
            print(f"📋 Log de comandos: {log_file}")
        
        logger.info(f"═══════════════════════════════════════════════════════════════")
        logger.info(f"Ejecución completada exitosamente")
        for fp in filepaths:
            logger.info(f"Reporte guardado en: {fp}")
        logger.info(f"═══════════════════════════════════════════════════════════════")
        
        # Mostrar resumen consolidado de ejecución
        print_consolidated_execution_summary(start_time, console, all_data, skipped_projects)
        
        # Mensaje final - Terminar automáticamente sin esperar entrada
        if RICH_AVAILABLE and console:
            console.print("\n[bold green]✓ Análisis completado. Retornando al menú...[/]")
        else:
            print("\n✓ Análisis completado. Retornando al menú...")
        
        return 0

    except Exception as e:
        if RICH_AVAILABLE and console:
            console.print(f"[red]❌ Error ejecutando el monitoreo: {e}[/]")
        else:
            print(f"❌ Error ejecutando el monitoreo: {e}")
        if debug:
            import traceback
            traceback.print_exc()
        
        # Mensaje final incluso en error - Terminar automáticamente
        if RICH_AVAILABLE and console:
            console.print("\n[bold yellow]⚠️ Error detectado. Retornando al menú...[/]")
        else:
            print("\n⚠️ Error detectado. Retornando al menú...")
        
        return 1


if __name__ == "__main__":
    sys.exit(main())


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORT
# ═══════════════════════════════════════════════════════════════════════════════

def export_results(data, output_format: str = "json", output_dir: str = "outcome"):
    """Exporta resultados usando ExportManager centralizado con fallback."""
    
    from pathlib import Path
    import json
    import csv
    from datetime import datetime
    
    output_path = Path(output_dir)
    output_path.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    if not EXPORT_MANAGER_AVAILABLE:
        # Fallback a exportación manual
        if output_format == "json":
            filepath = output_path / f"gcp_monitor_{ts}.json"
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump({"generated_at": datetime.now().isoformat(), "data": data}, f, indent=2, default=str)
        elif output_format == "csv":
            filepath = output_path / f"gcp_monitor_{ts}.csv"
            if isinstance(data, list) and data and isinstance(data[0], dict):
                with open(filepath, "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=data[0].keys())
                    writer.writeheader()
                    writer.writerows(data)
        else:
            return None
        
        print(f"✅ Resultados exportados a: {filepath}")
        return str(filepath)
    
    # Usar ExportManager
    manager = ExportManager("gcp_monitor", "1.0.0")
    
    summary = {"total_items": len(data) if isinstance(data, list) else 1}
    
    if output_format == "json":
        return manager.export_json(data if isinstance(data, list) else [data], summary=summary)
    elif output_format == "csv":
        return manager.export_csv(data if isinstance(data, list) else [data])
    elif output_format == "excel":
        return manager.export_excel(data if isinstance(data, list) else [data], sheet_name="Results", summary=summary)
    
    return None
