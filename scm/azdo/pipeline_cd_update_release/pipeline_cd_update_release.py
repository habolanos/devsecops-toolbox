#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Azure DevOps Release Pipeline - Update Release

Actualiza un Release existente por releaseId mediante PATCH API.
Permite modificar variables globales, variables por environment, status y descripcion.
Incluye backup automatico antes de modificar, dry-run y trazabilidad completa.

Uso:
    python pipeline_cd_update_release.py --release-id 987 --pat TOKEN \\
        --set-var GIT_USER=deploy --set-var GIT_PASS=secret \\
        --set-env-var QA,NODE_VERSION=18 --abandon --dry-run
"""

import argparse
import base64
import copy
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import urllib.request
import urllib.error

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False

from rich.console import Console
from rich.table import Table
from rich.panel import Panel

try:
    from export_manager import ExportManager
    EXPORT_MANAGER_AVAILABLE = True
except ImportError:
    EXPORT_MANAGER_AVAILABLE = False


console = Console()

__version__ = "1.8.35"
__author__ = "Harold Adrian"

API_VERSION = "7.0"


class Colors:
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    MAGENTA = '\033[95m'


_OUTPUT_DIR = "outcome"


def load_config() -> Dict:
    """Carga configuracion desde scm/config.json si existe."""
    global _OUTPUT_DIR
    config_file = Path(__file__).parent.parent.parent / "config.json"
    if config_file.exists():
        try:
            with open(config_file, 'r', encoding='utf-8') as f:
                config = json.load(f)
                azdo_config = config.get('azdo', {})
                org_url = azdo_config.get('organization_url', '')
                organization = org_url.split('/')[-1] if org_url else ''
                global_cfg = config.get('global', {})
                output_dir = global_cfg.get('output_dir', 'outcome')
                if not Path(output_dir).is_absolute():
                    output_dir = str(config_file.parent / output_dir)
                _OUTPUT_DIR = output_dir
                base_config = {
                    'organization': organization,
                    'project': azdo_config.get('project', ''),
                    'pat': azdo_config.get('pat', ''),
                    'output_dir': output_dir,
                }
                pipeline_config = azdo_config.get('pipeline_update_release', {})
                base_config.update(pipeline_config)
                return base_config
        except Exception as e:
            print(f"{Colors.YELLOW}⚠ No se pudo cargar config.json: {e}{Colors.ENDC}")
    return {}


def load_template(template_path: str) -> Dict:
    """
    Carga un template YAML para actualizacion de releases.

    Estructura nueva (con search):
        metadata:
          name: "..."
          version: "1.0"
          description: "..."
        search:
          stages:
            - name: "*"          # o "QA", "PROD", etc.
          variables:             # search_value: solo actualizar si coincide
            - name: "branchConfig"
              value: "config-cadenaSuministro"
          release_ids: []        # alternativa a release.ids
        release:
          ids: []
        update:
          global_vars:
            - name: "VAR_NAME"
              value: "new_value"
          env_vars:
            - name: "NODE_VERSION"   # sin stage (viene de search.stages)
              value: "18"
          tasks:
            - name: "get file k8-manifest"
              fields:
                - path: "inputs.script"
                  old_value: "old"
                  new_value: "new"
          abandon: false
          description: "..."
        options:
          dry_run: false
          backup_path: "./outcome/backups"

    Estructura antigua (sin search, backward compatible):
        update:
          env_vars:
            - stage: "QA"
              name: "NODE_VERSION"
              value: "18"
              search_value: "old_value"   # opcional

    Campos opcionales por variable (global_vars y env_vars):
            - isSecret: true|false   # marca/desmarca el flag secreto
            - action: remove         # elimina la variable (ignora value)
            - allowOverride: true|false  # 'settable at release time'
                                         # (default: preserva el actual; si la
                                         # variable es nueva -> true)

    Returns:
        Dict con keys: release_ids, global_vars, env_vars, env_var_search_values,
                       task_updates, search_stages, abandon, description, dry_run, backup_path
    """
    if not YAML_AVAILABLE:
        raise ImportError("PyYAML no esta instalado. Instala con: pip install pyyaml")

    path = Path(template_path)
    if not path.exists():
        raise FileNotFoundError(f"Template no encontrado: {template_path}")

    content = path.read_text(encoding='utf-8')
    template = yaml.safe_load(content)

    if not isinstance(template, dict):
        raise ValueError("Template invalido: debe ser un diccionario YAML")

    metadata = template.get('metadata', {})
    release_section = template.get('release', {})
    update_section = template.get('update', {})
    options_section = template.get('options', {})
    search_section = template.get('search', {})

    release_ids_raw = release_section.get('ids', [])
    if not release_ids_raw and search_section.get('release_ids'):
        release_ids_raw = search_section.get('release_ids', [])
    if isinstance(release_ids_raw, list):
        release_ids = [str(rid) for rid in release_ids_raw]
    elif isinstance(release_ids_raw, str):
        release_ids = [rid.strip() for rid in release_ids_raw.split(',') if rid.strip()]
    else:
        release_ids = []

    global_var_list = update_section.get('global_vars', [])
    global_vars = []
    global_var_search_values = []
    global_var_extras = []
    for var in global_var_list:
        name = var.get('name', '')
        value = var.get('value')
        if value is None:
            value = ''
        global_vars.append(f"{name}={value}")
        global_var_search_values.append(None)
        global_var_extras.append({'isSecret': var.get('isSecret'),
                                  'action': var.get('action'),
                                  'allowOverride': var.get('allowOverride')})

    env_var_list = update_section.get('env_vars', [])
    env_vars = []
    env_var_search_values = []
    env_var_extras = []
    search_stages = ['*']
    search_stage_patterns = []

    if search_section:
        search_stages = []
        search_stage_patterns = []
        for s in search_section.get('stages', [{'name': '*'}]):
            if s.get('pattern'):
                search_stage_patterns.append(s['pattern'])
            else:
                search_stages.append(s.get('name', '*'))
        search_vars = {}
        search_scopes = {}
        for v in search_section.get('variables', []):
            search_vars[v.get('name', '')] = v.get('value')
            search_scopes[v.get('name', '')] = v.get('scope', 'env')  # default: env
        for var in env_var_list:
            name = var.get('name', '')
            value = var.get('value')
            if value is None:
                value = ''
            sv = search_vars.get(name)
            scope = search_scopes.get(name, 'env')
            extra = {'isSecret': var.get('isSecret'),
                     'action': var.get('action'),
                     'allowOverride': var.get('allowOverride')}
            if scope in ('release', 'global'):  # 'global' kept for backward compat
                # Variable de release (scope Release en Azure DevOps)
                global_vars.append(f"{name}={value}")
                global_var_search_values.append(sv)
                global_var_extras.append(extra)
            elif scope == '*':
                # Buscar y actualizar en ambos: release.variables y environments[].variables
                global_vars.append(f"{name}={value}")
                global_var_search_values.append(sv)
                global_var_extras.append(extra)
                for stage in search_stages:
                    env_vars.append(f"{stage},{name}={value}")
                    env_var_search_values.append(sv)
                    env_var_extras.append(extra)
            else:
                for stage in search_stages:
                    env_vars.append(f"{stage},{name}={value}")
                    env_var_search_values.append(sv)
                    env_var_extras.append(extra)
    else:
        for var in env_var_list:
            stage = var.get('stage', '')
            name = var.get('name', '')
            value = var.get('value')
            if value is None:
                value = ''
            search_value = var.get('search_value', None)
            env_vars.append(f"{stage},{name}={value}")
            env_var_search_values.append(search_value)
            env_var_extras.append({'isSecret': var.get('isSecret'),
                                   'action': var.get('action'),
                                   'allowOverride': var.get('allowOverride')})

    task_updates = update_section.get('tasks', [])
    vg_updates = update_section.get('variable_groups', [])

    abandon = update_section.get('abandon', False)
    description = update_section.get('description', '')
    comment = metadata.get('comment', '').strip() if metadata.get('comment') else ''
    dry_run = options_section.get('dry_run', False)
    backup_path = options_section.get('backup_path', './outcome/backups')

    print(f"{Colors.GREEN}✓ Template cargado: {metadata.get('name', 'Unknown')} v{metadata.get('version', '1.0')}{Colors.ENDC}")
    if metadata.get('description'):
        print(f"{Colors.DIM}  {metadata['description']}{Colors.ENDC}")
    print(f"{Colors.CYAN}  Release IDs: {', '.join(release_ids) if release_ids else '(via CLI)'}{Colors.ENDC}")
    print(f"{Colors.CYAN}  Variables de release: {len(global_vars)}{Colors.ENDC}")
    print(f"{Colors.CYAN}  Variables por env: {len(env_vars)}{Colors.ENDC}")
    print(f"{Colors.CYAN}  Search stages: {', '.join(search_stages)}{Colors.ENDC}")
    print(f"{Colors.CYAN}  Task updates: {len(task_updates)}{Colors.ENDC}")
    print(f"{Colors.CYAN}  Variable groups: {len(vg_updates)}{Colors.ENDC}")
    print(f"{Colors.CYAN}  Abandonar: {abandon}{Colors.ENDC}")
    print(f"{Colors.CYAN}  Dry-run: {dry_run}{Colors.ENDC}")
    if comment:
        print(f"{Colors.CYAN}  Comment: {comment[:80]}{'...' if len(comment) > 80 else ''}{Colors.ENDC}")

    return {
        'release_ids': release_ids,
        'global_vars': global_vars,
        'global_var_search_values': global_var_search_values,
        'env_vars': env_vars,
        'env_var_search_values': env_var_search_values,
        'env_var_extras': env_var_extras,
        'global_var_extras': global_var_extras,
        'task_updates': task_updates,
        'variable_groups': vg_updates,
        'search_stages': search_stages,
        'search_stage_patterns': search_stage_patterns,
        'abandon': abandon,
        'description': description,
        'comment': comment,
        'dry_run': dry_run,
        'backup_path': backup_path,
    }


def prompt_with_default(prompt_text: str, default_value: any, required: bool = False) -> str:
    default_str = str(default_value) if default_value is not None else ""
    if default_str:
        full_prompt = f"{Colors.BOLD}{prompt_text} [{Colors.CYAN}{default_str}{Colors.ENDC}{Colors.BOLD}]: {Colors.ENDC}"
    else:
        full_prompt = f"{Colors.BOLD}{prompt_text}: {Colors.ENDC}"
    value = input(full_prompt).strip()
    if not value:
        if required and not default_str:
            print(f"{Colors.RED}✗ Este campo es requerido{Colors.ENDC}")
            return prompt_with_default(prompt_text, default_value, required)
        return default_str
    return value


def interactive_mode() -> Dict:
    print(f"\n{Colors.BOLD}{'='*70}{Colors.ENDC}")
    print(f"{Colors.BOLD}  Azure DevOps Pipeline Update Release - Modo Interactivo{Colors.ENDC}")
    print(f"{Colors.BOLD}{'='*70}{Colors.ENDC}\n")
    config = load_config()
    if config:
        print(f"{Colors.GREEN}✓ Configuracion cargada desde config.json{Colors.ENDC}")
    else:
        print(f"{Colors.YELLOW}⚠ No se encontro config.json, usando valores por defecto{Colors.ENDC}")
    print(f"{Colors.DIM}Presione Enter para aceptar el valor por defecto{Colors.ENDC}\n")
    params = {}
    params['org'] = prompt_with_default("Organizacion de Azure DevOps", config.get('organization', 'Coppel-Retail'))
    params['project'] = prompt_with_default("Proyecto", config.get('project', 'Cadena_de_Suministros'))
    params['release_id'] = prompt_with_default("ID del Release a actualizar (separados por coma si multiples)", config.get('release_id', ''), required=True)
    print(f"\n{Colors.CYAN}--- Variables Globales ---{Colors.ENDC}")
    print(f"{Colors.DIM}Formato: NOMBRE=VALOR (vacio para terminar){Colors.ENDC}")
    global_vars = []
    while True:
        var_input = input(f"{Colors.BOLD}  Variable (o Enter para saltar): {Colors.ENDC}").strip()
        if not var_input:
            break
        if '=' in var_input:
            global_vars.append(var_input)
        else:
            print(f"{Colors.RED}  ✗ Formato invalido. Use NOMBRE=VALOR{Colors.ENDC}")
    params['set_var'] = global_vars
    print(f"\n{Colors.CYAN}--- Variables por Environment ---{Colors.ENDC}")
    print(f"{Colors.DIM}Formato: STAGE,NOMBRE=VALOR (vacio para terminar){Colors.ENDC}")
    env_vars = []
    while True:
        var_input = input(f"{Colors.BOLD}  Variable (o Enter para saltar): {Colors.ENDC}").strip()
        if not var_input:
            break
        if ',' in var_input and '=' in var_input:
            env_vars.append(var_input)
        else:
            print(f"{Colors.RED}  ✗ Formato invalido. Use STAGE,NOMBRE=VALOR{Colors.ENDC}")
    params['set_env_var'] = env_vars
    abandon_input = input(f"{Colors.BOLD}  Abandonar release? (S/N) [N]: {Colors.ENDC}").strip().lower()
    params['abandon'] = abandon_input in ('s', 'si', 'yes', 'y')
    params['description'] = prompt_with_default("Nueva descripcion (vacio para mantener)", "")
    params['pat'] = prompt_with_default("Personal Access Token (PAT)", config.get('pat', ''), required=True)
    params['backup_path'] = prompt_with_default("Carpeta de backups", config.get('backup_path', './outcome/backups'))
    dry_input = input(f"{Colors.BOLD}  Modo dry-run (solo simular)? (S/N) [N]: {Colors.ENDC}").strip().lower()
    params['dry_run'] = dry_input in ('s', 'si', 'yes', 'y')
    return params


def normalize_org(org: str) -> str:
    if org.startswith("https://"):
        return org.rstrip('/').split('/')[-1]
    return org


def create_auth_header(pat: str) -> str:
    credentials = f":{pat}"
    encoded = base64.b64encode(credentials.encode('ascii')).decode('ascii')
    return f"Basic {encoded}"


def _urlopen_with_retry(req, attempts: int = 4):
    """urlopen con reintentos ante fallos transitorios de red (VPN/WSL:
    Errno 101, DNS intermitente, resets). Backoff 2s, 4s, 6s. Los
    HTTPError se relanzan sin reintentar (son respuesta del servidor)."""
    for attempt in range(attempts):
        try:
            return urllib.request.urlopen(req)
        except urllib.error.HTTPError:
            raise
        except Exception as e:
            if attempt >= attempts - 1:
                raise
            wait = (attempt + 1) * 2
            print(f"{Colors.YELLOW}  Sin conectividad ({type(e).__name__}) — "
                  f"reintentando en {wait}s...{Colors.ENDC}")
            import time as _time
            _time.sleep(wait)


def get_release(org: str, project: str, release_id: int, pat: str) -> Dict:
    url = f"https://vsrm.dev.azure.com/{org}/{project}/_apis/release/releases/{release_id}?api-version={API_VERSION}"
    headers = {'Authorization': create_auth_header(pat), 'Content-Type': 'application/json'}
    print(f"{Colors.CYAN}>>> Obteniendo Release #{release_id}...{Colors.ENDC}")
    try:
        req = urllib.request.Request(url, headers=headers, method='GET')
        with _urlopen_with_retry(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            print(f"{Colors.GREEN}✓ Release obtenido: {data.get('name', 'N/A')} (status: {data.get('status', 'N/A')}){Colors.ENDC}")
            return data
    except urllib.error.HTTPError as e:
        error_body = e.read().decode('utf-8')
        print(f"{Colors.RED}✗ Error HTTP {e.code}: {e.reason}{Colors.ENDC}")
        print(f"{Colors.RED}  {error_body}{Colors.ENDC}")
        sys.exit(1)
    except Exception as e:
        print(f"{Colors.RED}✗ Error: {e}{Colors.ENDC}")
        sys.exit(1)


def update_release(org: str, project: str, release_id: int, payload: Dict, pat: str) -> Dict:
    url = f"https://vsrm.dev.azure.com/{org}/{project}/_apis/release/releases/{release_id}?api-version={API_VERSION}"
    headers = {'Authorization': create_auth_header(pat), 'Content-Type': 'application/json'}
    print(f"{Colors.CYAN}>>> Aplicando PUT al Release #{release_id}...{Colors.ENDC}")
    try:
        body = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(url, data=body, headers=headers, method='PUT')
        with _urlopen_with_retry(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            print(f"{Colors.GREEN}✓ Release actualizado exitosamente{Colors.ENDC}")
            return data
    except urllib.error.HTTPError as e:
        error_body = e.read().decode('utf-8')
        print(f"{Colors.RED}✗ Error HTTP {e.code}: {e.reason}{Colors.ENDC}")
        print(f"{Colors.RED}  {error_body}{Colors.ENDC}")
        sys.exit(1)
    except Exception as e:
        print(f"{Colors.RED}✗ Error: {e}{Colors.ENDC}")
        sys.exit(1)


def create_backup(release: Dict, backup_path: str) -> Tuple[str, str]:
    os.makedirs(backup_path, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    release_id = release.get('id', 'unknown')
    version_label = f"UPD_REL_{release_id}_{timestamp}"
    filename = f"release_backup_{version_label}.json"
    filepath = os.path.join(backup_path, filename)
    backup_data = {
        "metadata": {
            "versionLabel": version_label,
            "sourceReleaseId": release_id,
            "backupDate": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "backedUpBy": "pipeline_cd_update_release.py",
            "tool_version": __version__,
            "backupType": "pre_update"
        },
        "releaseSnapshot": {
            "releaseDefinitionId": release.get('releaseDefinition', {}).get('id'),
            "releaseDefinitionName": release.get('releaseDefinition', {}).get('name'),
            "releaseName": release.get('name'),
            "originalDescription": release.get('description'),
            "originalStatus": release.get('status'),
            "createdOn": release.get('createdOn'),
            "modifiedOn": release.get('modifiedOn'),
            "createdBy": release.get('createdBy', {}).get('displayName'),
            "artifacts": release.get('artifacts', []),
            "variables": copy.deepcopy(release.get('variables', {})),
            "environments": [
                {"id": env.get('id'), "name": env.get('name'), "status": env.get('status'),
                 "variables": copy.deepcopy(env.get('variables', {}))}
                for env in release.get('environments', [])
            ]
        }
    }
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(backup_data, f, indent=2, ensure_ascii=False)
    return filepath, version_label


def parse_var(var_str: str) -> Tuple[str, str]:
    if '=' not in var_str:
        raise ValueError(f"Formato invalido: '{var_str}'. Use NOMBRE=VALOR")
    key, value = var_str.split('=', 1)
    return key.strip(), value.strip()


def parse_env_var(env_var_str: str) -> Tuple[str, str, str]:
    if ',' not in env_var_str or '=' not in env_var_str:
        raise ValueError(f"Formato invalido: '{env_var_str}'. Use STAGE,NOMBRE=VALOR")
    parts = env_var_str.split(',', 1)
    stage = parts[0].strip()
    key, value = parse_var(parts[1])
    return stage, key, value


def build_var_entry(value: str) -> Dict:
    return {"value": value, "allowOverride": True}


def _get_nested_value(obj: Dict, path: str) -> any:
    keys = path.split('.')
    current = obj
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return None
    return current


def _set_nested_value(obj: Dict, path: str, value: any) -> None:
    keys = path.split('.')
    current = obj
    for key in keys[:-1]:
        if key not in current or not isinstance(current[key], dict):
            current[key] = {}
        current = current[key]
    current[keys[-1]] = value


def _clean_value(v: Optional[str]) -> Optional[str]:
    """Remove zero-width chars and strip whitespace for value comparison."""
    if v is None:
        return None
    return re.sub(r'[\u200b\u200c\u200d\ufeff\u00a0]', '', v).strip()


def build_patch_payload(
    release: Dict, global_vars: List[str], env_vars: List[str],
    abandon: bool, description: str,
    env_var_search_values: Optional[List[Optional[str]]] = None,
    task_updates: Optional[List[Dict]] = None,
    search_stages: Optional[List[str]] = None,
    search_stage_patterns: Optional[List[str]] = None,
    global_var_search_values: Optional[List[Optional[str]]] = None,
    comment: str = '',
    env_var_extras: Optional[List[Dict]] = None,
    global_var_extras: Optional[List[Dict]] = None,
    vg_updates: Optional[List[Dict]] = None,
) -> Tuple[Dict, List[Dict]]:
    payload: Dict = {}
    changes: List[Dict] = []
    if global_vars:
        current_vars = release.get('variables', {})
        new_vars = copy.deepcopy(current_vars)
        global_changed = False
        for idx, var_str in enumerate(global_vars):
            key, value = parse_var(var_str)
            ex = global_var_extras[idx] if global_var_extras and idx < len(global_var_extras) else {}
            old_value = current_vars.get(key, {}).get('value')
            if ex.get('action') == 'remove':
                if key in current_vars:
                    del new_vars[key]
                    global_changed = True
                    changes.append({"type": "global_var", "key": key,
                                    "old": old_value, "new": "(eliminada)"})
                else:
                    changes.append({"type": "global_var", "key": key,
                                    "old": old_value,
                                    "new": "ya ausente — sin cambio"})
                continue
            search_value = global_var_search_values[idx] if global_var_search_values and idx < len(global_var_search_values) else None
            if search_value is not None:
                if _clean_value(old_value) != _clean_value(search_value):
                    changes.append({"type": "global_var", "key": key, "old": old_value, "new": value,
                                    "error": f"Variable de release '{key}' no tiene valor '{search_value}' (actual: '{old_value}')"})
                    continue
            cur_entry = current_vars.get(key, {})
            entry = build_var_entry(value)
            if ex.get('isSecret') is not None:
                entry['isSecret'] = bool(ex['isSecret'])
            elif cur_entry.get('isSecret'):
                entry['isSecret'] = True  # preservar flag secreto existente
            if ex.get('allowOverride') is not None:
                entry['allowOverride'] = bool(ex['allowOverride'])
            elif cur_entry.get('allowOverride') is False:
                entry['allowOverride'] = False  # preservar flag existente
            changes.append({"type": "global_var", "key": key, "old": old_value, "new": value})
            new_vars[key] = entry
            global_changed = True
        if global_changed:
            payload['variables'] = new_vars
    if env_vars:
        environments = copy.deepcopy(release.get('environments', []))
        for idx, env_var_str in enumerate(env_vars):
            stage_name, key, value = parse_env_var(env_var_str)
            search_value = env_var_search_values[idx] if env_var_search_values and idx < len(env_var_search_values) else None
            extras = env_var_extras[idx] if env_var_extras and idx < len(env_var_extras) else {}
            matched_stages = []
            stage_found = False
            for env in environments:
                env_name = env.get('name', '')
                if stage_name == '*' or env_name.lower() == stage_name.lower():
                    stage_found = True
                    env_vars_dict = env.get('variables', {})
                    old_value = env_vars_dict.get(key, {}).get('value')
                    if extras.get('action') == 'remove':
                        matched_stages.append(env_name)
                        if key in env_vars_dict:
                            del env_vars_dict[key]
                            changes.append({"type": "env_var", "key": key,
                                            "old": old_value,
                                            "new": "(eliminada)",
                                            "stage": env_name})
                        else:
                            changes.append({"type": "env_var", "key": key,
                                            "old": old_value,
                                            "new": "ya ausente — sin cambio",
                                            "stage": env_name})
                        env['variables'] = env_vars_dict
                        if stage_name != '*':
                            break
                        continue
                    if search_value is not None:
                        if _clean_value(old_value) != _clean_value(search_value):
                            continue
                    cur_entry = env_vars_dict.get(key, {})
                    entry = build_var_entry(value)
                    if extras.get('isSecret') is not None:
                        entry['isSecret'] = bool(extras['isSecret'])
                    elif cur_entry.get('isSecret'):
                        entry['isSecret'] = True  # preservar flag secreto
                    if extras.get('allowOverride') is not None:
                        entry['allowOverride'] = bool(extras['allowOverride'])
                    elif cur_entry.get('allowOverride') is False:
                        entry['allowOverride'] = False  # preservar flag
                    matched_stages.append(env_name)
                    changes.append({"type": "env_var", "key": key, "old": old_value, "new": value, "stage": env_name})
                    env_vars_dict[key] = entry
                    env['variables'] = env_vars_dict
                    if stage_name != '*':
                        break
            if not matched_stages:
                if stage_name == '*':
                    var_in_any_env = any(
                        key in env.get('variables', {}) for env in environments
                    )
                    if var_in_any_env:
                        changes.append({"type": "env_var", "key": key, "old": None, "new": value, "stage": "*",
                                        "error": f"Variable '{key}' no encontrada en ningun stage"
                                                 + (f" con valor '{search_value}'" if search_value else "")})
                elif stage_found and search_value is not None:
                    changes.append({"type": "env_var", "key": key, "old": None, "new": value, "stage": stage_name,
                                    "error": f"Variable '{key}' en stage '{stage_name}' no tiene valor '{search_value}'"})
                else:
                    changes.append({"type": "env_var", "key": key, "old": None, "new": value, "stage": stage_name,
                                    "error": f"Stage '{stage_name}' no encontrado en el release"})
        payload['environments'] = environments
    if task_updates:
        # Reusar el environments ya modificado por env_vars si existe en el
        # payload (antes se re-descargaba del release y se perdian env_vars).
        environments = copy.deepcopy(
            payload.get('environments') or release.get('environments', []))
        stage_filter = search_stages if search_stages else ['*']
        is_wildcard = '*' in stage_filter
        stage_patterns = search_stage_patterns or []
        for task_spec in task_updates:
            task_name = task_spec.get('name', '')
            fields = task_spec.get('fields', [])
            task_found = False
            for env in environments:
                env_name = env.get('name', '')
                if not is_wildcard:
                    matches_stage = env_name.lower() in [s.lower() for s in stage_filter]
                    matches_pattern = any(re.match(p, env_name) for p in stage_patterns)
                    if not matches_stage and not matches_pattern:
                        continue
                # Release instances have workflowTasks directly on env or in deployPhasesSnapshot;
                # release definitions have them inside deployPhases[].workflowTasks
                all_tasks = []
                env_phases = env.get('deployPhases', [])
                if env_phases:
                    for phase in env_phases:
                        all_tasks.extend(phase.get('workflowTasks', []))
                if not all_tasks:
                    all_tasks = env.get('workflowTasks', [])
                if not all_tasks:
                    snapshot = env.get('deployPhasesSnapshot', [])
                    for phase in snapshot:
                        all_tasks.extend(phase.get('workflowTasks', []))
                if not all_tasks:
                    print(f"{Colors.YELLOW}  ⚠ Environment '{env_name}' sin workflowTasks (keys: {list(env.keys())}){Colors.ENDC}")
                for task in all_tasks:
                    task_display = task.get('displayName', '') or task.get('name', '')
                    if task_display.lower() == task_name.lower():
                        task_found = True
                        for field in fields:
                            field_path = field.get('path', '')
                            old_val = field.get('old_value', None)
                            new_val = field.get('new_value', '')
                            current_val = _get_nested_value(task, field_path)
                            if current_val is None:
                                changes.append({
                                    "type": "task_field", "task": task_name,
                                    "path": field_path, "old": None, "new": new_val, "stage": env_name,
                                    "error": f"Task '{task_name}' campo '{field_path}' no existe en stage '{env_name}'",
                                })
                            elif old_val in ('*', None, ''):
                                _set_nested_value(task, field_path, new_val)
                                changes.append({
                                    "type": "task_field", "task": task_name,
                                    "path": field_path, "old": current_val,
                                    "new": new_val, "stage": env_name,
                                })
                            elif old_val not in str(current_val):
                                changes.append({
                                    "type": "task_field", "task": task_name,
                                    "path": field_path, "old": current_val, "new": new_val, "stage": env_name,
                                    "error": f"Task '{task_name}' campo '{field_path}' no contiene '{old_val}' (actual: '{current_val}')",
                                })
                            else:
                                new_field_val = str(current_val).replace(old_val, new_val)
                                _set_nested_value(task, field_path, new_field_val)
                                changes.append({
                                    "type": "task_field", "task": task_name,
                                    "path": field_path, "old": current_val,
                                    "new": new_field_val, "stage": env_name,
                                })
            if not task_found:
                changes.append({
                    "type": "task_field", "task": task_name,
                    "path": fields[0].get('path', '') if fields else '', "old": None, "new": None, "stage": "-",
                    "error": f"Task '{task_name}' no encontrada en ningun environment",
                })
        payload['environments'] = environments
    if vg_updates:
        # Los variable groups NO son modificables sobre un release ya
        # creado: la API los snapshottea al crear la instancia y rechaza
        # cualquier alta/baja (VS403015/VS403016 release scope,
        # VS403023 environment scope); con ids enteros a nivel env devuelve
        # 200 pero ignora el cambio. Se reportan como error para que el
        # usuario lo vea y se aplica el resto del PUT (las reglas VG no
        # entran al payload, así no tiran los demás cambios).
        for vg in vg_updates:
            scope = vg.get('scope', 'release')
            changes.append({
                "type": "variable_group",
                "key": str(vg.get('id')), "old": None, "new": None,
                "stage": vg.get('stage') or scope,
                "error": "variable groups no modificables en un release "
                         "existente — aplicar en la definición y crear un "
                         "release nuevo"})
    if abandon:
        changes.append({"type": "status", "key": "status", "old": release.get('status'), "new": "abandoned"})
        payload['status'] = 'abandoned'
    if description:
        changes.append({"type": "description", "key": "description", "old": release.get('description'), "new": description})
        payload['description'] = description
    if comment:
        changes.append({"type": "comment", "key": "comment", "old": release.get('comment'), "new": comment})
        payload['comment'] = comment
    return payload, changes


def show_release_info(release: Dict) -> None:
    table = Table(title=f"Release #{release.get('id')} - {release.get('name', 'N/A')}", show_header=False)
    table.add_column("Campo", style="cyan", no_wrap=True)
    table.add_column("Valor", style="white")
    table.add_row("ID", str(release.get('id', 'N/A')))
    table.add_row("Name", str(release.get('name', 'N/A')))
    table.add_row("Status", str(release.get('status', 'N/A')))
    table.add_row("Definition", str(release.get('releaseDefinition', {}).get('name', 'N/A')))
    table.add_row("Created On", str(release.get('createdOn', 'N/A')))
    table.add_row("Created By", str(release.get('createdBy', {}).get('displayName', 'N/A')))
    table.add_row("Description", str(release.get('description', 'N/A') or '(none)'))
    envs = release.get('environments', [])
    env_summary = ", ".join([f"{e.get('name', '?')}:{e.get('status', '?')}" for e in envs])
    table.add_row("Environments", env_summary)
    vars_count = len(release.get('variables', {}))
    table.add_row("Global Variables", f"{vars_count} variables")
    console.print(table)


def show_changes(changes: List[Dict]) -> None:
    if not changes:
        console.print("[yellow]No hay cambios para aplicar.[/]")
        return
    table = Table(title="Cambios a Aplicar", show_lines=True)
    table.add_column("#", style="dim", width=3)
    table.add_column("Tipo", style="cyan", width=12)
    table.add_column("Stage", style="magenta", width=12)
    table.add_column("Variable", style="yellow", width=20)
    table.add_column("Valor Anterior", style="cyan", no_wrap=False)
    table.add_column("Valor Nuevo", style="green", width=20)
    for i, change in enumerate(changes, 1):
        stage = change.get('stage', '-')
        if change['type'] == 'task_field':
            key = f"{change.get('task', '-')} [{change.get('path', '-')}]"
        else:
            key = change.get('key', '-')
        old_val = change.get('old')
        new_val = change.get('new')
        old_display = "[dim](nueva)[/]" if old_val is None else str(old_val)
        if change.get('error'):
            new_display = f"[red]ERROR: {change['error']}[/]"
        else:
            new_display = str(new_val)[:40]
        table.add_row(str(i), change['type'], stage, key, old_display, new_display)
    console.print(table)


def export_report(stats: Dict, args, backup_file: str, updated_release: Optional[Dict],
                  changes: List[Dict], output_dir: str = None) -> str:
    if output_dir is None:
        output_dir = _OUTPUT_DIR
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"update_release_report_{timestamp}.json"
    filepath = os.path.join(output_dir, filename)
    report = {
        "metadata": {"tool": "Pipeline Update Release", "version": __version__,
                      "execution_timestamp": datetime.now().isoformat()},
        "configuration": {"organization": args.org, "project": args.project,
                          "release_id": args.release_id, "dry_run": getattr(args, 'dry_run', False)},
        "execution": {
            "source_release": {"id": stats.get('source_release_id'), "name": stats.get('source_release_name'),
                               "status": stats.get('source_release_status')},
            "backup": {"file": backup_file, "version_label": stats.get('version_label')},
            "changes": changes, "changes_count": len(changes),
            "updated_release": {"id": updated_release.get('id'), "name": updated_release.get('name'),
                                "status": updated_release.get('status')} if updated_release else None,
            "comment": getattr(args, 'description', None),
        }
    }
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    return filepath


def export_results(data, output_format: str = "json", output_dir: str = None):
    if output_dir is None:
        output_dir = _OUTPUT_DIR
    from pathlib import Path as P
    import csv
    output_path = P(output_dir)
    output_path.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    if not EXPORT_MANAGER_AVAILABLE:
        if output_format == "json":
            filepath = output_path / f"pipeline_cd_update_release_{ts}.json"
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump({"generated_at": datetime.now().isoformat(), "data": data}, f, indent=2, default=str)
        elif output_format == "csv":
            filepath = output_path / f"pipeline_cd_update_release_{ts}.csv"
            if isinstance(data, list) and data and isinstance(data[0], dict):
                with open(filepath, "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=data[0].keys())
                    writer.writeheader()
                    writer.writerows(data)
        else:
            return None
        print(f"✅ Resultados exportados a: {filepath}")
        return str(filepath)
    manager = ExportManager("pipeline_cd_update_release", "1.0.0")
    summary = {"total_items": len(data) if isinstance(data, list) else 1}
    if output_format == "json":
        return manager.export_json(data if isinstance(data, list) else [data], summary=summary)
    elif output_format == "csv":
        return manager.export_csv(data if isinstance(data, list) else [data])
    elif output_format == "excel":
        return manager.export_excel(data if isinstance(data, list) else [data], sheet_name="Results", summary=summary)
    return None


def get_args():
    parser = argparse.ArgumentParser(
        description='Actualiza un Release existente por releaseId via PATCH API',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  python pipeline_cd_update_release.py --interactive
  python pipeline_cd_update_release.py --release-id 987 --pat TOKEN --set-var FOO=bar
  python pipeline_cd_update_release.py --release-id 987 --pat TOKEN --set-env-var QA,NODE_VERSION=18
  python pipeline_cd_update_release.py --release-id 987 --pat TOKEN --abandon
  python pipeline_cd_update_release.py --release-id 987,988 --pat TOKEN --set-var FOO=bar --dry-run
        """)
    parser.add_argument('--org', '--organization', default='Coppel-Retail', help='Organizacion (default: Coppel-Retail)')
    parser.add_argument('--project', default='Cadena_de_Suministros', help='Proyecto (default: Cadena_de_Suministros)')
    parser.add_argument('--release-id', type=str, required=False, help='ID(s) del Release (separados por coma)')
    parser.add_argument('--set-var', action='append', default=[], help='Variable global: NOMBRE=VALOR')
    parser.add_argument('--set-env-var', action='append', default=[], help='Variable por environment: STAGE,NOMBRE=VALOR')
    parser.add_argument('--abandon', action='store_true', help='Abandonar el release (status=abandoned)')
    parser.add_argument('--description', default='', help='Nueva descripcion del release')
    parser.add_argument('--pat', required=False, help='Personal Access Token')
    parser.add_argument('--backup-path', default=None, help='Carpeta de backups (default: <output_dir>/backups)')
    parser.add_argument('--dry-run', action='store_true', help='Modo simulacion (sin cambios)')
    parser.add_argument('--interactive', '-i', action='store_true', help='Modo interactivo')
    parser.add_argument('--template', type=str, default=None,
                        help='Ruta a template YAML con configuracion de actualizacion')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    return parser.parse_args()


