#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GKE Shift-Left Enrichment (opt-in para GCP Monitor — opción 1)

Agrega a gcp_monitor las capacidades del dashboard Shift-Left:
- Severidad por pod (CrashLoopBackOff/OOMKilled/ImagePullBackOff...) y
  health score por cluster.
- Eficiencia CPU/memoria vs requests (kubectl top pods + spec.requests).
- Eventos Warning de Kubernetes por cluster.
- Errores de Cloud Logging (k8s_container, severity>=ERROR) por proyecto.
- Recomendaciones mapeadas al catálogo de observabilidad.

Reutiliza la lógica pura de shift-left/shiftleft_dashboard_builder.py
(cargada por ruta: el folder lleva guion y no es un módulo importable) y el
kubeconfig aislado de utils.py (gke_kube_env / gke_context_name /
ensure_gke_cluster_credentials).

API:
    enrich_project_shiftleft(project_id, clusters, namespace=None,
                             hours=6, debug=False, logger=None) -> dict
"""

__version__ = "1.0.0"

import importlib.util
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

# Reutilizar los helpers puros del builder shift-left (fuente única).
_SL_DIR = Path(__file__).resolve().parent.parent / "shift-left"
_BUILDER_PATH = _SL_DIR / "shiftleft_dashboard_builder.py"
CATALOG_PATH = _SL_DIR / "observability_catalog.json"


def _load_builder():
    try:
        spec = importlib.util.spec_from_file_location(
            "shiftleft_dashboard_builder", str(_BUILDER_PATH))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


_builder = _load_builder()
SHIFTLEFT_ENRICHMENT_AVAILABLE = _builder is not None

# Helpers de kubeconfig/contexto del toolbox (utils.py en scm/).
try:
    from utils import (
        gke_kube_env, gke_context_name, ensure_gke_cluster_credentials)
except ImportError:
    import os as _os
    import sys as _sys
    _scm = Path(__file__).resolve().parents[2]
    if str(_scm) not in _sys.path:
        _sys.path.insert(0, str(_scm))
    try:
        from utils import (
            gke_kube_env, gke_context_name, ensure_gke_cluster_credentials)
    except ImportError:
        def gke_kube_env(cluster_name, project_id=""):
            env = _os.environ.copy()
            key = f"{project_id}-{cluster_name}" if project_id else cluster_name
            env["KUBECONFIG"] = str(Path.home() / ".kube" / f"{key}.yaml")
            return env

        def gke_context_name(project_id, location, cluster_name):
            return f"gke_{project_id}_{location}_{cluster_name}"

        def ensure_gke_cluster_credentials(project_id, cluster_name, location,
                                           timeout=60, debug=False, logger=None):
            flag = "--zone" if location.count("-") == 2 else "--region"
            try:
                result = subprocess.run(
                    f"gcloud container clusters get-credentials {cluster_name} "
                    f"--project={project_id} {flag}={location} --quiet",
                    shell=True, capture_output=True, text=True, timeout=timeout,
                    env=gke_kube_env(cluster_name, project_id))
                return result.returncode == 0
            except Exception:
                return False


def load_shiftleft_catalog(catalog_path: Optional[Path] = None,
                           namespace: Optional[str] = None) -> List[Dict]:
    """Carga el catálogo de observabilidad (fuente única en gcp/shift-left/)."""
    path = Path(catalog_path) if catalog_path else CATALOG_PATH
    if _builder is not None:
        return _builder.load_catalog(path, namespace or "wms")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _kubectl_json(context: str, kube_env: dict, args_list: List[str],
                  timeout: int = 60, logger=None) -> Optional[Any]:
    """kubectl <args> -o json con kubeconfig aislado; None/{} si falla."""
    cmd = ["kubectl", f"--context={context}"] + args_list + ["-o", "json"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=timeout, env=kube_env)
        if result.returncode != 0:
            if logger:
                logger.warning(f"kubectl falló ({result.returncode}): "
                               f"{(result.stderr or '').strip()[:150]}")
            return None
        return json.loads(result.stdout or "{}")
    except Exception as e:
        if logger:
            logger.warning(f"Error kubectl {args_list[:2]}: {e}")
        return None


def _kubectl_top_pods(context: str, kube_env: dict, namespace: Optional[str],
                      timeout: int = 45, logger=None) -> str:
    args = ["top", "pods", "--containers", "--no-headers"]
    if namespace:
        args[2:2] = ["-n", namespace]  # top pods -n <ns> --containers
    try:
        result = subprocess.run(
            ["kubectl", f"--context={context}"] + args,
            capture_output=True, text=True, timeout=timeout, env=kube_env)
        return result.stdout if result.returncode == 0 else ""
    except Exception as e:
        if logger:
            logger.warning(f"kubectl top pods falló: {e}")
        return ""


def collect_pod_health(project_id: str, cluster_name: str, location: str,
                       namespace: Optional[str] = None,
                       timeout: int = 60, logger=None) -> Optional[Dict[str, Any]]:
    """Salud por pod de un cluster: severidad, restarts y eficiencia
    CPU/memoria vs requests (misma lógica que el dashboard shift-left)."""
    if _builder is None:
        return None
    kube_env = gke_kube_env(cluster_name, project_id)
    context = gke_context_name(project_id, location, cluster_name)
    ns_args = ["-n", namespace] if namespace else ["--all-namespaces"]

    pods_doc = _kubectl_json(context, kube_env, ["get", "pods"] + ns_args,
                             timeout=timeout, logger=logger)
    if pods_doc is None:
        return None
    pods = pods_doc.get("items", [])

    top_text = _kubectl_top_pods(context, kube_env, namespace, logger=logger)
    top = _builder.parse_top_text(top_text)

    analysis = _builder.analyze_environment(pods, [], [], [], top,
                                            project=project_id)
    analysis["cluster"] = cluster_name
    return analysis


def collect_cluster_events(project_id: str, cluster_name: str, location: str,
                           namespace: Optional[str] = None,
                           timeout: int = 60, logger=None) -> List[Dict[str, str]]:
    """Eventos Warning del cluster (misma extracción que el dashboard)."""
    kube_env = gke_kube_env(cluster_name, project_id)
    context = gke_context_name(project_id, location, cluster_name)
    ns_args = ["-n", namespace] if namespace else ["--all-namespaces"]
    doc = _kubectl_json(context, kube_env,
                        ["get", "events"] + ns_args +
                        ["--sort-by=.lastTimestamp"],
                        timeout=timeout, logger=logger)
    events = (doc or {}).get("items", [])
    warnings = []
    for event in events[-150:]:
        event_type = event.get("type", "")
        reason = event.get("reason", "")
        if event_type == "Warning" or reason in {
                "Failed", "BackOff", "Unhealthy", "FailedMount",
                "FailedScheduling"}:
            warnings.append({
                "reason": reason,
                "message": (event.get("message", "") or "")[:350],
                "object": (event.get("involvedObject", {}) or {}).get("name", ""),
            })
    return warnings[-30:]


def collect_error_logs(project_id: str, namespace: Optional[str] = None,
                       hours: int = 6, limit: int = 100,
                       timeout: int = 120, logger=None) -> List[Dict[str, Any]]:
    """Errores de Cloud Logging (k8s_container, severity>=ERROR)."""
    log_filter = 'resource.type="k8s_container" AND severity>=ERROR'
    if namespace:
        log_filter += (f' AND resource.labels.namespace_name="{namespace}"')
    cmd = ["gcloud", "logging", "read", log_filter,
           f"--project={project_id}", f"--freshness={hours}h",
           f"--limit={limit}", "--format=json"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=timeout)
        if result.returncode != 0:
            if logger:
                logger.warning(f"gcloud logging read falló "
                               f"({result.returncode}): "
                               f"{(result.stderr or '').strip()[:150]}")
            return []
        data = json.loads(result.stdout or "[]")
        return data if isinstance(data, list) else []
    except Exception as e:
        if logger:
            logger.warning(f"Error leyendo Cloud Logging: {e}")
        return []


def _env_analysis(pods, deployments, events, error_logs, top):
    """Atajo al analyze_environment del builder."""
    return _builder.analyze_environment(pods, deployments, events,
                                        error_logs, top)


def enrich_project_shiftleft(project_id: str, clusters: List[Dict[str, Any]],
                             namespace: Optional[str] = None,
                             hours: int = 6, limit: int = 100,
                             debug: bool = False, logger=None,
                             max_workers: int = 4) -> Dict[str, Any]:
    """Enriquecimiento shift-left de un proyecto.

    clusters: lista de dicts con 'name' y 'location' (de get_gke_clusters).
    Retorna dict con salud por cluster, eventos, errores y recomendaciones.
    """
    result: Dict[str, Any] = {
        "enabled": True,
        "namespace": namespace,
        "hours": hours,
        "clusters": {},
        "error_logs": [],
        "recommendations": [],
    }
    if _builder is None:
        result["error"] = "shiftleft_dashboard_builder no disponible"
        return result

    # Errores de Cloud Logging: una sola consulta por proyecto.
    error_logs = collect_error_logs(project_id, namespace, hours, limit,
                                    logger=logger)
    result["error_logs"] = error_logs

    analyses: Dict[str, Dict[str, Any]] = {}

    def _enrich_cluster(cluster: Dict[str, Any]):
        cname = cluster.get("name", "UNKNOWN")
        location = cluster.get("location", "")
        if not location:
            return cname, None, []
        ensure_gke_cluster_credentials(project_id, cname, location,
                                       debug=debug, logger=logger)
        pods_doc = _kubectl_json(
            gke_context_name(project_id, location, cname),
            gke_kube_env(cname, project_id),
            ["get", "pods"] + (["-n", namespace] if namespace
                               else ["--all-namespaces"]),
            logger=logger)
        if pods_doc is None:
            return cname, None, []
        pods = pods_doc.get("items", [])
        top_text = _kubectl_top_pods(
            gke_context_name(project_id, location, cname),
            gke_kube_env(cname, project_id), namespace, logger=logger)
        top = _builder.parse_top_text(top_text)
        events = collect_cluster_events(project_id, cname, location,
                                        namespace, logger=logger)
        # Errores de logging filtrados por cluster para el corpus.
        cluster_logs = [
            e for e in error_logs
            if ((e.get("resource") or {}).get("labels") or {})
            .get("cluster_name") == cname
        ]
        analysis = _env_analysis(pods, [], events, cluster_logs, top)
        analysis["cluster"] = cname
        analysis["location"] = location
        return cname, analysis, events

    valid = [c for c in (clusters or []) if c.get("name")]
    if valid:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(valid))) as ex:
            futures = {ex.submit(_enrich_cluster, c): c for c in valid}
            for fut in as_completed(futures):
                try:
                    cname, analysis, events = fut.result()
                    if analysis:
                        analyses[cname] = analysis
                        result["clusters"][cname] = {
                            "location": analysis["location"],
                            "pod_health": analysis,
                            "events": events,
                        }
                except Exception as e:
                    cname = futures[fut].get("name", "UNKNOWN")
                    if logger:
                        logger.warning(
                            f"Shift-left: error enriqueciendo {cname} "
                            f"en {project_id}: {e}")

    # Recomendaciones del catálogo (reusa recommended_checks del builder).
    try:
        catalog = load_shiftleft_catalog(namespace=namespace)
        if analyses or error_logs:
            pseudo = dict(analyses)
            if error_logs and not pseudo:
                pseudo["_logs"] = _env_analysis([], [], [], error_logs, {})
            result["recommendations"] = _builder.recommended_checks(
                pseudo, catalog)
    except Exception as e:
        if logger:
            logger.warning(f"Shift-left: error generando recomendaciones: {e}")

    return result
