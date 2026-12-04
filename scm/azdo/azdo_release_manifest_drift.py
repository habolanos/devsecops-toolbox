#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azdo_release_manifest_drift.py

Auditoría de consistencia de un stage CD (default: Production):

  1. Recorre todas las release definitions, una específica o un grupo
     separado por comas (IDs o substrings de nombre).
  2. Por cada una, localiza el ÚLTIMO release con deploy EFECTIVO en el
     stage (Deployments API: deploymentStatus != notDeployed) y descarga
     su snapshot.
  3. Descarga los logs de las tasks de manifiesto/apply del último
     attempt efectivo del stage.
  4. Compara definición actual vs snapshot del release (stages, variables,
     approvals, tasks + inputs de tasks).
  5. Analiza los logs de "get file k8-manifest", "show manifest" y
     "kubectl apply" para detectar DELTA entre el manifiesto aplicado y
     el estado del cluster — evidencia de manipulación directa fuera del
     pipeline:

       HIGH    objeto sin anotación last-applied-configuration
               (creado por fuera de kubectl apply)
       HIGH    objeto 'configured' con manifiesto IDÉNTICO al del release
               efectivo anterior (--prev-release): alguien lo editó a mano
       MEDIUM  objeto del manifiesto sin verdict en el apply
       LOW     objeto en el apply ausente del 'show manifest'
       INFO    'created' en objeto nuevo / 'configured' explicado por
               cambio de manifiesto

  6. Con --live-diff: compara el manifiesto contra el estado VIVO del
     cluster GKE (kubectl get -o yaml por objeto) — detecta drift
     post-deploy que el apply histórico no puede ver:

       HIGH    objeto del manifiesto ausente en el cluster (LIVE_MISSING)
       HIGH    objeto vivo sin last-applied-configuration (LIVE_NOT_MANAGED)
       MEDIUM  campos del manifiesto difieren del estado vivo
               (LIVE_SPEC_DIFFERS — edición manual, escalado HPA…)
       LOW     objeto no verificable (LIVE_CHECK_ERROR)

     El cluster se resuelve por: --live-cluster/--live-location/
     --live-project > pistas en los logs del release (get-credentials,
     contexto gke_*) > gcp.kubernetes/gcp.project_id de config.json >
     auto-descubrimiento con gcloud si el proyecto tiene un solo cluster.

Uso:
    python azdo_release_manifest_drift.py
    python azdo_release_manifest_drift.py --definition-ids 3670
    python azdo_release_manifest_drift.py --definition-ids 3670,3701 --prev-release
    python azdo_release_manifest_drift.py --definition-ids "wms" \
        --task-patterns "k8.?manifest|kubectl.*apply" --output json

