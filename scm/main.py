#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DevSecOps Toolbox - Main Launcher

Punto de entrada unificado para acceder a las herramientas de:
- Azure DevOps (azdo/tools.py)
- Google Cloud Platform (gcp/tools.py)
- Amazon Web Services (aws/tools.py)

Uso:
    python main.py               # TUI full-screen estilo k9s (default)
    python main.py --classic     # menú numerado clásico
"""

import os
import sys
import subprocess
import platform
import json
from pathlib import Path
from typing import Dict, Any, Optional

# stdout/stderr en UTF-8: sin esto, pipear la salida en Windows (cp1252)
# lanza UnicodeEncodeError al imprimir emojis/acentos. Va antes de
# _ensure_rich() (que imprime) y de la creación de la Console Rich.
def _force_utf8_stdio():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


_force_utf8_stdio()

# Precarga de la TUI en hilo daemon: 'import tui.app' jala textual completo
# (~1-4.5s, el mayor costo del arranque). Lanzarlo aquí lo solapa con la
# inicialización del módulo y el check de config; el import real en
# _try_run_tui() solo espera a que el hilo termine (import lock).
if __name__ == "__main__" and "--classic" not in sys.argv \
        and sys.stdout.isatty():
    import threading

    def _preload_tui():
        try:
            __import__("tui.app")
        except Exception:
            pass  # el error real lo reporta _try_run_tui()

    threading.Thread(target=_preload_tui, daemon=True).start()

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

    # Leer paquetes desde requirements.txt
    req_file = Path(__file__).parent / "requirements.txt"
    pip_args = [sys.executable, "-m", "pip", "install", "-q"]
    if req_file.exists():
        pip_args += ["-r", str(req_file)]
        print("📦 Instalando dependencias desde requirements.txt...")
    else:
        print("📦 Instalando rich para interfaz moderna...")
        pip_args.append("rich")

    try:
        subprocess.check_call(pip_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("✅ Dependencias instaladas correctamente.\n")
        return True
    except subprocess.CalledProcessError:
        print("⚠️  No se pudo instalar rich. Se usará interfaz básica.\n")
        return False

# Imports rich diferidos (lazy): 'from rich.console import …' cuesta
# ~0.4-1.2s y solo se usa en el menú clásico / prints con formato, no en
# la ruta TUI. Los nombres quedan como placeholders hasta que
# _init_rich() corra (ruta clásica o primer uso explícito); las funciones
# toleran RICH_AVAILABLE=False con fallbacks a print plano.
RICH_AVAILABLE = False
console = None
Console = Table = Panel = Text = Style = Align = Prompt = Status = None
ROUNDED = DOUBLE_EDGE = HEAVY = None
_RICH_INIT_DONE = False


def _init_rich():
    """Importa rich (instalándolo si falta) y publica los símbolos del módulo."""
    global RICH_AVAILABLE, console, _RICH_INIT_DONE
    global Console, Table, Panel, Text, Style, Align, Prompt, Status
    global ROUNDED, DOUBLE_EDGE, HEAVY
    if _RICH_INIT_DONE:
        return
    _RICH_INIT_DONE = True
    RICH_AVAILABLE = _ensure_rich()
    if RICH_AVAILABLE:
        from rich.align import Align
        from rich.box import DOUBLE_EDGE, HEAVY, ROUNDED
        from rich.console import Console
        from rich.panel import Panel
        from rich.prompt import Prompt
        from rich.status import Status
        from rich.style import Style
        from rich.table import Table
        from rich.text import Text
        console = Console()

# ═══════════════════════════════════════════════════════════════════════════════
# METADATA
# ═══════════════════════════════════════════════════════════════════════════════
__version__ = "1.8.41"
__author__ = "Harold Adrian"
__description__ = "DevSecOps Toolbox - Launcher Principal"

# Rutas
BASE_DIR = Path(__file__).parent.absolute()
HOST_PYTHON = sys.executable or "python"
CONFIG_FILE = BASE_DIR / "config.json"
CONFIG_TEMPLATE = BASE_DIR / "config.json.template"

# Configuración global cargada
_config: Optional[Dict[str, Any]] = None

# ═══════════════════════════════════════════════════════════════════════════════
# COLORES FALLBACK
# ═══════════════════════════════════════════════════════════════════════════════
class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'

# ═══════════════════════════════════════════════════════════════════════════════
# PLATAFORMAS DISPONIBLES
# ═══════════════════════════════════════════════════════════════════════════════
PLATFORMS = {
    "1": {
        "name": "Google Cloud Platform",
        "short": "GCP",
        "emoji": "☁️",
        "color": "gray",
        "path": "gcp/tools.py",
        "description": "22 herramientas SRE: monitoreo, IAM, networking, K8s, inventario y más",
        "status": "ready"
    },
    "2": {
        "name": "Azure Cloud Platform",
        "short": "AZURE",
        "emoji": "☁️",
        "color": "cyan",
        "path": "azure/tools.py",
        "description": "25 herramientas: monitoreo, IAM, AKS, App Service, SQL, networking y más",
        "status": "ready"
    },
    "3": {
        "name": "Amazon Web Services",
        "short": "AWS",
        "emoji": "☁️",
        "color": "yellow",
        "path": "aws/tools.py",
        "description": "IAM, RDS, VPC, EKS, ECR, EC2, Lambda, CloudWatch (13 herramientas)",
        "status": "ready"
    },
    "4": {
        "name": "Azure DevOps",
        "short": "AZDO",
        "emoji": "🔷",
        "color": "blue",
        "path": "azdo/tools.py",
        "description": "Herramientas para PRs, políticas de rama, releases y drift analysis",
        "status": "ready"
    },
    "5": {
        "name": "Terminal Scripts",
        "short": "TERMINAL",
        "emoji": "🐧",
        "color": "gray",
        "path": "terminal/tools.py",
        "description": "Scripts shell agnósticos: TLS, DB, K8s deployments, manifest diff (6 herramientas)",
        "status": "ready"
    },
    "6": {
        "name": "KPI Analyzer Pro",
        "short": "KPI",
        "emoji": "📊",
        "color": "green",
        "path": "kpi_analyzer/tools.py",
        "description": "Plataforma unificada: Análisis KPI, Health Score DORA, Dashboards profesionales, Consolidación multi-fuente (16 herramientas)",
        "status": "ready"
    },
    "Q": {
        "name": "Salir",
        "short": "EXIT",
        "emoji": "🚪",
        "color": "white",
        "path": None,
        "description": "Salir del launcher",
        "status": "exit"
    }
}

# ═══════════════════════════════════════════════════════════════════════════════
# INDICADORES DE ESTADO
# ═══════════════════════════════════════════════════════════════════════════════
STATUS_INDICATORS = {
    "ready": ("🟢", "green", "Disponible"),
    "coming_soon": ("🟡", "yellow", "Próximamente"),
    "error": ("🔴", "red", "Error"),
    "exit": ("🚪", "white", "Salir"),
}


# ═══════════════════════════════════════════════════════════════════════════════
# GESTIÓN DE CONFIGURACIÓN
# ═══════════════════════════════════════════════════════════════════════════════
def load_config() -> Optional[Dict[str, Any]]:
    """Carga la configuración desde config.json."""
    global _config
    
    if _config is not None:
        return _config
    
    if not CONFIG_FILE.exists():
        return None
    
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            _config = json.load(f)
        return _config
    except json.JSONDecodeError as e:
        if RICH_AVAILABLE and console:
            console.print(f"[red]❌ Error al parsear config.json: {e}[/red]")
        else:
            print(f"❌ Error al parsear config.json: {e}")
        return None
    except Exception as e:
        if RICH_AVAILABLE and console:
            console.print(f"[red]❌ Error al cargar config.json: {e}[/red]")
        else:
            print(f"❌ Error al cargar config.json: {e}")
        return None


def get_platform_config(platform_key: str) -> Optional[Dict[str, Any]]:
    """Obtiene la configuración específica de una plataforma."""
    config = load_config()
    if not config:
        return None
    
    platform_map = {
        "1": "gcp",
        "2": "azure",
        "3": "aws",
        "4": "azdo",
        "5": "terminal",
        "6": "kpi_analyzer"
    }
    
    platform_name = platform_map.get(platform_key)
    if not platform_name:
        return None
    
    return config.get(platform_name)


def is_platform_configured(platform_key: str) -> bool:
    """Verifica si una plataforma tiene configuración válida."""
    platform_config = get_platform_config(platform_key)
    
    # Verificaciones específicas por plataforma
    platform_map = {"1": "gcp", "2": "azure", "3": "aws", "4": "azdo", "5": "terminal", "6": "kpi_analyzer"}
    platform_name = platform_map.get(platform_key)
    
    if not platform_config:
        return False
    
    # Verificar si está habilitada
    if not platform_config.get("enabled", True):
        return False
    
    if platform_name == "azdo":
        # AZDO requiere PAT y organización
        return bool(platform_config.get("pat") and 
                   platform_config.get("organization_url") and
                   "<TU_" not in str(platform_config.get("pat", "")) and
                   "<TU_" not in str(platform_config.get("organization_url", "")))
    
    elif platform_name == "gcp":
        # GCP requiere project_id
        return bool(platform_config.get("project_id") and
                   "<TU_" not in str(platform_config.get("project_id", "")))
    
    elif platform_name == "azure":
        # Azure requiere subscription_id
        return bool(platform_config.get("subscription_id") and
                   "<TU_" not in str(platform_config.get("subscription_id", "")))
    
    elif platform_name == "aws":
        # AWS requiere profile o credentials
        creds = platform_config.get("credentials", {})
        cred_type = creds.get("type", "profile")
        if cred_type == "profile":
            return bool(platform_config.get("profile"))
        elif cred_type == "keys":
            return bool(creds.get("access_key_id") and creds.get("secret_access_key"))
        return True
    
    elif platform_name == "terminal":
        # Terminal no requiere configuración especial
        return True
    
    elif platform_name == "kpi_analyzer":
        # KPI Analyzer no requiere configuración especial
        return True
    
    return True


def get_config_status() -> Dict[str, str]:
    """Obtiene el estado de configuración de cada plataforma."""
    config = load_config()
    status = {}
    
    for key in ["1", "2", "3", "4", "5", "6"]:
        if not config:
            status[key] = "no_config"
        elif is_platform_configured(key):
            status[key] = "configured"
        else:
            status[key] = "incomplete"
    
    return status


def validate_platform_authentication(platform_key: str) -> bool:
    """Valida la autenticación de una plataforma y ejecuta login si es necesario."""
    config = load_config()
    if not config:
        return True  # Sin config, permitir continuar
    
    auth_config = config.get("auth", {}).get("login", {})
    
    platform_map = {"1": "gcp", "2": "azure", "3": "aws", "4": "azdo", "5": "terminal", "6": "kpi_analyzer"}
    platform_name = platform_map.get(platform_key)
    
    if not platform_name or platform_name in ["terminal", "kpi_analyzer"]:
        return True  # No requieren autenticación
    
    platform_auth = auth_config.get(platform_name, {})
    
    if not platform_auth.get("enabled", True):
        return True  # Autenticación deshabilitada
    
    if platform_name == "gcp":
        # Validar autenticación GCP
        try:
            result = subprocess.run(
                ["gcloud", "auth", "list", "--filter=status:ACTIVE", "--format=value(account)"],
                capture_output=True,
                text=True,
                timeout=platform_auth.get("timeout_seconds", 30)
            )
            if result.returncode == 0 and result.stdout.strip():
                return True  # Ya autenticado
            
            if platform_auth.get("auto_login"):
                if RICH_AVAILABLE and console:
                    console.print("[yellow]⚠️ GCP no autenticado. Ejecutando gcloud auth login...[/yellow]")
                else:
                    print("⚠️ GCP no autenticado. Ejecutando gcloud auth login...")
                
                subprocess.run(["gcloud", "auth", "login"], check=False)
                return True
        except Exception as e:
            if RICH_AVAILABLE and console:
                console.print(f"[yellow]⚠️ No se pudo validar autenticación GCP: {e}[/yellow]")
            return True  # Permitir continuar
    
    elif platform_name == "azure":
        # Validar autenticación Azure
        try:
            result = subprocess.run(
                ["az", "account", "show"],
                capture_output=True,
                text=True,
                timeout=platform_auth.get("timeout_seconds", 30)
            )
            if result.returncode == 0:
                return True  # Ya autenticado
            
            if platform_auth.get("auto_login"):
                if RICH_AVAILABLE and console:
                    console.print("[yellow]⚠️ Azure no autenticado. Ejecutando az login...[/yellow]")
                else:
                    print("⚠️ Azure no autenticado. Ejecutando az login...")
                
                subprocess.run(["az", "login"], check=False)
                return True
        except Exception as e:
            if RICH_AVAILABLE and console:
                console.print(f"[yellow]⚠️ No se pudo validar autenticación Azure: {e}[/yellow]")
            return True  # Permitir continuar
    
    elif platform_name == "aws":
        # Validar autenticación AWS
        try:
            result = subprocess.run(
                ["aws", "sts", "get-caller-identity"],
                capture_output=True,
                text=True,
                timeout=platform_auth.get("timeout_seconds", 30)
            )
            if result.returncode == 0:
                return True  # Ya autenticado
            
            if platform_auth.get("auto_login"):
                if RICH_AVAILABLE and console:
                    console.print("[yellow]⚠️ AWS no autenticado. Ejecutando aws configure...[/yellow]")
                else:
                    print("⚠️ AWS no autenticado. Ejecutando aws configure...")
                
                subprocess.run(["aws", "configure"], check=False)
                return True
        except Exception as e:
            if RICH_AVAILABLE and console:
                console.print(f"[yellow]⚠️ No se pudo validar autenticación AWS: {e}[/yellow]")
            return True  # Permitir continuar
    
    elif platform_name == "azdo":
        # Validar que PAT esté configurado
        platform_config = get_platform_config(platform_key)
        if platform_config and platform_config.get("pat") and "<TU_" not in str(platform_config.get("pat", "")):
            return True
        
        if RICH_AVAILABLE and console:
            console.print("[yellow]⚠️ Azure DevOps: PAT no configurado en config.json[/yellow]")
        else:
            print("⚠️ Azure DevOps: PAT no configurado en config.json")
        return True  # Permitir continuar
    
    return True


def prepare_env_for_platform(platform_key: str) -> Dict[str, str]:
    """Prepara variables de entorno con la configuración de la plataforma."""
    env = os.environ.copy()
    config = load_config()
    
    if not config:
        return env
    
    platform_config = get_platform_config(platform_key)
    global_config = config.get("global", {})
    
    # Variables globales
    if global_config.get("debug"):
        env["DEVSECOPS_DEBUG"] = "1"
    if global_config.get("verbose"):
        env["DEVSECOPS_VERBOSE"] = "1"
    if global_config.get("log_commands"):
        env["DEVSECOPS_LOG_COMMANDS"] = "1"
    if global_config.get("output_dir"):
        output_dir = Path(global_config["output_dir"])
        if not output_dir.is_absolute():
            output_dir = BASE_DIR / output_dir
        env["DEVSECOPS_OUTPUT_DIR"] = str(output_dir.resolve())
    
    # Proxy
    proxy = global_config.get("proxy", {})
    if proxy.get("enabled"):
        if proxy.get("http"):
            env["HTTP_PROXY"] = proxy["http"]
        if proxy.get("https"):
            env["HTTPS_PROXY"] = proxy["https"]
        if proxy.get("no_proxy"):
            env["NO_PROXY"] = ",".join(proxy["no_proxy"])
    
    if not platform_config:
        return env
    
    # Variables específicas por plataforma
    platform_map = {"1": "gcp", "2": "azure", "3": "aws", "4": "azdo", "5": "terminal", "6": "kpi_analyzer"}
    platform_name = platform_map.get(platform_key)
    
    if platform_name == "azdo":
        if platform_config.get("organization_url"):
            env["AZDO_ORG_URL"] = platform_config["organization_url"]
        if platform_config.get("project"):
            env["AZDO_PROJECT"] = platform_config["project"]
        azdo_projects = platform_config.get("projects")
        if isinstance(azdo_projects, list) and azdo_projects:
            env["AZDO_PROJECTS"] = ",".join(str(p) for p in azdo_projects)
        if platform_config.get("pat"):
            env["AZDO_PAT"] = platform_config["pat"]
        defaults = platform_config.get("defaults", {})
        if defaults.get("timezone"):
            env["AZDO_TIMEZONE"] = defaults["timezone"]
    
    elif platform_name == "gcp":
        if platform_config.get("project_id"):
            env["GCP_PROJECT_ID"] = platform_config["project_id"]
            env["CLOUDSDK_CORE_PROJECT"] = platform_config["project_id"]
        if platform_config.get("region"):
            env["GCP_REGION"] = platform_config["region"]
        creds = platform_config.get("credentials", {})
        if creds.get("service_account_key_path"):
            env["GOOGLE_APPLICATION_CREDENTIALS"] = creds["service_account_key_path"]
        k8s = platform_config.get("kubernetes", {})
        if k8s.get("cluster_name"):
            env["GKE_CLUSTER_NAME"] = k8s["cluster_name"]
        if k8s.get("cluster_region"):
            env["GKE_CLUSTER_REGION"] = k8s["cluster_region"]
    
    elif platform_name == "azure":
        if platform_config.get("subscription_id"):
            env["AZURE_SUBSCRIPTION_ID"] = platform_config["subscription_id"]
        if platform_config.get("tenant_id"):
            env["AZURE_TENANT_ID"] = platform_config["tenant_id"]
        if platform_config.get("region"):
            env["AZURE_REGION"] = platform_config["region"]
        creds = platform_config.get("credentials", {})
        if creds.get("type") == "service_principal":
            if creds.get("client_id"):
                env["AZURE_CLIENT_ID"] = creds["client_id"]
            if creds.get("client_secret"):
                env["AZURE_CLIENT_SECRET"] = creds["client_secret"]
        k8s = platform_config.get("kubernetes", {})
        if k8s.get("cluster_name"):
            env["AKS_CLUSTER_NAME"] = k8s["cluster_name"]
        if k8s.get("cluster_region"):
            env["AKS_CLUSTER_REGION"] = k8s["cluster_region"]
        if k8s.get("resource_group"):
            env["AZURE_RESOURCE_GROUP"] = k8s["resource_group"]
    
    elif platform_name == "aws":
        if platform_config.get("profile"):
            env["AWS_PROFILE"] = platform_config["profile"]
        if platform_config.get("region"):
            env["AWS_DEFAULT_REGION"] = platform_config["region"]
            env["AWS_REGION"] = platform_config["region"]
        creds = platform_config.get("credentials", {})
        if creds.get("type") == "keys":
            if creds.get("access_key_id"):
                env["AWS_ACCESS_KEY_ID"] = creds["access_key_id"]
            if creds.get("secret_access_key"):
                env["AWS_SECRET_ACCESS_KEY"] = creds["secret_access_key"]
            if creds.get("session_token"):
                env["AWS_SESSION_TOKEN"] = creds["session_token"]
    
    return env


def print_config_status():
    """Muestra el estado de configuración."""
    config = load_config()
    status = get_config_status()
    
    if RICH_AVAILABLE and console:
        if not config:
            console.print(Panel(
                "[yellow]⚠️ No se encontró config.json[/yellow]\n"
                f"[dim]Copia config.json.template a config.json y configura tus credenciales.[/dim]",
                title="📋 Configuración",
                border_style="yellow",
                expand=False
            ))
        else:
            status_lines = []
            platform_names = {"1": "GCP", "2": "AZURE", "3": "AZDO", "4": "AWS", "5": "TERMINAL", "6": "KPI"}
            for key, name in platform_names.items():
                st = status.get(key, "no_config")
                if st == "configured":
                    status_lines.append(f"[green]✅ {name}[/green]")
                elif st == "incomplete":
                    status_lines.append(f"[yellow]⚠️ {name} (incompleto)[/yellow]")
                else:
                    status_lines.append(f"[dim]❌ {name}[/dim]")
            
            console.print(Panel(
                "  ".join(status_lines),
                title="📋 Estado de Configuración",
                border_style="cyan",
                expand=False
            ))
    else:
        if not config:
            print(f"{Colors.WARNING}⚠️ No se encontró config.json{Colors.ENDC}")
        else:
            print(f"{Colors.CYAN}Estado de configuración:{Colors.ENDC}")
            for key, name in {"1": "GCP", "2": "AZURE", "3": "AZDO", "4": "AWS", "5": "TERMINAL", "6": "KPI"}.items():
                st = status.get(key, "no_config")
                symbol = "✅" if st == "configured" else "⚠️" if st == "incomplete" else "❌"
                print(f"  {symbol} {name}")


def clear_screen():
    """Limpia la pantalla de la consola."""
    if platform.system() == "Windows":
        os.system('cls')
    else:
        os.system('clear')


def print_header_rich():
    """Imprime el encabezado con Rich."""
    clear_screen()
    
    title = Text()
    title.append("🛡️  ", style="bold white")
    title.append("DevSecOps Toolbox", style="bold cyan")
    title.append("  🛡️", style="bold white")

    subtitle = Text()
    subtitle.append(f"v{__version__}", style="bold green")
    subtitle.append(" | ", style="dim")
    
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
    """Imprime el encabezado sin Rich."""
    clear_screen()
    print(f"{'='*60}")
    print(f"{'DEVSECOPS TOOLBOX':^60}")
    print(f"{__description__:^60}")
    print(f"{'='*60}\n")


def print_header():
    """Imprime el encabezado del menú."""
    if RICH_AVAILABLE and console:
        print_header_rich()
    else:
        print_header_fallback()


def print_menu_rich():
    """Muestra el menú con Rich."""
    config_status = get_config_status()
    platform_map = {"1": "GCP", "2": "AZURE", "3": "AZDO", "4": "AWS", "5": "TERMINAL", "6": "KPI"}

    table = Table(
        title="🚀 Seleccione una Plataforma",
        title_style="bold white",
        box=ROUNDED,
        header_style="bold cyan",
        border_style="blue",
        show_lines=False,
        pad_edge=True,
        expand=False,
    )
    
    table.add_column("#", justify="center", style="bold white", width=4)
    table.add_column("Plataforma", justify="left", width=28)
    table.add_column("Config", justify="center", width=8)
    table.add_column("Descripción", justify="left", style="dim", min_width=45)
    
    for key, platform in PLATFORMS.items():
        status = platform.get("status", "ready")
        
        # Estilo según estado
        if status == "coming_soon":
            name_style = "yellow dim"
            key_style = "yellow dim"
        elif status == "exit":
            name_style = "white"
            key_style = "bold yellow"
        else:
            name_style = platform.get("color", "white")
            key_style = "bold cyan"
        
        emoji = platform.get('emoji', '⚙️')
        platform_name = f"{emoji} {platform['name']}"
        
        # Config status badge
        if key in platform_map:
            cfg = config_status.get(key, "no_config")
            if cfg == "configured":
                config_badge = "[green]✅[/green]"
            elif cfg == "incomplete":
                config_badge = "[yellow]⚠️[/yellow]"
            else:
                config_badge = "[dim]—[/dim]"
        elif status == "exit":
            config_badge = ""
        else:
            config_badge = ""
        
        table.add_row(
            f"[{key_style}]{key}[/{key_style}]",
            f"[{name_style}]{platform_name}[/{name_style}]",
            config_badge,
            platform.get("description", "")
        )
    
    console.print(table)
    console.print()


def print_menu_fallback():
    """Muestra el menú sin Rich."""
    print(f"{Colors.BOLD}Seleccione una Plataforma:{Colors.ENDC}\n")
    
    for key, platform in PLATFORMS.items():
        status = platform.get("status", "ready")
        indicator = STATUS_INDICATORS.get(status, STATUS_INDICATORS["ready"])
        
        if status == "coming_soon":
            style = Colors.WARNING
        elif status == "exit":
            style = Colors.WARNING
        else:
            style = Colors.CYAN
        
        emoji = platform.get('emoji', '⚙️')
        print(f"  {style}[{key}]{Colors.ENDC} {indicator[0]} {emoji} {platform['name']}")
        print(f"      {platform.get('description', '')}")
    print()


def print_menu():
    """Muestra el menú principal."""
    if RICH_AVAILABLE and console:
        print_menu_rich()
    else:
        print_menu_fallback()


def launch_platform(platform_key: str):
    """Lanza el tools.py de la plataforma seleccionada."""
    if platform_key not in PLATFORMS:
        if RICH_AVAILABLE and console:
            console.print("[red]❌ Opción no válida.[/red]")
        else:
            print(f"{Colors.FAIL}Opción no válida.{Colors.ENDC}")
        return
    
    platform = PLATFORMS[platform_key]
    
    if platform_key == "Q":
        if RICH_AVAILABLE and console:
            console.print("\n[bold green]👋 Saliendo...[/bold green]")
        else:
            print(f"\n{Colors.GREEN}Saliendo...{Colors.ENDC}")
        sys.exit(0)
    
    if platform.get("status") == "coming_soon":
        if RICH_AVAILABLE and console:
            console.print(f"\n[yellow]⚠️ {platform['name']} estará disponible próximamente.[/yellow]")
        else:
            print(f"\n{Colors.WARNING}⚠️ {platform['name']} estará disponible próximamente.{Colors.ENDC}")
        input("\nPresione Enter para continuar...")
        return
    
    tools_path = BASE_DIR / platform["path"]
    
    if not tools_path.exists():
        if RICH_AVAILABLE and console:
            console.print(f"\n[red]❌ No se encontró: {tools_path}[/red]")
        else:
            print(f"\n{Colors.FAIL}❌ No se encontró: {tools_path}{Colors.ENDC}")
        input("\nPresione Enter para continuar...")
        return
    
    # Validar autenticación de la plataforma
    validate_platform_authentication(platform_key)
    
    # Preparar variables de entorno con configuración
    env = prepare_env_for_platform(platform_key)

    # Asegurar que scm/ está en PYTHONPATH para imports compartidos (utils.py, search_module.py)
    # Esto es crítico para que los subdirectorios (gcp/, azdo/, aws/) puedan importar módulos de scm/
    scm_path = str(BASE_DIR)
    existing_pp = env.get("PYTHONPATH", "")
    
    # Construir PYTHONPATH con scm/ primero para asegurar que se encuentren los módulos compartidos
    pythonpath_parts = [scm_path]
    if existing_pp:
        # Agregar paths existentes que no sean scm_path
        for path in existing_pp.split(os.pathsep):
            if path and path != scm_path:
                pythonpath_parts.append(path)
    
    env["PYTHONPATH"] = os.pathsep.join(pythonpath_parts)

    # Mostrar mensaje de transición con spinner
    emoji = platform.get('emoji', '⚙️')
    if RICH_AVAILABLE and console:
        with console.status(f"[bold cyan]🚀 Lanzando {emoji} {platform['name']}...[/bold cyan]", spinner="dots"):
            pass
        console.print(f"[bold cyan]🚀 Lanzando {emoji} {platform['name']}...[/bold cyan]\n")
    else:
        print(f"\n{Colors.CYAN}🚀 Lanzando {emoji} {platform['name']}...{Colors.ENDC}\n")
    
    # Ejecutar el tools.py de la plataforma con las variables de entorno
    try:
        result = subprocess.run([HOST_PYTHON, str(tools_path)], check=False, env=env)
        if result.returncode != 0:
            # El launcher hijo terminó con error (traceback arriba). Pausar
            # antes de que el menú limpie la pantalla y borre el error.
            print(f"\n{Colors.WARNING}⚠️  El launcher de {platform['name']} terminó con código {result.returncode}.{Colors.ENDC}")
            print(f"{Colors.DIM}Si hay un traceback arriba, cópialo antes de continuar.{Colors.ENDC}")
            input("\nPresione Enter para continuar...")
    except KeyboardInterrupt:
        if RICH_AVAILABLE and console:
            console.print("\n[yellow]↩️  Regresando al menú principal...[/yellow]")
        else:
            print(f"\n{Colors.WARNING}Regresando al menú principal...{Colors.ENDC}")
    except Exception as e:
        if RICH_AVAILABLE and console:
            console.print(f"\n[red]❌ Error al ejecutar: {e}[/red]")
        else:
            print(f"\n{Colors.FAIL}❌ Error al ejecutar: {e}{Colors.ENDC}")
        input("\nPresione Enter para continuar...")


def show_config_details():
    """Muestra detalles de la configuración actual."""
    config = load_config()
    
    if RICH_AVAILABLE and console:
        if not config:
            console.print(Panel(
                "[yellow]⚠️ No se encontró config.json[/yellow]\n\n"
                f"[white]Para configurar el toolbox:[/white]\n"
                f"  1. Copia [cyan]config.json.template[/cyan] a [cyan]config.json[/cyan]\n"
                f"  2. Edita config.json con tus credenciales\n"
                f"  3. Reinicia el launcher\n\n"
                f"[dim]Ruta: {CONFIG_FILE}[/dim]",
                title="📋 Configuración",
                border_style="yellow",
                expand=False
            ))
        else:
            # Mostrar configuración por plataforma
            table = Table(title="📋 Configuración Actual", box=ROUNDED, border_style="cyan")
            table.add_column("Plataforma", style="bold white")
            table.add_column("Estado", justify="center")
            table.add_column("Detalles", style="dim")
            
            # GCP
            gcp = config.get("gcp", {})
            gcp_status = "✅" if is_platform_configured("1") else "⚠️"
            gcp_details = f"Project: {gcp.get('project_id', 'N/A')[:30]}"
            table.add_row("☁️ GCP", f"[green]{gcp_status}[/]" if gcp_status == "✅" else f"[yellow]{gcp_status}[/]", gcp_details)
            
            # AZURE
            azure = config.get("azure", {})
            azure_status = "✅" if is_platform_configured("2") else "⚠️"
            azure_details = f"Subscription: {azure.get('subscription_id', 'N/A')[:30]}"
            table.add_row("☁️ Azure", f"[green]{azure_status}[/]" if azure_status == "✅" else f"[yellow]{azure_status}[/]", azure_details)
            
            # AZDO
            azdo = config.get("azdo", {})
            azdo_status = "✅" if is_platform_configured("3") else "⚠️"
            org_url = azdo.get("organization_url", "N/A")
            azdo_details = f"Org: {org_url.replace('https://dev.azure.com/', '')[:25]}"
            table.add_row("🔷 Azure DevOps", f"[green]{azdo_status}[/]" if azdo_status == "✅" else f"[yellow]{azdo_status}[/]", azdo_details)
            
            # AWS
            aws = config.get("aws", {})
            aws_status = "✅" if is_platform_configured("4") else "⚠️"
            aws_details = f"Profile: {aws.get('profile', 'N/A')} | Region: {aws.get('region', 'N/A')}"
            table.add_row("🟠 AWS", f"[green]{aws_status}[/]" if aws_status == "✅" else f"[yellow]{aws_status}[/]", aws_details)
            
            console.print(table)
            console.print(f"\n[dim]Archivo de configuración: {CONFIG_FILE}[/dim]")
    else:
        if not config:
            print(f"\n{Colors.WARNING}⚠️ No se encontró config.json{Colors.ENDC}")
            print(f"Copia config.json.template a config.json y configura tus credenciales.")
        else:
            print(f"\n{Colors.BOLD}📋 Configuración Actual{Colors.ENDC}")
            for name, key in [("GCP", "gcp"), ("AZDO", "azdo"), ("AWS", "aws")]:
                plat = config.get(key, {})
                status = "✅" if plat else "❌"
                print(f"  {status} {name}")
    
    input("\nPresione Enter para continuar...")


def show_info():
    """Muestra información sobre el toolbox."""
    if RICH_AVAILABLE and console:
        info_text = Text()
        info_text.append("\n📋 DevSecOps Toolbox\n\n", style="bold cyan")
        info_text.append("Este launcher proporciona acceso unificado a herramientas\n", style="white")
        info_text.append("para múltiples plataformas cloud y DevOps.\n\n", style="white")
        info_text.append("Plataformas soportadas:\n", style="bold white")
        info_text.append("  • GCP: ", style="cyan")
        info_text.append("22 herramientas SRE\n", style="white")
        info_text.append("  • Azure DevOps: ", style="blue")
        info_text.append("PRs, políticas, releases\n", style="white")
        info_text.append("  • AWS: ", style="yellow")
        info_text.append("13 herramientas DevSecOps\n", style="white")
        
        panel = Panel(info_text, title="ℹ️ Información", border_style="cyan", box=ROUNDED)
        console.print(panel)
    else:
        print(f"\n{Colors.BOLD}📋 DevSecOps Toolbox{Colors.ENDC}")
        print("Este launcher proporciona acceso unificado a herramientas")
        print("para múltiples plataformas cloud y DevOps.")
    
    input("\nPresione Enter para continuar...")


def _wizard_needed() -> bool:
    """Pre-chequeo rápido: ¿config.json falta/incompleto? (~70ms)

    `setup/__init__.py` importa `setup.wizard` (y todos sus steps → rich)
    eagerly, así que `from setup.wizard import SetupWizard` costaba
    ~0.5-0.9s en CADA arranque aunque el wizard nunca corriera. Aquí se
    carga `config_validator.py` standalone (sin pasar por setup/__init__)
    y se decide con las mismas constantes — ante cualquier error retorna
    True (conservador: el wizard real re-valida igual)."""
    if not CONFIG_FILE.exists():
        return True
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_cfg_validator",
            BASE_DIR / "setup" / "validators" / "config_validator.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cv = mod.ConfigValidator
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            config = json.load(f)
    except Exception:
        return True
    for section in cv.REQUIRED_SECTIONS:
        section_data = config.get(section, {})
        if not isinstance(section_data, dict):
            return True
        for field in cv.SECTION_REQUIRED_FIELDS.get(section, []):
            value = str(section_data.get(field, ""))
            if not value or cv.PLACEHOLDER_PATTERN.search(value):
                return True
    return False


def _run_setup_wizard_if_needed():
    """Ejecuta el wizard de configuracion si config.json no existe o esta incompleto."""
    if not _wizard_needed():
        return
    try:
        from setup.wizard import SetupWizard
        wizard = SetupWizard(CONFIG_FILE, CONFIG_TEMPLATE, console=console if RICH_AVAILABLE else None)
        if wizard.should_run():
            if RICH_AVAILABLE and console:
                console.print("[cyan]🔧 Primera ejecucion detectada. Iniciando wizard de configuracion...[/cyan]\n")
            else:
                print("Primera ejecucion detectada. Iniciando wizard de configuracion...\n")
            wizard.run()
            global _config
            _config = None  # Forzar recarga del config recien creado
    except ImportError:
        pass  # setup package no disponible, continuar sin wizard
    except Exception as e:
        if RICH_AVAILABLE and console:
            console.print(f"[yellow]Wizard omitido: {e}[/yellow]")
        else:
            print(f"Wizard omitido: {e}")


def _ensure_textual() -> bool:
    """Verifica si textual está instalado; si no, lo instala automáticamente.

    _ensure_rich() solo procesa requirements.txt cuando `rich` falta: si el
    usuario ya tiene rich instalado, textual nunca se instala y la TUI cae
    silenciosamente al menú clásico. Este check es independiente.
    """
    try:
        import textual  # noqa: F401
        return True
    except ImportError:
        pass

    print("📦 Instalando textual para la TUI (interfaz mejorada)...")
    pip_args = [sys.executable, "-m", "pip", "install", "-q", "textual>=8.2.0,<9.0"]
    # PEP 668 (Ubuntu >=23.04): pip rechaza instalar fuera de venv; se reintenta
    # con --user --break-system-packages, el mismo escape del instalador.
    for extra in ([], ["--user", "--break-system-packages"]):
        try:
            subprocess.check_call(pip_args + extra,
                                  stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
            print("✅ textual instalado correctamente.\n")
            return True
        except subprocess.CalledProcessError:
            continue
    return False


def _try_run_tui() -> bool:
    """Intenta lanzar la TUI estilo k9s (Textual). Retorna True si corrió.

    La TUI es la entrada por defecto. ``--classic`` fuerza el menú
    numerado clásico. ``--k9s-style`` se acepta por compatibilidad.
    """
    if "--classic" in sys.argv:
        return False
    if not sys.stdout.isatty():
        print("⚠️  TUI requiere terminal interactiva (TTY) — usando menú clásico.\n",
              file=sys.stderr)
        return False
    # feedback inmediato: 'import textual' tarda ~1-4.5s (framework
    # completo) — sin esta línea la pantalla queda en negro ese tiempo
    print("⏳ DevSecOps Toolbox — cargando interfaz…", flush=True)
    if not _ensure_textual():
        print("⚠️  TUI no disponible (no se pudo instalar textual) — usando menú clásico.\n")
        print("    (instala textual: pip install 'textual>=8.2.0,<9.0')\n")
        return False
    try:
        from tui.app import ToolboxApp
    except ImportError:
        try:
            from scm.tui.app import ToolboxApp
        except ImportError as e:
            print(f"⚠️  TUI no disponible ({e}) — usando menú clásico.\n")
            print("    (instala textual: pip install textual)\n")
            return False
    try:
        ToolboxApp().run()
        return True
    except Exception as e:
        print(f"⚠️  TUI no disponible ({e}) — usando menú clásico.\n")
        return False


def main():
    """Función principal del menú."""
    # Ejecutar wizard de configuracion en primera ejecucion
    _run_setup_wizard_if_needed()

    # TUI por defecto; --classic fuerza el menú numerado
    if _try_run_tui():
        return

    _init_rich()  # menú clásico sí necesita rich

    while True:
        try:
            print_header()
            print_config_status()
            console.print() if RICH_AVAILABLE and console else print()
            print_menu()
            
            # Tip
            if RICH_AVAILABLE and console:
                console.print("[dim]💡 Tip: 'info' = información | 'config' = estado de configuración[/dim]\n")
                choice = Prompt.ask("[bold cyan]Seleccione una opción[/]", default="Q").strip().upper()
            else:
                choice = input(f"{Colors.BOLD}Seleccione una opción: {Colors.ENDC}").strip().upper()
            
            if choice == "INFO":
                show_info()
            elif choice == "CONFIG":
                show_config_details()
            elif choice in PLATFORMS:
                launch_platform(choice)
            else:
                if RICH_AVAILABLE and console:
                    console.print("[red]❌ Opción no válida. Intente de nuevo.[/red]")
                else:
                    print(f"\n{Colors.FAIL}Opción no válida. Por favor, intente de nuevo.{Colors.ENDC}")
                input("\nPresione Enter para continuar...")
                
        except KeyboardInterrupt:
            if RICH_AVAILABLE and console:
                console.print("\n[bold yellow]👋 Saliendo...[/bold yellow]")
            else:
                print(f"\n{Colors.WARNING}Saliendo...{Colors.ENDC}")
            sys.exit(0)
        except Exception as e:
            if RICH_AVAILABLE and console:
                console.print(f"\n[red]❌ Error inesperado: {e}[/red]")
            else:
                print(f"\n{Colors.FAIL}Error inesperado: {e}{Colors.ENDC}")
            input("\nPresione Enter para continuar...")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n{Colors.WARNING}Saliendo...{Colors.ENDC}")
        sys.exit(0)