def main():
    args = get_args()
    args.org = normalize_org(args.org)

    if args.template:
        tpl = load_template(args.template)
        if not args.release_id and tpl['release_ids']:
            args.release_id = ','.join(tpl['release_ids'])
        if not args.set_var and tpl['global_vars']:
            args.set_var = tpl['global_vars']
        if not args.set_env_var and tpl['env_vars']:
            args.set_env_var = tpl['env_vars']
        args.env_var_search_values = tpl.get('env_var_search_values', [])
        args.env_var_extras = tpl.get('env_var_extras', [])
        args.global_var_search_values = tpl.get('global_var_search_values', [])
        args.global_var_extras = tpl.get('global_var_extras', [])
        args.task_updates = tpl.get('task_updates', [])
        args.vg_updates = tpl.get('variable_groups', [])
        args.search_stages = tpl.get('search_stages', ['*'])
        args.search_stage_patterns = tpl.get('search_stage_patterns', [])
        if not args.abandon and tpl['abandon']:
            args.abandon = tpl['abandon']
        if not args.description and tpl['description']:
            args.description = tpl['description']
        args.comment = tpl.get('comment', '')
        args.tpl_dry_run = tpl.get('dry_run', False)
        config = load_config()
        if not args.pat:
            args.pat = config.get('pat', '')
        if args.backup_path is None:
            tpl_backup = tpl.get('backup_path', '')
            if tpl_backup:
                args.backup_path = tpl_backup
            else:
                args.backup_path = str(Path(_OUTPUT_DIR) / 'backups')
        if not args.release_id:
            print(f"{Colors.RED}✗ Error: --release-id es requerido (no encontrado en template ni CLI){Colors.ENDC}")
            sys.exit(1)
        if not args.pat:
            print(f"{Colors.RED}✗ Error: --pat es requerido (no encontrado en config.json ni CLI){Colors.ENDC}")
            sys.exit(1)
    elif args.interactive:
        params = interactive_mode()
        args.org = params['org']
        args.project = params['project']
        args.release_id = params['release_id']
        args.set_var = params['set_var']
        args.set_env_var = params['set_env_var']
        args.abandon = params['abandon']
        args.description = params['description']
        args.pat = params['pat']
        args.backup_path = params['backup_path'] or str(Path(_OUTPUT_DIR) / 'backups')
        args.dry_run = params['dry_run']
        args.env_var_search_values = []
        args.global_var_search_values = []
        args.task_updates = []
        args.vg_updates = []
        args.search_stages = ['*']
        args.search_stage_patterns = []
        args.comment = ''
    else:
        if not args.release_id or not args.pat:
            config = load_config()
            if not args.pat:
                args.pat = config.get('pat', '')
            if not args.release_id:
                print(f"{Colors.RED}✗ Error: --release-id es requerido{Colors.ENDC}")
                sys.exit(1)
            if not args.pat:
                print(f"{Colors.RED}✗ Error: --pat es requerido (no encontrado en config.json ni CLI){Colors.ENDC}")
                sys.exit(1)
        if args.backup_path is None:
            args.backup_path = str(Path(_OUTPUT_DIR) / 'backups')
        args.env_var_search_values = []
        args.global_var_search_values = []
        args.task_updates = []
        args.vg_updates = []
        args.search_stages = ['*']
        args.search_stage_patterns = []
        args.comment = ''

    release_ids = [rid.strip() for rid in str(args.release_id).split(',')]

    print(f"\n{Colors.BOLD}{'='*70}{Colors.ENDC}")
    print(f"{Colors.BOLD}  Azure DevOps Pipeline Update Release v{__version__}{Colors.ENDC}")
    print(f"{Colors.BOLD}{'='*70}{Colors.ENDC}\n")
    print(f"{Colors.CYAN}Configuracion:{Colors.ENDC}")
    print(f"  Organizacion: {args.org}")
    print(f"  Proyecto: {args.project}")
    print(f"  Release(s): {', '.join([f'#{rid}' for rid in release_ids])}")
    print(f"  Variables de release: {len(args.set_var)}")
    print(f"  Variables por env: {len(args.set_env_var)}")
    print(f"  Abandonar: {'Si' if args.abandon else 'No'}")
    dry_run_active = getattr(args, 'dry_run', False) or getattr(args, 'tpl_dry_run', False)
    print(f"  Dry-run: {'Si' if dry_run_active else 'No'}")
    print(f"  Carpeta backups: {args.backup_path}\n")

    results = []
    total = len(release_ids)

    for idx, release_id in enumerate(release_ids, 1):
        print(f"\n{Colors.BOLD}{'='*70}{Colors.ENDC}")
        print(f"{Colors.CYAN}Procesando Release {idx}/{total}: #{release_id}{Colors.ENDC}")
        print(f"{Colors.BOLD}{'='*70}{Colors.ENDC}\n")

        try:
            # FASE 1: Obtener Release
            print(f"{Colors.BOLD}{'─'*70}{Colors.ENDC}")
            print(f"{Colors.BOLD}FASE 1: Obtener Release{Colors.ENDC}")
            print(f"{Colors.BOLD}{'─'*70}{Colors.ENDC}")
            release = get_release(args.org, args.project, int(release_id), args.pat)
            show_release_info(release)

            # FASE 2: Construir payload de cambios
            print(f"\n{Colors.BOLD}{'─'*70}{Colors.ENDC}")
            print(f"{Colors.BOLD}FASE 2: Analizar Cambios{Colors.ENDC}")
            print(f"{Colors.BOLD}{'─'*70}{Colors.ENDC}")
            payload, changes = build_patch_payload(
                release, args.set_var, args.set_env_var, args.abandon, args.description,
                getattr(args, 'env_var_search_values', []),
                getattr(args, 'task_updates', []),
                getattr(args, 'search_stages', ['*']),
                getattr(args, 'search_stage_patterns', []),
                getattr(args, 'global_var_search_values', []),
                getattr(args, 'comment', ''),
                getattr(args, 'env_var_extras', []),
                getattr(args, 'global_var_extras', []),
                getattr(args, 'vg_updates', []),
            )
            show_changes(changes)

            if not changes:
                print(f"{Colors.YELLOW}No hay cambios para aplicar. Saltando...{Colors.ENDC}")
                results.append({'status': 'skipped', 'release_id': release_id, 'changes': 0})
                continue

            error_changes = [c for c in changes if 'error' in c]
            valid_changes = [c for c in changes if 'error' not in c]
            if error_changes:
                print(f"{Colors.YELLOW}  ⚠ {len(error_changes)} cambio(s) con error (ver tabla arriba){Colors.ENDC}")
            if not valid_changes:
                print(f"{Colors.RED}✗ Todos los cambios tienen errores. No se aplica PUT.{Colors.ENDC}")
                results.append({'status': 'error', 'release_id': release_id, 'changes': 0, 'errors': len(error_changes)})
                continue

            dry_run_active = getattr(args, 'dry_run', False) or getattr(args, 'tpl_dry_run', False)
            if dry_run_active:
                print(f"\n{Colors.YELLOW}🔍 DRY-RUN: No se aplicaron cambios.{Colors.ENDC}")
                results.append({'status': 'dry_run', 'release_id': release_id, 'changes': len(changes)})
                continue

            # FASE 3: Backup
            print(f"\n{Colors.BOLD}{'─'*70}{Colors.ENDC}")
            print(f"{Colors.BOLD}FASE 3: Crear Backup{Colors.ENDC}")
            print(f"{Colors.BOLD}{'─'*70}{Colors.ENDC}")
            backup_file, version_label = create_backup(release, args.backup_path)
            print(f"{Colors.GREEN}✓ Backup guardado: {backup_file}{Colors.ENDC}")
            print(f"{Colors.YELLOW}  Version: {version_label}{Colors.ENDC}")

            # FASE 4: Aplicar PUT
            print(f"\n{Colors.BOLD}{'─'*70}{Colors.ENDC}")
            print(f"{Colors.BOLD}FASE 4: Aplicar PUT{Colors.ENDC}")
            print(f"{Colors.BOLD}{'─'*70}{Colors.ENDC}")
            # Fusionar payload con el release completo para PUT
            full_payload = copy.deepcopy(release)
            full_payload.update(payload)
            updated = update_release(args.org, args.project, int(release_id), full_payload, args.pat)

            # Resumen
            print(f"\n{Colors.BOLD}{'='*70}{Colors.ENDC}")
            print(f"{Colors.GREEN}✅ UPDATE EXITOSO (Release {idx}/{total}){Colors.ENDC}")
            print(f"{Colors.BOLD}{'='*70}{Colors.ENDC}")
            print(f"{Colors.GREEN}Release ID:     #{updated.get('id')}{Colors.ENDC}")
            print(f"{Colors.GREEN}Nombre:         {updated.get('name')}{Colors.ENDC}")
            print(f"{Colors.GREEN}Status:         {updated.get('status')}{Colors.ENDC}")
            print(f"{Colors.YELLOW}Backup:         {version_label}{Colors.ENDC}")
            print(f"{Colors.CYAN}Cambios:        {len(changes)}{Colors.ENDC}")
            print(f"{Colors.BOLD}{'='*70}{Colors.ENDC}\n")

            stats = {
                'source_release_id': release.get('id'),
                'source_release_name': release.get('name'),
                'source_release_status': release.get('status'),
                'version_label': version_label,
            }
            report_path = export_report(stats, args, backup_file, updated, changes)
            print(f"{Colors.CYAN}📄 Reporte exportado: {report_path}{Colors.ENDC}\n")

            results.append({
                'status': 'success', 'release_id': release_id,
                'updated_id': updated.get('id'), 'changes': len(changes),
                'backup': version_label
            })

        except KeyboardInterrupt:
            print(f"\n{Colors.YELLOW}>>> Proceso interrumpido (Release {idx}/{total}){Colors.ENDC}")
            results.append({'status': 'cancelled', 'release_id': release_id, 'error': 'Interrumpido'})
        except Exception as e:
            print(f"\n{Colors.RED}>>> ERROR en Release #{release_id}: {e}{Colors.ENDC}")
            import traceback
            traceback.print_exc()
            results.append({'status': 'error', 'release_id': release_id, 'error': str(e)})

    # Resumen final
    print(f"\n{Colors.BOLD}{'='*70}{Colors.ENDC}")
    print(f"{Colors.BOLD}  RESUMEN FINAL{Colors.ENDC}")
    print(f"{Colors.BOLD}{'='*70}{Colors.ENDC}\n")

    successful = [r for r in results if r['status'] == 'success']
    failed = [r for r in results if r['status'] == 'error']
    cancelled = [r for r in results if r['status'] == 'cancelled']
    dry_run_list = [r for r in results if r['status'] == 'dry_run']
    skipped = [r for r in results if r['status'] == 'skipped']

    # Tabla de resultados detallada
    summary_table = Table(title="Resultados por Release", show_lines=True)
    summary_table.add_column("#", style="dim", width=4)
    summary_table.add_column("Release ID", style="cyan", width=12)
    summary_table.add_column("Status", width=12)
    summary_table.add_column("Cambios", justify="right", width=8)
    summary_table.add_column("Detalle", no_wrap=False)

    status_styles = {
        'success': '[green]✅ Success[/green]',
        'error': '[red]❌ Error[/red]',
        'dry_run': '[cyan]🔍 Dry-run[/cyan]',
        'skipped': '[yellow]⏭ Skipped[/yellow]',
        'cancelled': '[yellow]⏸ Cancelled[/yellow]',
    }

    for i, r in enumerate(results, 1):
        status_str = status_styles.get(r['status'], r['status'])
        changes = str(r.get('changes', '-'))
        if r['status'] == 'success':
            detail = f"Backup: {r.get('backup', '-')}"
        elif r['status'] == 'error':
            detail = f"Error: {r.get('error', 'N/A')}"
        elif r['status'] == 'dry_run':
            detail = f"{r.get('changes', 0)} cambios simulados"
        elif r['status'] == 'skipped':
            detail = "Sin cambios"
        elif r['status'] == 'cancelled':
            detail = r.get('error', 'Interrumpido')
        else:
            detail = "-"
        summary_table.add_row(str(i), f"#{r['release_id']}", status_str, changes, detail)

    console.print(summary_table)

    # Estadisticas
    print()
    print(f"{Colors.GREEN}✅ Exitosos: {len(successful)}/{total}{Colors.ENDC}")
    if dry_run_list:
        print(f"{Colors.CYAN}🔍 Dry-run:  {len(dry_run_list)}/{total}{Colors.ENDC}")
    if skipped:
        print(f"{Colors.YELLOW}⏭  Saltados:  {len(skipped)}/{total}{Colors.ENDC}")
    if failed:
        print(f"{Colors.RED}❌ Errores:   {len(failed)}/{total}{Colors.ENDC}")
    if cancelled:
        print(f"{Colors.YELLOW}⏸  Cancelados: {len(cancelled)}/{total}{Colors.ENDC}")

    # Listado agrupado de releases fallidos
    if failed or cancelled:
        print(f"\n{Colors.BOLD}{'─'*70}{Colors.ENDC}")
        print(f"{Colors.RED}  RELEASES NO ACTUALIZADOS{Colors.ENDC}")
        print(f"{Colors.BOLD}{'─'*70}{Colors.ENDC}\n")

        # Agrupar por motivo de error
        error_groups = {}
        for r in failed + cancelled:
            err_msg = r.get('error', 'Unknown')
            # Normalizar error HTTP para agrupar
            if 'HTTP' in err_msg and '403' in err_msg:
                group_key = 'HTTP 403 - Forbidden (permisos)'
            elif 'HTTP' in err_msg and '404' in err_msg:
                group_key = 'HTTP 404 - Not Found (release no existe)'
            elif 'HTTP' in err_msg and '409' in err_msg:
                group_key = 'HTTP 409 - Conflict'
            elif 'HTTP' in err_msg:
                group_key = err_msg.split(':')[0] if ':' in err_msg else err_msg
            elif 'Interrumpido' in err_msg:
                group_key = 'Cancelado por usuario'
            else:
                group_key = err_msg[:80]
            error_groups.setdefault(group_key, []).append(r['release_id'])

        for group_key, rids in error_groups.items():
            print(f"  {Colors.RED}• {group_key}{Colors.ENDC}")
            print(f"    {Colors.DIM}Releases: {', '.join([f'#{rid}' for rid in rids])}{Colors.ENDC}\n")

    print(f"{Colors.BOLD}{'='*70}{Colors.ENDC}\n")

    # ── Salida por defecto: JSON + HTML en outcome/ ──
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from azdo_default_export import write_default_reports
        write_default_reports(
            "release_updater", globals().get("__version__", "1.0.0"), results,
            summary={"exitosos": len(successful),
                     "dry_run": len(dry_run_list),
                     "saltados": len(skipped),
                     "errores": len(failed),
                     "cancelados": len(cancelled)},
            organization=getattr(args, "org", ""),
            project=getattr(args, "project", ""),
            title="Release Updater Template")
    except Exception:
        pass

    return 0 if not failed and not cancelled else 1


if __name__ == "__main__":
    sys.exit(main())