Autor: Harold Adrian
"""

import argparse
import difflib
import html as _html
import json
import os
import shutil
import subprocess
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

BASE_DIR = Path(__file__).resolve().parent          # scm/azdo
SCM_ROOT = BASE_DIR.parent                          # scm/

__version__ = "1.0.10"

# Reuso del cliente/config del remediator (mismo directorio)
try:
    from scm.azdo.scm_inspection_remediator import (
        AzdoClient, get_azdo_params, load_config, resolve_outcome_dir,
        _env_token, _LOG_TS,
    )
except ImportError:
    sys.path.insert(0, str(BASE_DIR))
    from scm_inspection_remediator import (
        AzdoClient, get_azdo_params, load_config, resolve_outcome_dir,
        _env_token, _LOG_TS,
    )

try:
    from scm.utils import (gke_context_name, gke_kube_env, gke_location_flag,
                           ensure_gke_cluster_credentials)
except ImportError:
    sys.path.insert(0, str(SCM_ROOT))
    try:
        from utils import (gke_context_name, gke_kube_env, gke_location_flag,
                           ensure_gke_cluster_credentials)
    except ImportError:
        gke_context_name = gke_kube_env = gke_location_flag = \
            ensure_gke_cluster_credentials = None

try:
    from rich import box
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    RICH = True
except ImportError:
    RICH = False

console = Console() if RICH else None

SEV_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4,
             "NONE": 5}
SEV_STYLE = {"CRITICAL": "bold white on red", "HIGH": "bold red",
             "MEDIUM": "yellow", "LOW": "cyan", "INFO": "dim", "NONE": "green"}

DEFAULT_STAGE = "production"
DEFAULT_TASK_PATTERNS = (
    r"get.?file.?k8.?manifest|show.?manifest|kubectl.*apply"
)
_APPLY_VERDICTS = ("created", "configured", "unchanged", "deleted", "pruned",
                   "replaced")


# ═══════════════════════════════════════════════════════════════════════════════
# ARGUMENTOS
# ═══════════════════════════════════════════════════════════════════════════════

def get_args() -> argparse.Namespace:
    cfg_defaults = {}
    p = argparse.ArgumentParser(
        description="Auditoría de drift de manifiestos K8s aplicados por CD "
                    "(definición vs release vs logs de kubectl apply).")
    p.add_argument("--pat", default="", help="Azure DevOps PAT (o azdo.pat en config.json)")
    p.add_argument("--org", default="", help="Organización AzDO")
    p.add_argument("--project", default="", help="Proyecto AzDO")
    p.add_argument(
        "--definition-ids", default="all",
        help="'all' | un ID | lista 'id1,id2' | substring de nombre "
             "(coma-separados, mezclables)")
    p.add_argument("--stage-name", default=DEFAULT_STAGE,
                   help=f"Stage a auditar (default: {DEFAULT_STAGE})")
    p.add_argument("--task-patterns", default=DEFAULT_TASK_PATTERNS,
                   help="Regex (|) para matchear tasks cuyos logs se analizan. "
                        f"Default: {DEFAULT_TASK_PATTERNS}")
    p.add_argument("--prev-release", action="store_true",
                   help="Comparar manifiesto del último release efectivo vs el "
                        "anterior: 'configured' con YAML idéntico = edición "
                        "manual en el cluster")
    p.add_argument("--live-diff", action="store_true",
                   help="Comparar el manifiesto aplicado contra el estado "
                        "vivo del cluster GKE (kubectl get -o yaml por "
                        "objeto). Requiere kubectl + gcloud")
    p.add_argument("--live-cluster", default="",
                   help="Cluster GKE para --live-diff (vacío = autodetectar "
                        "de logs/config.json/gcloud)")
    p.add_argument("--live-location", default="",
                   help="Zona/región del cluster (ej. us-central1-a)")
    p.add_argument("--live-project", default="",
                   help="Proyecto GCP del cluster (vacío = autodetectar)")
    p.add_argument("--live-timeout", type=int, default=30,
                   help="Timeout por kubectl get (default: 30s)")
    p.add_argument("--top-deployments", type=int, default=10,
                   help="Deployments a revisar buscando efectivos (default: 10)")
    p.add_argument("--output",
                   choices=["json", "csv", "html", "both", "all"], default="",
                   help="Exportar resultados a outcome/ (both=json+csv, "
                        "all=json+csv+html)")
    p.add_argument("--threads", type=int, default=4,
                   help="Pipelines en paralelo (default: 4)")
    p.add_argument("--severity", choices=list(SEV_ORDER), default="NONE",
                   help="Solo mostrar pipelines con severidad >= N en el resumen")
    p.add_argument("--show-skipped", action="store_true",
                   help="Muestra panel por pipeline omitido (sin stage o sin "
                        "deploy efectivo); por defecto se resumen en conteos")
    p.add_argument("--debug", action="store_true")
    return p.parse_args()


# ═══════════════════════════════════════════════════════════════════════════════
# API — definiciones, deployments efectivos, release, logs
# ═══════════════════════════════════════════════════════════════════════════════

def list_release_definitions(client: AzdoClient, debug: bool = False) -> List[Dict]:
    """Todas las release definitions.

    VSRM devuelve el continuation token en el header
    ``x-ms-continuationtoken`` (algunas respuestas también lo traen en el
    body). Sin leer el header solo se descarga la primera página (~200).
    """
    all_values: List[Dict] = []
    token = None
    while True:
        params: Dict = {"api-version": "7.1", "$top": 1000}
        if token:
            params["continuationToken"] = token
        data, headers = client.get(f"{client.base}/definitions",
                                   params=params, return_headers=True)
        all_values.extend(data.get("value", []))
        token = (data.get("continuationToken")
                 or headers.get("x-ms-continuationtoken"))
        if not token:
            break
    if debug and console:
        console.print(f"  [dim]{len(all_values)} release definitions[/]")
    return all_values


def fetch_definition_by_id(client: AzdoClient, def_id) -> Optional[Dict]:
    """GET directo de una definition por ID.

    Fallback para IDs válidos que el listado no incluye (paginación,
    definición creada hace instantes, etc.). None si no existe (404) o
    hay error de red — no propaga excepciones.
    """
    url = f"{client.base}/definitions/{def_id}"
    try:
        resp = client.session.get(url, params={"api-version": "7.1"},
                                  timeout=30)
        return resp.json() if resp.status_code == 200 else None
    except Exception:
        return None


def missing_numeric_tokens(selector: str, defs: List[Dict]) -> List[str]:
    """Tokens numéricos del selector sin match en las definitions dadas."""
    ids = {str(d.get("id")) for d in defs}
    return [t.strip() for t in (selector or "").split(",")
            if t.strip().isdigit() and t.strip() not in ids]


def selector_all_numeric(selector: str) -> List[str]:
    """IDs si el selector son solo tokens numéricos ('905', '1,2,3');
    lista vacía para 'all'/substrings — evita descargar todo el listado
    cuando basta un GET directo por ID."""
    tokens = [t.strip() for t in (selector or "").split(",") if t.strip()]
    if tokens and all(t.isdigit() for t in tokens):
        return tokens
    return []


def select_definitions(defs: List[Dict], selector: str) -> List[Dict]:
    """Filtra definitions por 'all', IDs o substrings de nombre (coma-sep)."""
    sel = (selector or "all").strip()
    if sel.lower() in ("all", "*", ""):
        return defs
    tokens = [t.strip() for t in sel.split(",") if t.strip()]
    out = []
    for d in defs:
        did = str(d.get("id", ""))
        name = (d.get("name") or "").lower()
        for t in tokens:
            if t == did or (not t.isdigit() and t.lower() in name):
                out.append(d)
                break
    return out


def get_definition(client: AzdoClient, def_id) -> Dict:
    return client.get(f"{client.base}/definitions/{def_id}",
                      params={"api-version": "7.1", "$expand": "environments"})


def find_stage_env(definition: Dict, stage_name: str) -> Optional[Dict]:
    """Environment de la definición que corresponde al stage (default prod).

    Match en orden: nombre exacto → sufijo 'duction' (Production/Producción)
    → token de ambiente (_env_token: prod/stg/qa/dev) → substring.
    """
    target = (stage_name or "").lower()
    envs = definition.get("environments", [])
    for e in envs:
        if (e.get("name") or "").lower() == target:
            return e
    if target.endswith("duction"):
        for e in envs:
            if (e.get("name") or "").lower().endswith("duction"):
                return e
    for e in envs:
        if _env_token(e.get("name", "")) == "prod" and _env_token(stage_name) == "prod":
            return e
    for e in envs:
        if target and target in (e.get("name") or "").lower():
            return e
    return None


def find_effective_deployments(client: AzdoClient, def_id, env_id,
                               top: int = 10, limit: int = 2) -> List[Dict]:
    """Últimos deployments EFECTIVOS del stage (deploymentStatus != notDeployed),
    ordenados desc. Deduplica por release.id (la API devuelve una entrada por
    attempt — el mismo release puede aparecer N veces).
    Retorna hasta `limit` releases distintos (soporta --prev-release)."""
    data = client.get(
        f"{client.base}/deployments",
        params={"api-version": "7.1", "definitionId": def_id,
                "definitionEnvironmentId": env_id,
                "queryOrder": "descending", "$top": top})
    effective, seen = [], set()
    for d in data.get("value", []):
        if d.get("deploymentStatus") == "notDeployed":
            continue
        rid = d.get("release", {}).get("id")
        if rid in seen:
            continue
        seen.add(rid)
        effective.append(d)
        if len(effective) >= limit:
            break
    return effective


def get_release(client: AzdoClient, release_id) -> Dict:
    return client.get(f"{client.base}/releases/{release_id}",
                      params={"api-version": "7.1"})


def find_release_env(release: Dict, def_env: Dict) -> Optional[Dict]:
    """Environment del release que corresponde al stage de la definición."""
    name = (def_env.get("name") or "").lower()
    def_env_id = def_env.get("id")
    for e in release.get("environments", []):
        if (e.get("name") or "").lower() == name:
            return e
        if def_env_id is not None and e.get("definitionEnvironmentId") == def_env_id:
            return e
    return None


def extract_stage_tasks(release_env: Dict) -> List[Dict]:
    """Tasks ejecutadas del ÚLTIMO attempt del stage.

    Retorna [{phase_id, task_id, name, log_url}] — mismo recorrido que
    scm_inspection_remediator.discover.
    """
    steps = release_env.get("deploySteps") or []
    step = max(steps, key=lambda s: s.get("attempt", 0)) if steps else {}
    tasks = []
    for ph in step.get("releaseDeployPhases", []):
        for job in ph.get("deploymentJobs", []):
            for t in job.get("tasks", []):
                if t.get("status") in ("skipped", "pending"):
                    continue
                tasks.append({
                    "phase_id": ph.get("id"),
                    "task_id": t.get("id"),
                    "name": t.get("name", "task"),
                    "log_url": t.get("logUrl"),
                })
    return tasks


_K8S_APPLY_CMDS = {"apply", "create", "replace", "patch"}
_K8S_SCRIPT_RX = re.compile(
    r"\bkubectl\s+(apply|create|replace|patch)\b", re.IGNORECASE)


def applyish_task_names(workflow_tasks: List[Dict]) -> set:
    """Nombres de workflowTasks que ejecutan kubectl apply/create/replace/patch
    aunque su displayName no lo indique: tasks Kubernetes@1/Kubectl@1 con
    inputs.command=apply|create|…, o scripts inline que corren kubectl."""
    names = set()
    for t in workflow_tasks:
        inputs = t.get("inputs") or {}
        cmd = (inputs.get("command") or "").strip().lower()
        if cmd in _K8S_APPLY_CMDS:
            if t.get("name"):
                names.add(t["name"])
            continue
        for k in ("inlineScript", "script", "targetScript", "scriptContents"):
            v = inputs.get(k)
            if isinstance(v, str) and _K8S_SCRIPT_RX.search(v):
                if t.get("name"):
                    names.add(t["name"])
                break
    return names


def download_task_logs(client: AzdoClient, release_id, env_id,
                       tasks: List[Dict], pattern: str,
                       apply_names_extra: Optional[set] = None
                       ) -> Tuple[Dict[str, str], set]:
    """Descarga logs de las tasks que matchean el regex (name, case-insens)
    o que están en apply_names_extra (tasks apply-typed detectados por sus
    inputs). Retorna ({nombre: log}, {nombres de tasks de apply})."""
    rx = re.compile(pattern, re.IGNORECASE)
    extra = {n.lower() for n in (apply_names_extra or set())}
    logs: Dict[str, str] = {}
    apply_names: set = set()
    for t in tasks:
        name = t["name"]
        if not rx.search(name) and name.lower() not in extra \
                and "manifest" not in name.lower():
            continue
        if "apply" in name.lower() or name.lower() in extra:
            apply_names.add(name)
        url = t.get("log_url") or (
            f"{client.base}/releases/{release_id}/environments/{env_id}"
            f"/deployPhases/{t['phase_id']}/tasks/{t['task_id']}/logs")
        try:
            logs[name] = client.get(url, raw=True,
                                    params={"api-version": "7.1"})
        except SystemExit:
            raise
        except Exception as e:
            logs[name] = ""
            if console:
                console.print(f"  [yellow]⚠ log '{name}': {e}[/]")
    return logs, apply_names


# ═══════════════════════════════════════════════════════════════════════════════
# PARSERS — logs y manifiesto (puros → unit-testables)
# ═══════════════════════════════════════════════════════════════════════════════

_RE_APPLY_VERDICT = re.compile(
    r"^(\S+)\s+(created|configured|unchanged|deleted|pruned|replaced)\b"
    r"(?:\s*\((?:server )?dry run\))?", re.IGNORECASE)
# kubectl < 1.18 imprime: deployment.apps "web" configured
_RE_APPLY_VERDICT_OLD = re.compile(
    r'^([A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)\s+"([^"]+)"\s+'
    r"(created|configured|unchanged|deleted|pruned|replaced)\b"
    r"(?:\s*\((?:server )?dry run\))?", re.IGNORECASE)
_RE_MISSING_ANNOTATION = re.compile(
    r"resource (\S+) is missing the "
    r"kubectl\.kubernetes\.io/last-applied-configuration")
# kubectl < 1.13: warning genérico sin nombre de recurso
_RE_OLD_APPLY_WARN = re.compile(
    r"apply should be used on resource created by", re.IGNORECASE)


def parse_apply_log(text: str) -> Dict:
    """Parsea salida de `kubectl apply`.

    Soporta formato moderno (`kind/name verdict`) y antiguo
    (`kind "name" verdict`, kubectl < 1.18), más sufijos `(dry run)`.

    Retorna {
      verdicts: {resource_str: created|configured|unchanged|deleted|pruned|
                 replaced},
      missing_annotation: {resources sin last-applied-configuration},
      old_warn: warning genérico de kubectl antiguo (sin recurso),
      errors: [líneas de error],
    }
    """
    verdicts: Dict[str, str] = {}
    missing: set = set()
    errors: List[str] = []
    old_warn = False
    for raw in text.splitlines():
        line = _LOG_TS.sub("", raw.rstrip("\r"))
        m = _RE_MISSING_ANNOTATION.search(line)
        if m:
            missing.add(m.group(1))
            continue
        m = _RE_APPLY_VERDICT_OLD.match(line.strip())
        if m:
            verdicts[f"{m.group(1)}/{m.group(2)}"] = m.group(3).lower()
            continue
        m = _RE_APPLY_VERDICT.search(line)
        if m:
            verdicts[m.group(1)] = m.group(2).lower()
            continue
        if _RE_OLD_APPLY_WARN.search(line):
            old_warn = True
            continue
        low = line.lower()
        if ("error" in low or "forbidden" in low or "refused" in low) \
                and not line.startswith((" ", "#")):
            errors.append(line.strip())
    return {"verdicts": verdicts, "missing_annotation": missing,
            "old_warn": old_warn, "errors": errors}


_YAMLISH = re.compile(
    r"^\s*([A-Za-z_][\w.\-/]*\s*:\s*.*|-\s+.+|#.*|\s*)$")


def _try_doc(block: str) -> Optional[str]:
    """Devuelve el bloque si parsea como doc K8s (kind + metadata)."""
    try:
        obj = yaml.safe_load(block)
    except Exception:
        return None
    if isinstance(obj, dict) and obj.get("kind") \
            and isinstance(obj.get("metadata"), dict):
        return block
    return None


def extract_manifest_docs(text: str) -> List[str]:
    """Extrae documentos YAML de un log (p.ej. salida de `cat manifest.yaml`).

    Tolerante: quita prefijos de timestamp y líneas de control ##, separa por
    '---', y solo conserva bloques que parseen como dict K8s (kind +
    metadata). Si un bloque no parsea por líneas de ruido del log, reintenta
    conservando solo líneas con forma YAML (`key:`, `- item`, comentarios).
    """
    lines = [_LOG_TS.sub("", l.rstrip("\r")) for l in text.splitlines()]
    docs, cur = [], []

    def flush():
        block = "\n".join(cur).strip()
        cur.clear()
        if not block:
            return
        doc = _try_doc(block)
        if doc is None:
            clean = "\n".join(l for l in block.split("\n")
                              if _YAMLISH.match(l))
            doc = _try_doc(clean)
        if doc is not None:
            docs.append(doc)

    for line in lines:
        if line.strip() == "---":
            flush()
            continue
        if line.startswith(("##[", "##vso")):
            continue
        cur.append(line)
    flush()
    return docs


def manifest_key(kind: str, namespace: str, name: str) -> str:
    ns = namespace or ""
    return f"{(kind or '').lower()}/{ns}/{name or ''}"


def parse_manifest_objects(docs: List[str]) -> Dict[str, Dict]:
    """Parsea docs YAML → {key: {kind, namespace, name, canonical}}."""
    out: Dict[str, Dict] = {}
    for i, block in enumerate(docs):
        try:
            obj = yaml.safe_load(block)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        meta = obj.get("metadata") or {}
        kind = obj.get("kind", "")
        name = meta.get("name", "")
        ns = meta.get("namespace", "")
        if not kind or not name:
            continue
        key = manifest_key(kind, ns, name)
        try:
            canonical = yaml.dump(obj, sort_keys=True)
        except Exception:
            canonical = block
        out[key] = {"kind": kind, "namespace": ns, "name": name,
                    "doc_index": i, "canonical": canonical, "obj": obj}
    return out


# Campos poblados por el servidor en `kubectl apply -o yaml` — se excluyen
# de la comparación manifiesto↔resultado para no confundirlos con drift
_VOLATILE_META = {"resourceVersion", "uid", "creationTimestamp",
                  "managedFields", "generation", "selfLink",
                  "deletionTimestamp", "ownerReferences"}
_VOLATILE_ANNOT = {"kubectl.kubernetes.io/last-applied-configuration",
                   "deployment.kubernetes.io/revision"}


def normalize_applied_object(obj: Dict) -> Dict:
    """Quita campos poblados por el servidor (status, resourceVersion,
    last-applied-configuration…) de un objeto devuelto por
    `kubectl apply -o yaml`."""
    o = {k: v for k, v in obj.items() if k != "status"}
    meta = dict(o.get("metadata") or {})
    for k in _VOLATILE_META:
        meta.pop(k, None)
    ann = {k: v for k, v in (meta.get("annotations") or {}).items()
           if k not in _VOLATILE_ANNOT}
    if ann:
        meta["annotations"] = ann
    else:
        meta.pop("annotations", None)
    o["metadata"] = meta
    return o


def _short(v, limit: int = 80) -> str:
    """Valor compacto para diffs: scalars → str; dict/list → flow YAML."""
    if isinstance(v, (dict, list)):
        try:
            s = yaml.dump(v, default_flow_style=True).strip()
        except Exception:
            s = repr(v)
    else:
        s = "" if v is None else str(v)
    return s if len(s) <= limit else s[:limit] + "…"


def _diff_subset(m, a, path: str = "") -> List[Dict]:
    """Campos declarados por el manifiesto (m) que difieren o ausentan en
    el objeto aplicado (a). Compara solo lo que el manifiesto declara —
    defaults del servidor presentes en 'a' se ignoran."""
    diffs: List[Dict] = []
    if isinstance(m, dict):
        if not isinstance(a, dict):
            return [{"path": path or "/", "manifest": _short(m),
                     "apply": "ausente"}]
        for k, v in m.items():
            sub = f"{path}.{k}" if path else str(k)
            if k not in a:
                diffs.append({"path": sub, "manifest": _short(v),
                              "apply": "ausente"})
            else:
                diffs.extend(_diff_subset(v, a[k], sub))
        return diffs
    if isinstance(m, list):
        if not isinstance(a, list) or len(a) < len(m):
            return [{"path": path, "manifest": _short(m),
                     "apply": _short(a)}]
        for i, v in enumerate(m):
            diffs.extend(_diff_subset(v, a[i], f"{path}[{i}]"))
        return diffs
    if m != a:
        diffs.append({"path": path, "manifest": _short(m),
                      "apply": _short(a)})
    return diffs


def _object_of(entry: Dict) -> Dict:
    """Dict K8s de una entrada de parse_manifest_objects (obj o canonical)."""
    o = entry.get("obj")
    if o is not None:
        return o
    try:
        loaded = yaml.safe_load(entry.get("canonical", ""))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def diff_applied_objects(manifest_objects: Dict[str, Dict],
                         apply_objects: Dict[str, Dict]) -> Dict:
    """Comparación elemento-por-elemento del manifiesto contra los objetos
    resultantes del `kubectl apply` (cuando el log imprime los objetos,
    p.ej. `-o yaml`).

    Retorna {
      added:   [Kind/name] — en el resultado del apply pero NO en el
               manifiesto → existe en producción fuera del manifiesto
      removed: [Kind/name] — en el manifiesto sin objeto en el resultado
      same:    [Kind/name] — coincide (los campos del manifiesto están
               todos en el objeto aplicado)
      changed: [{object, fields:[{path, manifest, apply}]}] — mismo
               objeto, campos del manifiesto difieren del aplicado
      placeholders: [Kind/name] — objetos del manifiesto con nombre sin
                    renderizar (excluidos del diff)
    }
    """
    man_all = dict(manifest_objects)
    placeholders = sorted(
        f"{o.get('kind', '?')}/{o.get('name', '?')}"
        for k, o in man_all.items() if _PLACEHOLDER.search(o["name"]))
    man = {k: o for k, o in man_all.items()
           if not _PLACEHOLDER.search(o["name"])}

    def _disp(key, src):
        o = src.get(key) or {}
        return f"{o.get('kind', '?')}/{o.get('name', '?')}"

    added = sorted(set(apply_objects) - set(man))
    removed = sorted(set(man) - set(apply_objects))
    changed, same = [], []
    for k in sorted(set(man) & set(apply_objects)):
        m_obj = normalize_applied_object(_object_of(man[k]))
        a_obj = normalize_applied_object(_object_of(apply_objects[k]))
        fields = _diff_subset(m_obj, a_obj)
        if fields:
            changed.append({"object": _disp(k, man), "fields": fields})
        else:
            same.append(k)

    return {
        "added": [_disp(k, apply_objects) for k in added],
        "added_keys": added,
        "removed": [_disp(k, man) for k in removed],
        "removed_keys": removed,
        "same": [_disp(k, man) for k in same],
        "changed": changed,
        "placeholders": placeholders,
    }


def apply_resource_key(resource: str) -> str:
    """'deployment.apps/foo' → 'deployment//foo' (kind//name, sin ns)."""
    res = resource.strip()
    kind, _, name = res.rpartition("/")
    short_kind = (kind.split(".")[0] if kind else "").lower()
    return f"{short_kind}//{name}"


# Tokens sin renderizar en el archivo mostrado por 'show manifest'
# (#{var}# de Replace Tokens, $(var) de AzDO, {{var}} de Helm/Jinja)
_PLACEHOLDER = re.compile(r"#\{[^}]*\}|\$\([^)]*\)|\{\{[^}]+\}\}")


def map_verdicts(objects: Dict[str, Dict],
                 verdicts: Dict[str, str]) -> Dict[str, Tuple[str, str]]:
    """Mapea verdicts apply → key manifiesto (apply no lleva namespace).
    Recursos sin objeto manifiesto quedan bajo la clave '?//<res>'."""
    out: Dict[str, Tuple[str, str]] = {}
    for res, verdict in verdicts.items():
        akey = apply_resource_key(res)
        match = next((k for k, o in objects.items()
                      if f"{o['kind'].lower()}//{o['name']}" == akey), None)
        out[match or f"?//{res}"] = (res, verdict)
    return out


def analyze_manifest(objects: Dict[str, Dict], apply: Dict,
                     prev_objects: Optional[Dict[str, Dict]] = None,
                     applied_diff: Optional[Dict] = None) -> List[Dict]:
    """Genera findings de drift a partir de manifiesto + salida apply.

    apply acepta además: 'log_names' (logs apply descargados), 'empty_logs'
    (logs apply vacíos/no descargables) y 'old_warn' (warning genérico de
    kubectl < 1.13) para diagnosticar logs sin verdicts.

    prev_objects (opcional): objetos del release efectivo anterior — habilita
    la señal 'configured con YAML idéntico = edición manual'.

    Los findings ligados a un objeto llevan 'key' = clave del objeto en el
    manifiesto, o '?//<res>' para recursos solo vistos en el apply.
    """
    findings: List[Dict] = []

    # Mapear verdicts apply → key manifiesto (apply no lleva namespace)
    verdict_by_key = map_verdicts(objects, apply.get("verdicts", {}))

    # Diagnóstico de logs apply sin verdicts ni vacíos
    apply_logs = apply.get("log_names", [])
    empty_apply = set(apply.get("empty_logs", [])) & set(apply_logs)
    if apply_logs and not apply.get("verdicts") \
            and len(empty_apply) < len(apply_logs):
        findings.append({
            "severity": "MEDIUM", "rule": "APPLY_NO_VERDICTS",
            "object": "",
            "detail": "El log de apply no contiene líneas de verdict "
                      "reconocibles (created/configured/unchanged) — formato "
                      "no soportado o apply en modo silencioso.",
        })
    for name in apply.get("empty_logs", []):
        findings.append({
            "severity": "INFO", "rule": "EMPTY_LOG",
            "object": "",
            "detail": f"Log de '{name}' vacío o no descargable.",
        })
    if apply.get("old_warn"):
        findings.append({
            "severity": "LOW", "rule": "OLD_APPLY_WARNING",
            "object": "",
            "detail": "kubectl antiguo emitió el warning genérico 'apply "
                      "should be used on resource created by either create "
                      "--save-config or apply' — hay recursos no gestionados "
                      "por apply, pero la versión no indica cuáles.",
        })

    # Señal 1 (HIGH): recurso sin anotación last-applied-configuration
    for res in sorted(apply.get("missing_annotation", [])):
        vk = next((k for k, (rr, _) in verdict_by_key.items() if rr == res),
                  None)
        f = {
            "severity": "HIGH", "rule": "NOT_MANAGED_BY_APPLY",
            "object": res,
            "detail": "Existe en el cluster sin anotación "
                      "last-applied-configuration — creado fuera de "
                      "kubectl apply (manipulación directa u otra vía).",
        }
        if vk:
            f["key"] = vk
        findings.append(f)

    # Señal 3 (MEDIUM): objetos del manifiesto sin verdict en apply
    for key, obj in objects.items():
        if _PLACEHOLDER.search(obj["name"]):
            findings.append({
                "severity": "INFO", "rule": "UNRENDERED_NAME",
                "object": f"{obj['kind']}/{obj['name']}", "key": key,
                "detail": "El nombre contiene placeholders sin renderizar — "
                          "'show manifest' mostró el template antes de la "
                          "sustitución de tokens.",
            })
            continue
        if key not in verdict_by_key:
            findings.append({
                "severity": "MEDIUM", "rule": "NOT_APPLIED",
                "object": f"{obj['kind']}/{obj['name']}", "key": key,
                "detail": "Presente en 'show manifest' pero sin línea de "
                          "salida en 'kubectl apply'.",
            })

    # Verdicts recorridos
    for key, (res, verdict) in verdict_by_key.items():
        if key not in objects:
            findings.append({
                "severity": "LOW", "rule": "APPLIED_NOT_IN_MANIFEST",
                "object": res, "key": key,
                "detail": "El apply procesó un recurso que no se vio en "
                          "'show manifest' (¿otro doc del archivo?).",
            })
            continue
        obj = objects[key]
        if verdict == "created":
            findings.append({
                "severity": "INFO", "rule": "CREATED",
                "object": res, "key": key,
                "detail": "Recurso creado por este apply (nuevo o recreado).",
            })
        elif verdict == "configured":
            if prev_objects is not None and key in prev_objects:
                if prev_objects[key]["canonical"] == obj["canonical"]:
                    findings.append({
                        "severity": "HIGH", "rule": "EXTERNAL_MODIFICATION",
                        "object": res, "key": key,
                        "detail": "Manifiesto idéntico al release efectivo "
                                  "anterior pero el apply tuvo que "
                                  "RECONFIGURAR el objeto — el estado vivo "
                                  "difería del YAML (edición manual "
                                  "probable).",
                    })
                else:
                    findings.append({
                        "severity": "INFO", "rule": "EXPECTED_CONFIG",
                        "object": res, "key": key,
                        "detail": "Reconfigurado — el manifiesto cambió "
                                  "respecto al release anterior (cambio "
                                  "vía pipeline).",
                    })
            else:
                findings.append({
                    "severity": "INFO", "rule": "CONFIGURED",
                    "object": res, "key": key,
                    "detail": "Reconfigurado por el apply (sin release "
                              "previo para distinguir causa — use "
                              "--prev-release).",
                })

    # Comparación elemento-por-elemento (cuando el apply imprime los
    # objetos resultantes, p.ej. `kubectl apply -o yaml`)
    if applied_diff:
        for key, disp in zip(applied_diff.get("added_keys", []),
                             applied_diff.get("added", [])):
            findings.append({
                "severity": "MEDIUM", "rule": "EXTRA_IN_PROD",
                "object": disp, "key": key,
                "detail": "Objeto presente en el resultado del apply pero "
                          "ausente del manifiesto — existe en producción "
                          "fuera del manifiesto aplicado (¿aplicado desde "
                          "otra task/archivo, o residual?).",
            })
        for c in applied_diff.get("changed", []):
            paths = ", ".join(f["path"] for f in c["fields"][:4])
            extra = (f" (+{len(c['fields']) - 4} más)"
                     if len(c["fields"]) > 4 else "")
            findings.append({
                "severity": "MEDIUM", "rule": "SPEC_DIFFERS",
                "object": c["object"],
                "detail": f"Campos del manifiesto que difieren del objeto "
                          f"aplicado: {paths}{extra} — ¿mutación por "
                          f"webhook, defaults o token no sustituido?",
            })

    for err in apply.get("errors", [])[:10]:
        findings.append({
            "severity": "MEDIUM", "rule": "APPLY_ERROR",
            "object": "",
            "detail": err[:200],
        })
    return findings


# ═══════════════════════════════════════════════════════════════════════════════
# LIVE DIFF — manifiesto vs estado vivo del cluster (kubectl get)
# ═══════════════════════════════════════════════════════════════════════════════

_LIVE_STATE_MARK = {"same": "✓", "changed": "~", "missing": "✗",
                    "error": "?"}

# Pistas del cluster destino dentro de los logs del release
_GKE_CTX_RE = re.compile(r"gke_([^_\s\"']+)_([^_\s\"']+)_([^_\s\"']+)")
_GET_CREDS_RE = re.compile(
    r"container\s+clusters\s+get-credentials\s+([a-z0-9][a-z0-9-]*)", re.I)
_GCLOUD_PROJ_RE = re.compile(r"--project[=\s]+([a-z0-9-]+)")
_GCLOUD_LOC_RE = re.compile(r"--(?:zone|region)[=\s]+([a-z0-9-]+)")


def detect_cluster_hints(logs: Dict[str, str]) -> Dict[str, str]:
    """Extrae proyecto/cluster/location de los propios logs del release
    (get-credentials, contextos gke_*, flags --project/--zone/--region)."""
    hints: Dict[str, str] = {}
    for text in (logs or {}).values():
        for line in (text or "").splitlines():
            m = _GKE_CTX_RE.search(line)
            if m:
                hints.update(project=m.group(1), location=m.group(2),
                             cluster=m.group(3))
            m = _GET_CREDS_RE.search(line)
            if m:
                hints["cluster"] = m.group(1)
                mp = _GCLOUD_PROJ_RE.search(line)
                if mp:
                    hints["project"] = mp.group(1)
                ml = _GCLOUD_LOC_RE.search(line)
                if ml:
                    hints["location"] = ml.group(1)
    return hints


def gcloud_default_project(timeout: int = 15) -> str:
    """Proyecto activo de `gcloud config` ('' si no hay o falla)."""
    try:
        r = subprocess.run("gcloud config get-value project", shell=True,
                           capture_output=True, text=True, timeout=timeout)
        v = (r.stdout or "").strip()
        return "" if r.returncode or v.startswith("(") else v
    except Exception:
        return ""


def gcloud_find_single_cluster(project: str, timeout: int = 30) -> Dict:
    """{cluster, location} si el proyecto tiene EXACTAMENTE un cluster
    GKE; {} si hay 0, varios o el comando falla."""
    try:
        r = subprocess.run(
            f"gcloud container clusters list --project={project} "
            "--format=value(name,location)",
            shell=True, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            return {}
        rows = [l.split() for l in (r.stdout or "").splitlines()
                if l.strip()]
        if len(rows) == 1 and len(rows[0]) >= 2:
            return {"cluster": rows[0][0], "location": rows[0][1]}
    except Exception:
        pass
    return {}


def resolve_live_target(args, logs: Dict[str, str], cfg: Dict) -> Dict:
    """Resuelve {project, cluster, location, source, resolved}:
    args explícitos > pistas en logs > config.json > gcloud."""
    a_project = getattr(args, "live_project", "") or ""
    a_cluster = getattr(args, "live_cluster", "") or ""
    a_location = getattr(args, "live_location", "") or ""
    target = {"project": a_project, "cluster": a_cluster,
              "location": a_location, "source": "", "resolved": False}
    src: List[str] = []
    if a_project or a_cluster or a_location:
        src.append("args")
    hints = detect_cluster_hints(logs)
    for k in ("cluster", "location", "project"):
        if not target[k] and hints.get(k):
            target[k] = hints[k]
            src.append("logs")
    gcp = (cfg or {}).get("gcp", {}) or {}
    k8s = gcp.get("kubernetes", {}) or {}
    for k, val in (("project", gcp.get("project_id", "")),
                   ("cluster", k8s.get("cluster_name", "")),
                   ("location", k8s.get("cluster_region", ""))):
        if not target[k] and val:
            target[k] = val
            src.append("config")
    if not target["project"]:
        target["project"] = gcloud_default_project()
        if target["project"]:
            src.append("gcloud")
    if target["project"] and not (target["cluster"] and target["location"]):
        found = gcloud_find_single_cluster(target["project"],
                                           getattr(args, "live_timeout", 30))
        for k in ("cluster", "location"):
            if not target[k] and found.get(k):
                target[k] = found[k]
                src.append("gcloud")
    target["source"] = "+".join(dict.fromkeys(src)) or "—"
    target["resolved"] = bool(
        target["project"] and target["cluster"] and target["location"])
    return target


def _kubectl(args: List[str], kube_env: dict,
             timeout: int) -> Tuple[str, str]:
    """Ejecuta kubectl; retorna (stdout, error). 'NOTFOUND' marca 404."""
    try:
        r = subprocess.run(["kubectl"] + args, capture_output=True,
                           text=True, timeout=timeout, env=kube_env)
    except subprocess.TimeoutExpired:
        return "", f"timeout >{timeout}s"
    except FileNotFoundError:
        return "", "kubectl no instalado"
    except Exception as e:
        return "", str(e)[:160]
    if r.returncode != 0:
        err = (r.stderr or r.stdout or "").strip()
        if "NotFound" in err or "not found" in err:
            return "", "NOTFOUND"
        return "", (err.splitlines()[0] if err
                    else f"rc={r.returncode}")[:200]
    return r.stdout, ""


def kubectl_get_live(context: str, kube_env: dict, kind: str, name: str,
                     namespace: str, timeout: int) -> Tuple[Optional[Dict], str]:
    """Estado vivo de un objeto: (dict|None, error).

    Sin namespace declarado: intenta el ns por defecto del contexto y, si no
    existe ahí, busca por field-selector en todos los namespaces."""
    base = ["--context", context, "get", (kind or "").lower()]
    if namespace:
        out, err = _kubectl(base + [name, "-n", namespace, "-o", "yaml"],
                            kube_env, timeout)
    else:
        out, err = _kubectl(base + [name, "-o", "yaml"], kube_env, timeout)
        if err == "NOTFOUND":
            out, err = _kubectl(
                base + ["-A", "--field-selector", f"metadata.name={name}",
                        "-o", "json"], kube_env, timeout)
            if not err:
                try:
                    items = (json.loads(out) or {}).get("items") or []
                except Exception:
                    items = []
                if len(items) == 1:
                    return items[0], ""
                if items:
                    return items[0], ""
                return None, "NOTFOUND"
    if err:
        return None, err
    try:
        obj = yaml.safe_load(out)
        return (obj if isinstance(obj, dict) else None), ""
    except Exception:
        return None, "YAML inválido"


def analyze_live_diff(objects: Dict[str, Dict], kube_env: dict, context: str,
                      timeout: int = 30,
                      extra_objects: Optional[Dict] = None) -> Dict:
    """kubectl get por objeto → rows {key, object, state, fields, detail}.

    extra_objects: objetos vistos en el apply pero no en el manifiesto
    (se verifican igualmente, marcados source='apply')."""
    rows: List[Dict] = []
    stats = {"same": 0, "changed": 0, "missing": 0, "error": 0}
    seen: set = set()
    for source, pool in (("manifest", objects or {}),
                         ("apply", extra_objects or {})):
        for key, o in sorted(pool.items()):
            if key in seen or _PLACEHOLDER.search(o.get("name", "")):
                continue
            seen.add(key)
            live, err = kubectl_get_live(
                context, kube_env, o["kind"], o["name"],
                o.get("namespace", ""), timeout)
            row = {"key": key, "source": source,
                   "object": f"{o['kind']}/{o['name']}",
                   "ns": o.get("namespace") or "",
                   "state": "", "fields": [], "detail": "",
                   "managed": None}
            if err == "NOTFOUND":
                row["state"] = "missing"
                row["detail"] = "No existe en el cluster."
            elif err:
                row["state"] = "error"
                row["detail"] = err
            elif live is None:
                row["state"] = "error"
                row["detail"] = "respuesta vacía del cluster"
            else:
                ann = (live.get("metadata") or {}).get("annotations") or {}
                row["managed"] = ("kubectl.kubernetes.io/"
                                  "last-applied-configuration") in ann
                if source == "manifest":
                    fields = _diff_subset(
                        normalize_applied_object(_object_of(o)),
                        normalize_applied_object(live))
                    row["fields"] = fields
                    if fields:
                        row["state"] = "changed"
                        row["replicas_only"] = all(
                            f["path"] == "spec.replicas" for f in fields)
                    else:
                        row["state"] = "same"
                else:
                    row["state"] = "same"
            stats[row["state"]] += 1
            rows.append(row)
    return {"rows": rows, "stats": stats}


def run_live_diff(objects: Dict[str, Dict], logs: Dict[str, str], args,
                  extra_objects: Optional[Dict] = None) -> Dict:
    """Resuelve el cluster, obtiene credenciales y difiere cada objeto."""
    live: Dict = {"enabled": True, "target": {}, "resolved": False,
                  "error": "", "rows": [], "stats": {}}
    if not objects and not extra_objects:
        live["error"] = "sin objetos que verificar"
        return live
    if ensure_gke_cluster_credentials is None:
        live["error"] = "helpers GKE no disponibles (scm/utils.py)"
        return live
    for tool in ("kubectl", "gcloud"):
        if not shutil.which(tool):
            live["error"] = f"{tool} no encontrado en PATH"
            return live
    target = resolve_live_target(args, logs, load_config())
    live["target"] = target
    if not target["resolved"]:
        live["error"] = ("cluster no resuelto — indique --live-cluster, "
                         "--live-location y --live-project")
        return live
    live["resolved"] = True
    ok = ensure_gke_cluster_credentials(
        target["project"], target["cluster"], target["location"],
        timeout=max(getattr(args, "live_timeout", 30), 60))
    if not ok:
        live["error"] = (f"get-credentials falló para {target['cluster']} "
                         f"@ {target['location']} ({target['project']})")
        return live
    ctx = gke_context_name(target["project"], target["location"],
                           target["cluster"])
    kube_env = gke_kube_env(target["cluster"], target["project"])
    live.update(analyze_live_diff(objects, kube_env, ctx,
                                  getattr(args, "live_timeout", 30),
                                  extra_objects))
    return live


def live_diff_findings(live: Dict) -> List[Dict]:
    """Findings de la comparación manifiesto vs cluster vivo."""
    findings: List[Dict] = []
    if not live:
        return findings
    if live.get("error"):
        findings.append({
            "severity": "INFO", "rule": "LIVE_UNAVAILABLE", "object": "",
            "detail": f"--live-diff sin resultados: {live['error']}"})
        return findings
    for row in live.get("rows", []):
        st, disp = row["state"], row["object"]
        if st == "missing":
            if row.get("source") == "apply":
                findings.append({
                    "severity": "LOW", "rule": "LIVE_EXTRA_GONE",
                    "object": disp, "key": row["key"],
                    "detail": "Objeto aplicado por el pipeline que ya no "
                              "existe en el cluster vivo (¿limpieza manual "
                              "o del apply posterior?)."})
            else:
                findings.append({
                    "severity": "HIGH", "rule": "LIVE_MISSING",
                    "object": disp, "key": row["key"],
                    "detail": "Declarado en el manifiesto pero NO existe en "
                              "el cluster vivo — eliminado post-deploy."})
        elif st == "changed":
            if row.get("replicas_only"):
                rep = row["fields"][0]
                findings.append({
                    "severity": "LOW", "rule": "LIVE_REPLICAS_DIFF",
                    "object": disp, "key": row["key"],
                    "detail": f"spec.replicas difiere: manifiesto "
                              f"{rep['manifest']} → vivo {rep['apply']} — "
                              f"¿HPA o escalado manual?"})
            else:
                paths = ", ".join(f["path"] for f in row["fields"][:4])
                extra = (f" (+{len(row['fields']) - 4} más)"
                         if len(row["fields"]) > 4 else "")
                findings.append({
                    "severity": "MEDIUM", "rule": "LIVE_SPEC_DIFFERS",
                    "object": disp, "key": row["key"],
                    "detail": f"Campos del manifiesto que difieren del "
                              f"estado vivo: {paths}{extra} — edición "
                              f"post-deploy (kubectl edit/patch, consola, "
                              f"otro pipeline)."})
        elif st == "error":
            findings.append({
                "severity": "LOW", "rule": "LIVE_CHECK_ERROR",
                "object": disp, "key": row["key"],
                "detail": f"No se pudo verificar contra el cluster: "
                          f"{row['detail']}"})
        if st in ("same", "changed") and row.get("managed") is False:
            findings.append({
                "severity": "HIGH", "rule": "LIVE_NOT_MANAGED",
                "object": disp, "key": row["key"],
                "detail": "El objeto vivo carece de la anotación "
                          "last-applied-configuration — NO está gestionado "
                          "por kubectl apply (creado/reescrito por otra "
                          "vía)."})
    return findings


# ═══════════════════════════════════════════════════════════════════════════════
# DIFF — definición actual vs snapshot del release
# ═══════════════════════════════════════════════════════════════════════════════

def _env_workflow_tasks(env: Dict) -> List[Dict]:
    """workflowTasks del env — def actual (deployPhases) o snapshot del
    release (releaseDefinitionEnvironment.deployPhases /
    deployPhasesSnapshot)."""
    tasks: List[Dict] = []
    for phase in env.get("deployPhases", []):
        tasks.extend(phase.get("workflowTasks", []))
    if not tasks:
        inner = env.get("releaseDefinitionEnvironment", {})
        for phase in inner.get("deployPhases", []):
            tasks.extend(phase.get("workflowTasks", []))
    if not tasks:
        for phase in env.get("deployPhasesSnapshot", []):
            tasks.extend(phase.get("workflowTasks", []))
    return tasks


_FALSY_INPUT = {"", "false", "0", "no", "none"}


def _inputs_equiv(a, b) -> bool:
    """True si los inputs son equivalentes. Un input ausente (None) equivale
    a un valor falsy explícito ('false', '', '0') — AzDO materializa defaults
    falsy al re-guardar la definición, generando diffs espurios."""
    if a == b:
        return True
    if (a is None and str(b).strip().lower() in _FALSY_INPUT) or \
            (b is None and str(a).strip().lower() in _FALSY_INPUT):
        return True
    return False


def diff_env_def_vs_release(def_env: Dict, release_env: Dict) -> Dict:
    """Diff definición-actual vs snapshot-del-release para el stage:
    tasks añadidas/eliminadas, versión, inputs y variables."""
    cur_tasks = _env_workflow_tasks(def_env)
    snap_tasks = _env_workflow_tasks(release_env)

    def _idx(tasks: List[Dict]) -> Dict:
        return {t.get("taskId") or t.get("name", ""): t for t in tasks}

    cur_idx, snap_idx = _idx(cur_tasks), _idx(snap_tasks)
    cur_ids, snap_ids = set(cur_idx), set(snap_idx)

    added = [cur_idx[k].get("name", "?") for k in sorted(cur_ids - snap_ids)]
    removed = [snap_idx[k].get("name", "?") for k in sorted(snap_ids - cur_ids)]
    version_changed, inputs_changed = [], []
    for k in sorted(cur_ids & snap_ids):
        ct, st = cur_idx[k], snap_idx[k]
        name = ct.get("name", "?")
        if ct.get("version", "") != st.get("version", ""):
            version_changed.append(
                f"{name}: {st.get('version','')} → {ct.get('version','')}")
        cin = ct.get("inputs") or {}
        sin = st.get("inputs") or {}
        diff_keys = [kk for kk in set(cin) | set(sin)
                     if not _inputs_equiv(cin.get(kk), sin.get(kk))]
        for kk in sorted(diff_keys):
            inputs_changed.append({
                "task": name, "input": kk,
                "snapshot": str(sin.get(kk))[:120],
                "current": str(cin.get(kk))[:120],
            })

    cur_vars = set((def_env.get("variables") or {}).keys())
    snap_env_src = (release_env.get("releaseDefinitionEnvironment")
                    or release_env)
    snap_vars = set((snap_env_src.get("variables") or {}).keys())

    return {
        "tasks_added": added,
        "tasks_removed": removed,
        "tasks_version_changed": version_changed,
        "task_inputs_changed": inputs_changed,
        "vars_added": sorted(cur_vars - snap_vars),
        "vars_removed": sorted(snap_vars - cur_vars),
        "tasks_available": bool(cur_tasks or snap_tasks),
    }


def diff_has_changes(d: Dict) -> bool:
    return any(d.get(k) for k in ("tasks_added", "tasks_removed",
                                  "tasks_version_changed",
                                  "task_inputs_changed",
                                  "vars_added", "vars_removed"))


# ═══════════════════════════════════════════════════════════════════════════════
# ANÁLISIS POR PIPELINE
# ═══════════════════════════════════════════════════════════════════════════════

def analyze_definition(client: AzdoClient, summary: Dict, args,
                       pattern: str) -> Dict:
    """Pipeline completo para una release definition."""
    result: Dict = {
        "definition_id": summary.get("id"),
        "definition_name": summary.get("name", "?"),
        "stage": args.stage_name,
        "release_id": None, "release_name": "", "release_created": "",
        "deployment_status": "",
        "task_logs": [], "manifest_objects": 0,
        "objects": {}, "apply_verdicts": {},
        "manifest_log_names": [], "apply_log_names": [],
        "apply_counts": {v: 0 for v in _APPLY_VERDICTS},
        "def_release_diff": None,
        "findings": [],
        "error": "",
    }
    try:
        definition = get_definition(client, summary["id"])
    except SystemExit:
        raise
    except Exception as e:
        result["error"] = f"definition: {e}"
        return result

    def_env = find_stage_env(definition, args.stage_name)
    if not def_env:
        result["error"] = f"stage '{args.stage_name}' no existe en la definición"
        return result

    limit = 2 if args.prev_release else 1
    try:
        effective = find_effective_deployments(
            client, summary["id"], def_env["id"],
            top=args.top_deployments, limit=limit)
    except Exception as e:
        result["error"] = f"deployments: {e}"
        return result
    if not effective:
        result["error"] = "sin deploy efectivo en el stage"
        return result

    def _analyze_release(dep: Dict, want_logs: bool) -> Dict:
        rid = dep.get("release", {}).get("id")
        rel = get_release(client, rid)
        env = find_release_env(rel, def_env)
        tasks = extract_stage_tasks(env) if env else []
        extra = applyish_task_names(_env_workflow_tasks(env)) if env else set()
        logs, apply_names = (
            download_task_logs(client, rid, env.get("id"), tasks, pattern,
                               apply_names_extra=extra)
            if want_logs and env else ({}, set()))
        return {"release": rel, "env": env, "tasks": tasks,
                "logs": logs, "apply_names": apply_names}

    try:
        latest = _analyze_release(effective[0], want_logs=True)
    except SystemExit:
        raise
    except Exception as e:
        result["error"] = f"release: {e}"
        return result

    rel, rel_env, logs = latest["release"], latest["env"], latest["logs"]
    result["release_id"] = rel.get("id")
    result["release_name"] = rel.get("name", "")
    result["release_created"] = rel.get("createdOn", "")
    result["deployment_status"] = effective[0].get("deploymentStatus", "")
    result["task_logs"] = sorted(logs.keys())
    if not logs:
        result["findings"].append({
            "severity": "INFO", "rule": "NO_MANIFEST_TASKS", "object": "",
            "detail": "Ninguna task del stage produjo log de manifiesto/apply "
                      "(¿el pipeline no usa las 3 tasks de manifiesto?).",
        })

    # diff definición vs snapshot del release
    if rel_env:
        result["def_release_diff"] = diff_env_def_vs_release(def_env, rel_env)
        if diff_has_changes(result["def_release_diff"]):
            result["findings"].append({
                "severity": "MEDIUM", "rule": "DEF_RELEASE_DRIFT",
                "object": "",
                "detail": "La definición difiere del snapshot del último "
                          "release efectivo (tasks/inputs/variables).",
            })

    # manifiesto + apply
    manifest_docs: List[str] = []
    manifest_log_names: List[str] = []
    apply = {"verdicts": {}, "missing_annotation": set(), "errors": [],
             "old_warn": False, "log_names": [], "empty_logs": []}
    apply_docs: List[str] = []
    apply_names = latest.get("apply_names", set())
    for name, text in logs.items():
        if name in apply_names:
            apply["log_names"].append(name)
            if not (text or "").strip():
                apply["empty_logs"].append(name)
                continue
            parsed = parse_apply_log(text)
            apply["verdicts"].update(parsed["verdicts"])
            apply["missing_annotation"] |= parsed["missing_annotation"]
            apply["errors"].extend(parsed["errors"])
            apply["old_warn"] = apply["old_warn"] or parsed["old_warn"]
            # objetos resultantes del apply (kubectl apply -o yaml)
            apply_docs.extend(extract_manifest_docs(text))
        elif "manifest" in name.lower():
            manifest_log_names.append(name)
            if not (text or "").strip():
                apply["empty_logs"].append(name)
                continue
            manifest_docs.extend(extract_manifest_docs(text))

    result["manifest_log_names"] = manifest_log_names
    result["apply_log_names"] = list(apply["log_names"])
    objects = parse_manifest_objects(manifest_docs)
    if manifest_log_names and not objects:
        result["findings"].append({
            "severity": "INFO", "rule": "MANIFEST_NO_DOCS", "object": "",
            "detail": "Los logs de manifiesto no contenían documentos YAML "
                      "K8s reconocibles (kind + metadata).",
        })
    apply_objects = parse_manifest_objects(apply_docs)
    if apply_objects:
        result["apply_result_objects"] = {
            k: {"kind": o["kind"], "namespace": o["namespace"],
                "name": o["name"]} for k, o in apply_objects.items()}
        result["applied_diff"] = diff_applied_objects(objects, apply_objects)

    result["manifest_objects"] = len(objects)
    result["objects"] = {k: {"kind": o["kind"], "namespace": o["namespace"],
                             "name": o["name"]} for k, o in objects.items()}
    result["apply_verdicts"] = dict(apply["verdicts"])
    for v in apply["verdicts"].values():
        if v in result["apply_counts"]:
            result["apply_counts"][v] += 1

    prev_objects = None
    if args.prev_release and len(effective) >= 2:
        try:
            prev = _analyze_release(effective[1], want_logs=True)
            prev_apply_names = prev.get("apply_names", set())
            prev_docs: List[str] = []
            prev_mlog_names: List[str] = []
            prev_verdicts = 0
            for name, text in prev["logs"].items():
                if name in prev_apply_names:
                    if (text or "").strip():
                        prev_verdicts += len(
                            parse_apply_log(text)["verdicts"])
                elif "manifest" in name.lower():
                    prev_mlog_names.append(name)
                    prev_docs.extend(extract_manifest_docs(text))
            prev_objects = parse_manifest_objects(prev_docs)
            result["prev_release_id"] = prev["release"].get("id")
            result["prev_release_name"] = prev["release"].get("name", "")
            result["prev_manifest_log_names"] = prev_mlog_names
            result["prev_apply_verdicts"] = prev_verdicts
            result["prev_manifest_diff"] = diff_manifest_objects(
                objects, prev_objects)
            result["prev_objects"] = {
                k: {"kind": o["kind"], "namespace": o["namespace"],
                    "name": o["name"]} for k, o in prev_objects.items()}
        except Exception as e:
            result["prev_release_error"] = str(e)

    result["findings"].extend(
        analyze_manifest(objects, apply, prev_objects,
                         result.get("applied_diff")))

    # ── Comparación 3: manifiesto vs estado vivo del cluster ──
    if getattr(args, "live_diff", False):
        result["live_diff"] = run_live_diff(
            objects, logs, args,
            extra_objects={k: o for k, o in apply_objects.items()
                           if k not in objects})
        result["findings"].extend(
            live_diff_findings(result["live_diff"]))

    result["severity"] = min(
        (f["severity"] for f in result["findings"]),
        key=lambda s: SEV_ORDER.get(s, 9), default="NONE")
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# REPORTE + EXPORT
# ═══════════════════════════════════════════════════════════════════════════════

def _print_finding(f: Dict):
    sev = f["severity"]
    if console:
        console.print(f"    [{SEV_STYLE[sev]}]{sev:<8}[/] "
                      f"[bold]{f['rule']}[/] {f['object']}")
        console.print(f"      [dim]{f['detail']}[/]")
    else:
        print(f"    {sev:<8} {f['rule']} {f['object']} — {f['detail']}")


def build_object_rows(r: Dict) -> Tuple[List[Dict], List[Dict]]:
    """Filas para la tabla objeto×apply del pipeline + findings sin objeto.

    Cada fila: objeto, ns, en_manifiesto (✓/✗), verdict apply, severidad
    (la peor de sus findings) y reglas. Findings sin 'key' (DEF_RELEASE_DRIFT,
    APPLY_ERROR, EMPTY_LOG, …) van en la segunda lista.
    """
    objects = r.get("objects") or {}
    vmap = map_verdicts(objects, r.get("apply_verdicts") or {})
    fby_key: Dict[str, List[Dict]] = {}
    other: List[Dict] = []
    for f in r.get("findings", []):
        if f.get("key"):
            fby_key.setdefault(f["key"], []).append(f)
        else:
            other.append(f)

    live_by_key = {x["key"]: x
                   for x in (r.get("live_diff") or {}).get("rows", [])}
    live_ran = bool(r.get("live_diff"))

    def _row(key, obj_name, ns, in_manifest, verdict):
        fs = fby_key.get(key, [])
        sev = min((f["severity"] for f in fs),
                  key=lambda s: SEV_ORDER.get(s, 9), default="")
        lv = live_by_key.get(key) or {}
        return {"object": obj_name, "ns": ns, "in_manifest": in_manifest,
                "verdict": verdict or "—", "severity": sev,
                "live": (_LIVE_STATE_MARK.get(lv.get("state", ""), "—")
                         if live_ran else ""),
                "rules": ", ".join(sorted({f["rule"] for f in fs}))}

    rows = []
    for key, obj in objects.items():
        _res, verdict = vmap.get(key, ("", ""))
        rows.append(_row(key, f"{obj['kind']}/{obj['name']}",
                         obj.get("namespace") or "—", "✓", verdict))
    apply_res = r.get("apply_result_objects") or {}
    for key, obj in apply_res.items():
        if key in objects:
            continue
        # objeto en el resultado del apply pero no en el manifiesto
        verdict = next((v for k, (_rs, v) in vmap.items()
                        if k.startswith("?//")
                        and apply_resource_key(_rs)
                        == f"{obj['kind'].lower()}//{obj['name']}"),
                       "yaml")
        rows.append(_row(key, f"{obj['kind']}/{obj['name']}",
                         obj.get("namespace") or "—", "✗", verdict))
    apply_only = set(apply_res) - set(objects)
    for key, (res, verdict) in vmap.items():
        if key.startswith("?//"):
            # no duplicar: verdict ya representado por la fila apply-result
            if apply_resource_key(res) in {
                    f"{o['kind'].lower()}//{o['name']}"
                    for k, o in apply_res.items() if k in apply_only}:
                continue
            rows.append(_row(key, res, "—", "✗", verdict))
    rows.sort(key=lambda x: (SEV_ORDER.get(x["severity"], 99)
                             if x["severity"] else 99, x["object"]))
    return rows, other


def consistency_summary(r: Dict) -> Dict:
    """Verificación explícita de consistencia entre las tasks de manifiesto
    y las de apply del último release efectivo.

    Retorna {manifest_logs, apply_logs, objects, verdicts,
             missing_in_apply, applied_not_in_manifest}.
    """
    rows, _ = build_object_rows(r)
    return {
        "manifest_logs": r.get("manifest_log_names") or [],
        "apply_logs": r.get("apply_log_names") or [],
        "objects": r.get("manifest_objects", 0),
        "verdicts": len(r.get("apply_verdicts") or {}),
        "result_objects": len(r.get("apply_result_objects") or {}),
        "missing_in_apply": [
            x["object"] for x in rows
            if x["in_manifest"] == "✓" and x["verdict"] == "—"
            and "UNRENDERED_NAME" not in x["rules"]],
        "applied_not_in_manifest": [
            x["object"] for x in rows if x["in_manifest"] == "✗"],
    }


def diff_manifest_objects(cur: Dict[str, Dict],
                          prev: Dict[str, Dict]) -> Dict:
    """Diff doc-a-doc entre manifiestos de dos releases (por canonical YAML).

    Retorna {added, removed, same, changed:[{object, diff}]} — las listas
    contienen 'Kind/name'; 'changed' incluye un extracto unified-diff
    (hasta 8 líneas +/- del cuerpo)."""
    def _disp(key, src):
        o = src.get(key) or {}
        return f"{o.get('kind', '?')}/{o.get('name', '?')}"

    added = sorted(set(cur) - set(prev))
    removed = sorted(set(prev) - set(cur))
    changed, same = [], []
    for k in sorted(set(cur) & set(prev)):
        if cur[k]["canonical"] == prev[k]["canonical"]:
            same.append(k)
        else:
            changed.append(k)

    def _excerpt(key):
        a = prev[key]["canonical"].splitlines()
        b = cur[key]["canonical"].splitlines()
        d = difflib.unified_diff(a, b, lineterm="", n=0)
        return [l for l in d
                if l.startswith(("+", "-"))
                and not l.startswith(("+++", "---"))][:8]

    return {
        "added": [_disp(k, cur) for k in added],
        "removed": [_disp(k, prev) for k in removed],
        "same": [_disp(k, cur) for k in same],
        "changed": [{"object": _disp(k, cur), "diff": _excerpt(k)}
                    for k in changed],
    }


def print_result(r: Dict):
    head = (f"[bold]{r['definition_name']}[/]  (def {r['definition_id']})"
            if console else f"{r['definition_name']} (def {r['definition_id']})")
    if console:
        console.print(Panel(head, expand=False))
    else:
        print(f"\n=== {head} ===")

    if r["error"]:
        msg = f"  [yellow]⚠ {r['error']}[/]" if console else f"  ! {r['error']}"
        (console.print if console else print)(msg)
        return

    info = (f"  Release {r['release_name']} (id {r['release_id']}) "
            f"— {r['deployment_status']} — {r['release_created'][:16]}")
    (console.print if console else print)(info)
    if r.get("prev_release_id"):
        (console.print if console else print)(
            f"  Prev release {r.get('prev_release_name','')} "
            f"(id {r['prev_release_id']})")
    logs_txt = ", ".join(r["task_logs"]) or "(ninguna task matcheó el patrón)"
    (console.print if console else print)(f"  Logs analizados: {logs_txt}")

    # ── Comparación 1: manifiesto vs apply (último release efectivo) ──
    cs = consistency_summary(r)
    manif_txt = (f"{', '.join(cs['manifest_logs'])} → "
                 f"{cs['objects']} objeto(s)"
                 if cs["manifest_logs"] else "✗ sin task de manifiesto")
    apply_txt = (f"{', '.join(cs['apply_logs'])} → "
                 f"{cs['verdicts']} verdict(s)"
                 + (f" · {cs['result_objects']} objeto(s) resultantes"
                    if cs["result_objects"] else "")
                 if cs["apply_logs"] else "✗ sin task de apply")
    h1 = (f"  Comparación 1 — manifiesto ↔ apply "
          f"(release {r.get('release_name','')}, último efectivo):")
    if console:
        console.print(f"  [bold cyan]{h1.strip()}[/]")
        console.print(f"    manifiesto: {manif_txt}")
        console.print(f"    apply:      {apply_txt}")
        for label, items, style in (
                ("En manifiesto SIN línea en apply",
                 cs["missing_in_apply"], "yellow"),
                ("Aplicado sin aparecer en manifiesto",
                 cs["applied_not_in_manifest"], "cyan")):
            if items:
                console.print(f"    [{style}]► {label}: "
                              f"{', '.join(items)}[/]")
            else:
                console.print(f"    [green]✓ {label}: ninguno[/]")
    else:
        print(h1)
        print(f"    manifiesto: {manif_txt}")
        print(f"    apply:      {apply_txt}")
        print(f"    En manifiesto SIN linea en apply: "
              f"{', '.join(cs['missing_in_apply']) or 'ninguno'}")
        print(f"    Aplicado sin aparecer en manifiesto: "
              f"{', '.join(cs['applied_not_in_manifest']) or 'ninguno'}")

    # Elemento por elemento: manifiesto vs objetos resultantes del apply
    adiff = r.get("applied_diff")
    if adiff is not None:
        sub = ("  Elemento por elemento — manifiesto vs objeto resultante "
               "del apply:")
        if console:
            console.print(f"    [bold]{sub.strip()}[/]")
            def _eline(mark, label, items, style):
                txt = ", ".join(items) if items else "ninguno"
                console.print(f"      [{style}]{mark} {label}: {txt}[/]")
            _eline("+", "en prod sin estar en manifiesto",
                   adiff["added"], "red")
            _eline("−", "en manifiesto sin objeto en resultado",
                   adiff["removed"], "yellow")
            _eline("=", "coincide", adiff["same"], "green")
            if adiff["changed"]:
                console.print("      [yellow]~ difiere (campo manifiesto "
                              "≠ aplicado):[/]")
                for c in adiff["changed"]:
                    console.print(f"        [bold]{c['object']}[/]")
                    for f_ in c["fields"][:6]:
                        console.print(
                            f"          [dim]{f_['path']}: "
                            f"{f_['manifest']} → {f_['apply']}[/]")
                    if len(c["fields"]) > 6:
                        console.print(
                            f"          [dim]…{len(c['fields']) - 6} "
                            f"campo(s) más[/]")
            if adiff["placeholders"]:
                console.print(
                    f"      [dim]({len(adiff['placeholders'])} objeto(s) "
                    f"con placeholders excluidos: "
                    f"{', '.join(adiff['placeholders'])})[/]")
        else:
            print(sub)
            for mark, label, items in (
                    ("+", "en prod sin estar en manifiesto",
                     adiff["added"]),
                    ("-", "en manifiesto sin objeto en resultado",
                     adiff["removed"]),
                    ("=", "coincide", adiff["same"])):
                print(f"      {mark} {label}: "
                      f"{', '.join(items) or 'ninguno'}")
            for c in adiff["changed"]:
                print(f"      ~ {c['object']}:")
                for f_ in c["fields"][:6]:
                    print(f"          {f_['path']}: {f_['manifest']} -> "
                          f"{f_['apply']}")
    elif cs["apply_logs"]:
        (console.print if console else print)(
            "    [dim](el apply no imprimió objetos YAML — comparación "
            "solo por líneas de verdict)[/]" if console else
            "    (el apply no imprimio objetos YAML — comparacion solo "
            "por lineas de verdict)")

    d = r.get("def_release_diff")
    if d and diff_has_changes(d):
        (console.print if console else print)("  Def actual vs snapshot:")
        for label, key in (("tasks añadidas", "tasks_added"),
                           ("tasks eliminadas", "tasks_removed"),
                           ("versión task", "tasks_version_changed"),
                           ("vars añadidas", "vars_added"),
                           ("vars eliminadas", "vars_removed")):
            if d[key]:
                (console.print if console else print)(
                    f"    {label}: {', '.join(map(str, d[key]))}")
        for ic in d["task_inputs_changed"]:
            (console.print if console else print)(
                f"    input '{ic['task']}.{ic['input']}': "
                f"{ic['snapshot']!r} → {ic['current']!r}")

    if r["manifest_objects"] or r["task_logs"]:
        counts = r["apply_counts"]
        verdict_line = ", ".join(
            f"{counts.get(v, 0)} {v}" for v in _APPLY_VERDICTS
            if counts.get(v) or v in ("created", "configured", "unchanged"))
        (console.print if console else print)(
            f"  Manifiesto: {r['manifest_objects']} objeto(s) — apply: "
            f"{verdict_line}")

    rows, other_findings = build_object_rows(r)
    live_ran = bool(r.get("live_diff"))
    if rows:
        if console:
            t = Table(box=box.SIMPLE, expand=False)
            cols = ["Objeto", "NS", "Manif.", "Apply"]
            if live_ran:
                cols.append("Live")
            cols += ["Severidad", "Regla"]
            for col in cols:
                t.add_column(col)
            _LIVE_STYLE = {"✓": "green", "~": "yellow", "✗": "bold red",
                           "?": "dim"}
            for row in rows:
                sev = row["severity"]
                sev_cell = (f"[{SEV_STYLE[sev]}]{sev}[/]"
                            if sev else "[green]OK[/]")
                cells = [row["object"], row["ns"], row["in_manifest"],
                         row["verdict"]]
                if live_ran:
                    lv = row.get("live", "")
                    cells.append(f"[{_LIVE_STYLE.get(lv, 'dim')}]{lv}[/]")
                cells += [sev_cell, row["rules"] or "—"]
                t.add_row(*cells)
            console.print(t)
        else:
            live_h = f"{'LIVE':<5} " if live_ran else ""
            print(f"    {'OBJETO':<44} {'NS':<18} {'MANIF':<5} "
                  f"{'APPLY':<11} {live_h}{'SEV':<8} REGLA")
            for row in rows:
                lv = (f"{row.get('live',''):<5} " if live_ran else "")
                print(f"    {row['object']:<44.44} {row['ns']:<18.18} "
                      f"{row['in_manifest']:<5} {row['verdict']:<11} "
                      f"{lv}{row['severity'] or 'OK':<8} "
                      f"{row['rules'] or '-'}")

    # ── Comparación 2: manifiesto actual vs release previo ────────────
    pdiff = r.get("prev_manifest_diff")
    pname = r.get("prev_release_name", "")
    h2 = (f"  Comparación 2 — manifiesto actual vs release previo "
          f"({pname or '—'}):")
    if pdiff is not None:
        pv = r.get("prev_apply_verdicts", 0)
        sub = (f"prev: {', '.join(r.get('prev_manifest_log_names') or [])}"
               f" → {len(r.get('prev_objects') or {})} objeto(s), "
               f"{pv} verdict(s) apply")
        if console:
            console.print(f"  [bold cyan]{h2.strip()}[/]")
            console.print(f"    [dim]{sub}[/]")
            def _plist(mark, label, items, style):
                txt = ", ".join(items) if items else "ninguno"
                console.print(
                    f"    [{style}]{mark} {label}: {txt}[/]")
            _plist("+", "añadidos", pdiff["added"], "green")
            _plist("−", "eliminados", pdiff["removed"], "red")
            _plist("=", "sin cambio", pdiff["same"], "dim")
            if pdiff["changed"]:
                console.print("    [yellow]~ cambiados:[/]")
                for c in pdiff["changed"]:
                    console.print(f"      [bold]{c['object']}[/]")
                    for l in c["diff"]:
                        console.print(f"        [dim]{l}[/]")
        else:
            print(h2)
            print(f"    {sub}")
            for mark, label in (("+", "anadidos"), ("-", "eliminados"),
                                ("=", "sin cambio")):
                items = pdiff[{ "+": "added", "-": "removed",
                               "=": "same"}[mark]]
                print(f"    {mark} {label}: "
                      f"{', '.join(items) or 'ninguno'}")
            for c in pdiff["changed"]:
                print(f"    ~ {c['object']}:")
                for l in c["diff"]:
                    print(f"        {l}")
    elif pname or r.get("prev_release_error"):
        (console.print if console else print)(
            f"{h2} [dim]sin manifiesto previo "
            f"({r.get('prev_release_error', 'sin docs')}.)[/]"
            if console else
            f"{h2} sin manifiesto previo "
            f"({r.get('prev_release_error', 'sin docs')}).")

    # ── Comparación 3: manifiesto vs estado vivo del cluster ──
    live = r.get("live_diff")
    if live:
        t = live.get("target") or {}
        tgt = (f"{t.get('cluster', '?')} @ {t.get('location', '?')} "
               f"({t.get('project', '?')})" if t.get("resolved")
               else "no resuelto")
        h3 = (f"  Comparación 3 — manifiesto vs cluster vivo "
              f"({tgt}, origen: {t.get('source', '—')}):")
        if console:
            console.print(f"  [bold cyan]{h3.strip()}[/]")
        else:
            print(h3)
        if live.get("error"):
            msg = f"    [yellow]⚠ {live['error']}[/]"
            (console.print if console else print)(
                msg if console else f"    ! {live['error']}")
        else:
            st = live.get("stats", {})
            line = (f"    {st.get('same', 0)} coincide · "
                    f"{st.get('changed', 0)} difiere · "
                    f"{st.get('missing', 0)} ausente · "
                    f"{st.get('error', 0)} sin verificar")
            (console.print if console else print)(line)
            for row in live.get("rows", []):
                if row["state"] == "same":
                    continue
                mark = _LIVE_STATE_MARK.get(row["state"], "?")
                style = {"changed": "yellow", "missing": "red",
                         "error": "dim"}.get(row["state"], "")
                det = f" — {row['detail']}" if row.get("detail") else ""
                if row["state"] == "changed" and row.get("fields"):
                    det = ""
                if console:
                    console.print(f"    [{style}]{mark} {row['object']}"
                                  f"{det}[/]")
                    for f_ in row.get("fields", [])[:6]:
                        console.print(
                            f"        [dim]{f_['path']}: "
                            f"{f_['manifest']} → {f_['apply']}[/]")
                    if len(row.get("fields", [])) > 6:
                        console.print(
                            f"        [dim]…{len(row['fields']) - 6} "
                            f"campo(s) más[/]")
                else:
                    print(f"    {mark} {row['object']}{det}")
                    for f_ in row.get("fields", [])[:6]:
                        print(f"        {f_['path']}: {f_['manifest']} -> "
                              f"{f_['apply']}")

    if other_findings:
        for f in sorted(other_findings,
                        key=lambda x: SEV_ORDER.get(x["severity"], 9)):
            _print_finding(f)
    elif not r["findings"]:
        (console.print if console else print)(
            "  [green]✓ Sin findings[/]" if console else "  ✓ Sin findings")


_SKIP_MARKERS = ("no existe en la definición", "sin deploy efectivo")


def _is_skip(r: Dict) -> bool:
    """Pipeline omitido por causa benigna (sin stage o sin deploy efectivo)."""
    return bool(r.get("error")) and any(m in r["error"] for m in _SKIP_MARKERS)


def print_summary(results: List[Dict], min_sev: str):
    """Tabla resumen con TODOS los pipelines: los analizados primero (por
    severidad) y los omitidos al final marcados con su causa."""
    min_rank = SEV_ORDER[min_sev]
    analyzed = [r for r in results
                if not _is_skip(r)
                and (SEV_ORDER.get(r.get("severity", "NONE"), 9) <= min_rank
                     or r.get("error"))]
    skipped = [r for r in results if _is_skip(r)]
    rows = analyzed + sorted(skipped,
                             key=lambda r: str(r["definition_name"]).lower())
    if console:
        t = Table(title="Resumen — Manifest Drift Audit")
        for col in ("Pipeline", "Release", "Estado", "Objetos", "Configured",
                    "Missing-Ann", "Def-Diff", "Live", "Severidad"):
            t.add_column(col)
        for r in rows:
            d = r.get("def_release_diff") or {}
            estado = (r.get("deployment_status") or
                      (f"[dim]{r['error']}[/]" if r.get("error") else ""))
            sev = r.get("severity", "NONE")
            sev_cell = (f"[{SEV_STYLE.get(sev, '')}]{sev}[/]"
                        if not r.get("error") else "[dim]—[/]")
            t.add_row(
                str(r["definition_name"]),
                str(r.get("release_name", "")) or "—",
                estado,
                str(r["manifest_objects"]),
                str(r["apply_counts"]["configured"]),
                str(_missing_ann_count(r)),
                "Sí" if diff_has_changes(d) else "—",
                _live_summary_cell(r),
                sev_cell,
            )
        console.print(t)
    else:
        for r in rows:
            estado = r.get("deployment_status") or r.get("error", "")
            print(f"{r['definition_name']} | {r.get('release_name','')} | "
                  f"{estado} | sev={r.get('severity','NONE')}")


def _missing_ann_count(r: Dict) -> int:
    return sum(1 for f in r.get("findings", [])
               if f["rule"] == "NOT_MANAGED_BY_APPLY")


def _live_summary_cell(r: Dict) -> str:
    """Resumen compacto del live-diff para la tabla resumen:
    '3~ 1✗' (difiere/ausente), '✓' si todo coincide, '—' si no corrió."""
    live = r.get("live_diff")
    if not live:
        return "—"
    if live.get("error"):
        return "[dim]⚠[/]"
    st = live.get("stats", {})
    parts = []
    if st.get("missing"):
        parts.append(f"[bold red]{st['missing']}✗[/]")
    if st.get("changed"):
        parts.append(f"[yellow]{st['changed']}~[/]")
    if st.get("error"):
        parts.append(f"[dim]{st['error']}?[/]")
    return " ".join(parts) if parts else "[green]✓[/]"


def export_results(results: List[Dict], fmt: str,
                   org: str = "", project: str = "") -> List[Path]:
    out_dir = resolve_outcome_dir()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    paths: List[Path] = []

    def _clean(r: Dict) -> Dict:
        rr = dict(r)
        rr.pop("objects", None)          # canonical YAML ya aplicado a findings
        return rr

    if fmt in ("json", "both", "all"):
        p = out_dir / f"manifest_drift_{ts}.json"
        p.write_text(json.dumps([_clean(r) for r in results],
                                indent=2, ensure_ascii=False, default=str),
                     encoding="utf-8")
        paths.append(p)
    if fmt in ("csv", "both", "all"):
        import csv as _csv
        p = out_dir / f"manifest_drift_{ts}.csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = _csv.writer(f, delimiter=";")
            w.writerow(["DEFINITION_ID", "PIPELINE", "RELEASE_ID", "RELEASE",
                        "DEPLOY_STATUS", "SEVERITY", "RULE", "OBJECT",
                        "DETAIL", "ERROR"])
            for r in results:
                if not r["findings"]:
                    w.writerow([r["definition_id"], r["definition_name"],
                                r.get("release_id"), r.get("release_name"),
                                r.get("deployment_status"),
                                r.get("severity", "NONE"), "", "", "",
                                r.get("error", "")])
                for f_ in r["findings"]:
                    w.writerow([r["definition_id"], r["definition_name"],
                                r.get("release_id"), r.get("release_name"),
                                r.get("deployment_status"),
                                f_["severity"], f_["rule"], f_["object"],
                                f_["detail"], ""])
        paths.append(p)
    if fmt in ("html", "all"):
        p = out_dir / f"manifest_drift_{ts}.html"
        p.write_text(build_html_report(results, org=org, project=project),
                     encoding="utf-8")
        paths.append(p)
    return paths


# ═══════════════════════════════════════════════════════════════════════════════
# HTML REPORT
# ═══════════════════════════════════════════════════════════════════════════════

_SEV_CSS = {"CRITICAL": "#7f1d1d", "HIGH": "#b91c1c", "MEDIUM": "#b45309",
            "LOW": "#1d4ed8", "INFO": "#6b7280", "NONE": "#15803d"}


def _esc(s) -> str:
    return _html.escape(str(s if s is not None else ""))


def _live_summary_html(r: Dict) -> str:
    """Versión HTML de _live_summary_cell."""
    live = r.get("live_diff")
    if not live:
        return "—"
    if live.get("error"):
        return f"<span class='warn' title='{_esc(live['error'])}'>⚠</span>"
    st = live.get("stats", {})
    parts = []
    if st.get("missing"):
        parts.append(f"<span style='color:#b91c1c;font-weight:700'>"
                     f"{st['missing']}✗</span>")
    if st.get("changed"):
        parts.append(f"<span class='warn'>{st['changed']}~</span>")
    if st.get("error"):
        parts.append(f"<span class='small'>{st['error']}?</span>")
    return " ".join(parts) if parts else "<span class='ok'>✓</span>"


def _azdo_urls(org: str, project: str, r: Dict) -> Dict[str, str]:
    """URLs web de Azure DevOps para la definición y el release."""
    if not org or not project:
        return {}
    base = f"https://dev.azure.com/{org}/{project}"
    out = {"definition":
           f"{base}/_release?view=mine&definitionId={r['definition_id']}"}
    if r.get("release_id"):
        out["release"] = (f"{base}/_releaseProgress?"
                          f"_a=release-pipeline-progress"
                          f"&releaseId={r['release_id']}")
    return out


def build_html_report(results: List[Dict],
                      org: str = "", project: str = "") -> str:
    """Reporte HTML autocontenido: resumen + detalle por pipeline con la
    tabla objeto×verdict×severidad (análisis principal de las 3 tasks)."""
    e = _esc
    analyzed = [r for r in results if not _is_skip(r)]
    skipped = [r for r in results if _is_skip(r)]

    sev_counts: Dict[str, int] = {}
    for r in analyzed:
        sev = r.get("severity", "NONE")
        sev_counts[sev] = sev_counts.get(sev, 0) + 1

    parts = ["""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<title>Release Manifest Drift — Auditoría</title>
<style>
body{font-family:'Segoe UI',system-ui,sans-serif;margin:24px;background:#f8fafc;color:#1f2937}
h1{font-size:22px} h2{font-size:16px;margin:28px 0 6px}
table{border-collapse:collapse;width:100%;background:#fff;margin:8px 0}
th,td{border:1px solid #e5e7eb;padding:6px 10px;text-align:left;
     font-size:12.5px;vertical-align:top}
th{background:#1e3a5f;color:#fff;white-space:nowrap}
tr:nth-child(even){background:#f9fafb}
.badge{display:inline-block;padding:1px 8px;border-radius:10px;color:#fff;
       font-size:11px;font-weight:600;white-space:nowrap}
.pipe{border:1px solid #d1d5db;border-radius:8px;padding:14px 18px;
      margin:14px 0;background:#fff}
.meta{color:#4b5563;font-size:12.5px;line-height:1.7}
.small{font-size:11.5px;color:#6b7280}
.ok{color:#15803d;font-weight:600}
.warn{color:#b45309}
.kpi{display:inline-block;margin-right:18px}
code{background:#f3f4f6;padding:1px 4px;border-radius:3px;font-size:11.5px}
</style></head><body>"""]

    worst_order = {s: SEV_ORDER.get(s, 9) for s in sev_counts}
    sev_line = " · ".join(
        f'<span class="badge" style="background:{_SEV_CSS[s]}">{s}: '
        f'{sev_counts[s]}</span>'
        for s in sorted(sev_counts, key=lambda s: worst_order[s]))
    parts.append(
        f"<h1>🌪️ Release Manifest Drift — Auditoría</h1>"
        f"<div class='meta'>Generado: {e(datetime.now().strftime('%Y-%m-%d %H:%M'))} · "
        f"Pipelines analizados: <b>{len(analyzed)}</b> · Omitidos (sin stage/deploy): "
        f"<b>{len(skipped)}</b></div>"
        f"<div style='margin:10px 0'>{sev_line or '<span class=ok>Sin severidades</span>'}</div>")

    # ── Tabla resumen ────────────────────────────────────────────────
    parts.append("<h2>Resumen por pipeline</h2><table><tr>"
                 "<th>Pipeline</th><th>Release</th><th>Estado</th>"
                 "<th>Objetos</th><th>Apply</th><th>Def-Diff</th>"
                 "<th>Live</th><th>Severidad</th><th>Findings</th></tr>")
    for r in sorted(analyzed, key=lambda x: SEV_ORDER.get(
            x.get("severity", "NONE"), 9)):
        counts = r.get("apply_counts", {})
        apply_txt = ", ".join(f"{counts.get(v, 0)} {v}" for v in _APPLY_VERDICTS
                              if counts.get(v)) or "—"
        d = r.get("def_release_diff") or {}
        sev = r.get("severity", "NONE")
        badge = (f'<span class="badge" style="background:{_SEV_CSS[sev]}">{sev}</span>'
                 if sev != "NONE" else '<span class="ok">OK</span>')
        findings_n = len(r.get("findings", []))
        err = e(r.get("error", ""))
        urls = _azdo_urls(org, project, r)
        azdo_link = (f' <a href="{e(urls["definition"])}" target="_blank" '
                     f'title="Abrir definición en Azure DevOps">↗</a>'
                     if urls.get("definition") else "")
        rel_html = e(r.get("release_name", ""))
        if urls.get("release"):
            rel_html = (f'<a href="{e(urls["release"])}" target="_blank" '
                        f'title="Abrir release en Azure DevOps">'
                        f'{rel_html}</a>')
        parts.append(
            f"<tr><td><b><a href='#def-{e(r['definition_id'])}'>"
            f"{e(r['definition_name'])}</a></b>{azdo_link}<br>"
            f"<span class='small'>def {e(r['definition_id'])}</span></td>"
            f"<td>{rel_html}<br><span class='small'>"
            f"id {e(r.get('release_id', ''))} · "
            f"{e(str(r.get('release_created', ''))[:16])}</span></td>"
            f"<td>{e(r.get('deployment_status', ''))}{' — ' + err if err else ''}</td>"
            f"<td>{e(r.get('manifest_objects', 0))}</td>"
            f"<td>{e(apply_txt)}</td>"
            f"<td>{'Sí' if diff_has_changes(d) else '—'}</td>"
            f"<td>{_live_summary_html(r)}</td>"
            f"<td>{badge}</td><td>{findings_n}</td></tr>")
    parts.append("</table>")

    # ── Detalle por pipeline ─────────────────────────────────────────
    parts.append("<h2>Detalle por pipeline</h2>")
    for r in sorted(analyzed, key=lambda x: SEV_ORDER.get(
            x.get("severity", "NONE"), 9)):
        sev = r.get("severity", "NONE")
        badge = (f'<span class="badge" style="background:{_SEV_CSS[sev]}">{sev}</span>'
                 if sev != "NONE" else '<span class="ok">OK</span>')
        urls = _azdo_urls(org, project, r)
        name_html = e(r["definition_name"])
        if urls.get("definition"):
            name_html = (f'<a href="{e(urls["definition"])}" '
                         f'target="_blank">{name_html}</a>')
        rel_txt = e(r.get("release_name", ""))
        if urls.get("release"):
            rel_txt = (f'<a href="{e(urls["release"])}" target="_blank">'
                       f'{rel_txt}</a>')
        parts.append(
            f"<div class='pipe' id='def-{e(r['definition_id'])}'>"
            f"<b>{name_html}</b> {badge} "
            f"<div class='meta'>Release <code>{rel_txt}</code> "
            f"(id {e(r.get('release_id',''))}) — {e(r.get('deployment_status',''))} — "
            f"{e(str(r.get('release_created',''))[:16])}"
            + (f" · Prev <code>{e(r.get('prev_release_name',''))}</code> "
               f"(id {e(r.get('prev_release_id',''))})"
               if r.get("prev_release_id") else "")
            + (f"<br><span class='warn'>⚠ {e(r['error'])}</span>"
               if r.get("error") else "")
            + f"<br>Logs: <span class='small'>{e(', '.join(r.get('task_logs') or []) or '(ninguno)')}</span>"
              "</div>")

        # ── Comparación 1: manifiesto ↔ apply ────────────────────────
        cs = consistency_summary(r)
        manif_txt = (f"{e(', '.join(cs['manifest_logs']))} → "
                     f"{e(cs['objects'])} objeto(s)"
                     if cs["manifest_logs"]
                     else "✗ sin task de manifiesto")
        apply_txt = (f"{e(', '.join(cs['apply_logs']))} → "
                     f"{e(cs['verdicts'])} verdict(s)"
                     + (f" · {e(cs['result_objects'])} objeto(s) resultantes"
                        if cs["result_objects"] else "")
                     if cs["apply_logs"] else "✗ sin task de apply")
        miss = (f"<span class='warn'>{e(', '.join(cs['missing_in_apply']))}</span>"
                if cs["missing_in_apply"] else '<span class="ok">ninguno</span>')
        extra = (f"<span class='warn'>{e(', '.join(cs['applied_not_in_manifest']))}</span>"
                 if cs["applied_not_in_manifest"]
                 else '<span class="ok">ninguno</span>')
        comp1 = (
            "<div class='meta'><b>Comparación 1 — manifiesto ↔ apply "
            f"(release {e(r.get('release_name',''))}):</b><br>"
            f"&nbsp;&nbsp;manifiesto: {manif_txt}<br>"
            f"&nbsp;&nbsp;apply: {apply_txt}<br>"
            f"&nbsp;&nbsp;► En manifiesto SIN línea en apply: {miss}<br>"
            f"&nbsp;&nbsp;► Aplicado sin aparecer en manifiesto: {extra}")
        adiff = r.get("applied_diff")
        if adiff is not None:
            comp1 += ("<br>&nbsp;&nbsp;<b>Elemento por elemento — "
                      "manifiesto vs objeto resultante del apply:</b>")
            for mark, label, items, cls in (
                    ("+", "en prod sin estar en manifiesto",
                     adiff["added"], "warn"),
                    ("−", "en manifiesto sin objeto en resultado",
                     adiff["removed"], "warn"),
                    ("=", "coincide", adiff["same"], "ok")):
                txt = e(", ".join(items)) if items else "ninguno"
                comp1 += (f"<br>&nbsp;&nbsp;&nbsp;&nbsp;<span class='{cls}'>"
                          f"{mark} {label}: {txt}</span>")
            for c in adiff["changed"]:
                diff_pre = "\n".join(
                    f"{f_['path']}: {f_['manifest']} → {f_['apply']}"
                    for f_ in c["fields"])
                comp1 += (
                    f"<br>&nbsp;&nbsp;&nbsp;&nbsp;<details><summary>"
                    f"<code>{e(c['object'])}</code> difiere</summary>"
                    f"<pre class='small'>{e(diff_pre)}</pre></details>")
            if adiff["placeholders"]:
                comp1 += (
                    f"<br>&nbsp;&nbsp;&nbsp;&nbsp;<span class='small'>"
                    f"({len(adiff['placeholders'])} objeto(s) con "
                    f"placeholders excluidos: "
                    f"{e(', '.join(adiff['placeholders']))})</span>")
        elif cs["apply_logs"]:
            comp1 += ("<br>&nbsp;&nbsp;<span class='small'>(el apply no "
                      "imprimió objetos YAML — comparación solo por "
                      "líneas de verdict)</span>")
        comp1 += "</div>"
        parts.append(comp1)

        d = r.get("def_release_diff")
        if d and diff_has_changes(d):
            parts.append("<div class='meta'><b>Def actual vs snapshot:</b> ")
            for label, key in (("tasks añadidas", "tasks_added"),
                               ("tasks eliminadas", "tasks_removed"),
                               ("versión task", "tasks_version_changed"),
                               ("vars añadidas", "vars_added"),
                               ("vars eliminadas", "vars_removed")):
                if d.get(key):
                    parts.append(
                        f"<br>&nbsp;&nbsp;{e(label)}: "
                        f"{e(', '.join(map(str, d[key])))}")
            for ic in d.get("task_inputs_changed", []):
                parts.append(
                    f"<br>&nbsp;&nbsp;input <code>{e(ic['task'])}.{e(ic['input'])}"
                    f"</code>: <code>{e(ic['snapshot'])}</code> → "
                    f"<code>{e(ic['current'])}</code>")
            parts.append("</div>")

        rows, other = build_object_rows(r)
        live_ran = bool(r.get("live_diff"))
        if rows:
            _LIVE_HTML = {
                "✓": "<span class='ok'>✓</span>",
                "~": "<span class='warn'>~</span>",
                "✗": "<span style='color:#b91c1c;font-weight:700'>✗</span>",
                "?": "<span class='small'>?</span>",
            }
            live_th = "<th>Live</th>" if live_ran else ""
            parts.append(f"<table><tr><th>Objeto</th><th>Namespace</th>"
                         f"<th>Manifiesto</th><th>Apply</th>{live_th}"
                         f"<th>Severidad</th><th>Regla</th></tr>")
            for row in rows:
                sev_r = row["severity"]
                cell = (f'<span class="badge" style="background:{_SEV_CSS[sev_r]}">'
                        f"{sev_r}</span>" if sev_r
                        else '<span class="ok">OK</span>')
                live_td = (f"<td>{_LIVE_HTML.get(row.get('live',''), '—')}</td>"
                           if live_ran else "")
                parts.append(
                    f"<tr><td>{e(row['object'])}</td><td>{e(row['ns'])}</td>"
                    f"<td>{e(row['in_manifest'])}</td><td>{e(row['verdict'])}</td>"
                    f"{live_td}<td>{cell}</td>"
                    f"<td>{e(row['rules'] or '—')}</td></tr>")
            parts.append("</table>")

        # ── Comparación 2: manifiesto actual vs release previo ────────
        pdiff = r.get("prev_manifest_diff")
        if pdiff is not None or r.get("prev_release_name") \
                or r.get("prev_release_error"):
            parts.append(
                "<div class='meta'><b>Comparación 2 — manifiesto actual vs "
                f"release previo ({e(r.get('prev_release_name') or '—')}):</b>")
            if pdiff is not None:
                prev_logs = ", ".join(r.get("prev_manifest_log_names") or [])
                parts.append(
                    f"<br>&nbsp;&nbsp;<span class='small'>prev: "
                    f"{e(prev_logs)} → {len(r.get('prev_objects') or {})} "
                    f"objeto(s), {e(r.get('prev_apply_verdicts', 0))} "
                    f"verdict(s) apply</span>")
                for mark, label, items, cls in (
                        ("+", "añadidos", pdiff["added"], "ok"),
                        ("−", "eliminados", pdiff["removed"], "warn"),
                        ("=", "sin cambio", pdiff["same"], "small")):
                    txt = (e(", ".join(items)) if items else "ninguno")
                    parts.append(
                        f"<br>&nbsp;&nbsp;<span class='{cls}'>"
                        f"{mark} {label}: {txt}</span>")
                if pdiff["changed"]:
                    parts.append("<br>&nbsp;&nbsp;<span class='warn'>"
                                 "~ cambiados:</span>")
                    for c in pdiff["changed"]:
                        diff_pre = "\n".join(c["diff"])
                        parts.append(
                            f"<details><summary><code>{e(c['object'])}</code>"
                            f"</summary><pre class='small'>"
                            f"{e(diff_pre)}</pre></details>")
            else:
                parts.append(
                    f"<br>&nbsp;&nbsp;<span class='small'>sin manifiesto "
                    f"previo ({e(r.get('prev_release_error', 'sin docs'))})"
                    f"</span>")
            parts.append("</div>")

        # ── Comparación 3: manifiesto vs cluster vivo ────────────────
        live = r.get("live_diff")
        if live:
            t = live.get("target") or {}
            tgt = (f"{e(t.get('cluster', '?'))} @ {e(t.get('location', '?'))} "
                   f"({e(t.get('project', '?'))})" if t.get("resolved")
                   else "no resuelto")
            parts.append(
                "<div class='meta'><b>Comparación 3 — manifiesto vs "
                f"cluster vivo:</b> <code>{tgt}</code> "
                f"<span class='small'>(origen: {e(t.get('source', '—'))})"
                f"</span>")
            if live.get("error"):
                parts.append(f"<br>&nbsp;&nbsp;<span class='warn'>⚠ "
                             f"{e(live['error'])}</span>")
            else:
                st = live.get("stats", {})
                parts.append(
                    f"<br>&nbsp;&nbsp;{e(st.get('same', 0))} coincide · "
                    f"{e(st.get('changed', 0))} difiere · "
                    f"{e(st.get('missing', 0))} ausente · "
                    f"{e(st.get('error', 0))} sin verificar")
                for row in live.get("rows", []):
                    if row["state"] == "same":
                        continue
                    mark = _LIVE_STATE_MARK.get(row["state"], "?")
                    cls = {"changed": "warn", "missing": "warn"}.get(
                        row["state"], "small")
                    det = (f" — {e(row['detail'])}" if row.get("detail")
                           and row["state"] != "changed" else "")
                    if row["state"] == "changed" and row.get("fields"):
                        diff_pre = "\n".join(
                            f"{f_['path']}: {f_['manifest']} → {f_['apply']}"
                            for f_ in row["fields"])
                        parts.append(
                            f"<br>&nbsp;&nbsp;<details><summary>"
                            f"<span class='{cls}'>{mark} "
                            f"<code>{e(row['object'])}</code> difiere"
                            f"</span></summary><pre class='small'>"
                            f"{e(diff_pre)}</pre></details>")
                    else:
                        parts.append(
                            f"<br>&nbsp;&nbsp;<span class='{cls}'>"
                            f"{mark} <code>{e(row['object'])}</code>"
                            f"{det}</span>")
            parts.append("</div>")

        if other:
            parts.append("<table><tr><th>Severidad</th><th>Regla</th>"
                         "<th>Objeto</th><th>Detalle</th></tr>")
            for f in sorted(other,
                            key=lambda x: SEV_ORDER.get(x["severity"], 9)):
                parts.append(
                    f"<tr><td><span class='badge' style='background:"
                    f"{_SEV_CSS.get(f['severity'],'#6b7280')}'>"
                    f"{e(f['severity'])}</span></td><td>{e(f['rule'])}</td>"
                    f"<td>{e(f['object'])}</td><td>{e(f['detail'])}</td></tr>")
            parts.append("</table>")
        elif not rows and not r["findings"]:
            parts.append("<div class='ok'>✓ Sin findings</div>")
        parts.append("</div>")

    if skipped:
        parts.append(
            f"<h2>Omitidos ({len(skipped)})</h2><div class='small'>"
            + ", ".join(e(r["definition_name"]) for r in skipped)
            + "</div>")

    parts.append("</body></html>")
    return "".join(parts)


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def main() -> int:
    args = get_args()
    org, project, pat = get_azdo_params(args)
    client = AzdoClient(org, project, pat)

    try:
        pattern = re.compile(args.task_patterns, re.IGNORECASE)
    except re.error as e:
        print(f"ERROR: --task-patterns inválido: {e}")
        return 1

    if console:
        console.print(f"[bold cyan]Auditoría Manifest Drift[/] — {org}/{project} "
                      f"— stage '{args.stage_name}'"
                      + (" — prev-release ON" if args.prev_release else "")
                      + (" — live-diff ON" if args.live_diff else ""))

    numeric = selector_all_numeric(args.definition_ids)
    if numeric:
        # Selector son solo IDs → GET directo por ID, sin descargar el
        # listado completo (proyectos con +2000 definitions).
        defs = []
        for tid in numeric:
            d = fetch_definition_by_id(client, tid)
            if d:
                defs.append(d)
            else:
                (console.print if console else print)(
                    f"  [yellow]definition {tid} no encontrada en AzDO[/]")
        selected = defs
    else:
        defs = list_release_definitions(client, args.debug)
        selected = select_definitions(defs, args.definition_ids)
    for tid in missing_numeric_tokens(args.definition_ids, defs):
        d = fetch_definition_by_id(client, tid)
        if d:
            selected.append(d)
            if console:
                console.print(
                    f"  [dim]definition {tid} recuperada por GET directo[/]")
        else:
            (console.print if console else print)(
                f"  [yellow]definition {tid} no encontrada en AzDO[/]")
    if not selected:
        (console.print if console else print)(
            f"Sin definitions que matcheen '{args.definition_ids}'.")
        return 1
    if console:
        console.print(f"[dim]{len(selected)} pipeline(s) a analizar[/]")

    results: List[Dict] = []
    skipped: List[Dict] = []
    max_w = max(1, args.threads)
    with ThreadPoolExecutor(max_workers=max_w) as ex:
        futs = {ex.submit(analyze_definition, client, d, args,
                          args.task_patterns): d for d in selected}
        for fut in as_completed(futs):
            r = fut.result()
            results.append(r)
            if not args.show_skipped and _is_skip(r):
                skipped.append(r)
            else:
                print_result(r)

    if skipped:
        no_stage = sum(1 for r in skipped
                       if "no existe" in r["error"])
        no_deploy = len(skipped) - no_stage
        (console.print if console else print)(
            f"Omitidos: {len(skipped)} pipeline(s) — {no_stage} sin stage "
            f"'{args.stage_name}' · {no_deploy} sin deploy efectivo "
            f"(--show-skipped para detalle)")

    results.sort(key=lambda r: SEV_ORDER.get(r.get("severity", "NONE"), 9))
    print_summary(results, args.severity)

    # ── Salida por defecto: JSON + HTML en outcome/ ──
    try:
        from azdo_default_export import write_default_reports
        write_default_reports(
            "release_manifest_drift", globals().get("__version__", "1.0.0"), results,
            organization=args.org, project=args.project,
            title="Release Manifest Drift")
    except Exception:
        pass

    if args.output:
        paths = export_results(results, args.output, org, project)
        for p in paths:
            (console.print if console else print)(f"Exportado: {p}")

    worst = min((SEV_ORDER.get(r.get("severity", "NONE"), 9) for r in results),
                default=9)
    return 2 if worst <= SEV_ORDER["HIGH"] else 0


if __name__ == "__main__":
    sys.exit(main())
