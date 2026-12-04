#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unit Tests — Shift-Left (opción 26) y enriquecimiento --shift-left de
gcp_monitor (opción 1).

Cubre:
- shiftleft_dashboard_builder: parseo de métricas (cpu_m/mem_mib), severidad,
  health score, eficiencia vs requests, catálogo y recomendaciones.
- gcp_shift_left_dashboard: mapeo proyecto->ambiente y validación de sistema.
- gke_shiftleft_enrichment: disponibilidad y forma del resultado (subprocess
  mockeado).
- gcp_monitor: flags --shift-left/--shift-left-hours/--namespace.
"""

import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent  # devsecops-toolbox/
_SCM = _PROJECT_ROOT / "scm"
for _p in (str(_PROJECT_ROOT), str(_SCM)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _load(name, path):
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
        return mod
    except SystemExit:
        return None
    except Exception:
        return None


builder = _load("shiftleft_dashboard_builder",
                _SCM / "gcp" / "shift-left" / "shiftleft_dashboard_builder.py")
orchestrator = _load("gcp_shift_left_dashboard",
                     _SCM / "gcp" / "shift-left" / "gcp_shift_left_dashboard.py")
enrichment = _load("gke_shiftleft_enrichment",
                   _SCM / "gcp" / "monitoring" / "gke_shiftleft_enrichment.py")
gcp_monitor = _load("gcp_monitor",
                    _SCM / "gcp" / "monitoring" / "gcp_monitor.py")

requires_builder = pytest.mark.skipif(builder is None,
                                     reason="builder shift-left no disponible")
requires_orch = pytest.mark.skipif(orchestrator is None,
                                   reason="orquestador shift-left no disponible")
requires_enr = pytest.mark.skipif(enrichment is None,
                                  reason="enrichment no disponible")
requires_monitor = pytest.mark.skipif(gcp_monitor is None,
                                      reason="gcp_monitor no disponible")

CATALOG_PATH = _SCM / "gcp" / "shift-left" / "observability_catalog.json"


def _pod(name, phase="Running", restarts=0, reason=None,
         cpu="500m", mem="256Mi"):
    return {
        "metadata": {"name": name, "namespace": "wms"},
        "spec": {"containers": [{"resources": {"requests":
                                               {"cpu": cpu, "memory": mem}}}]},
        "status": {
            "phase": phase,
            "containerStatuses": [{
                "restartCount": restarts,
                "state": {"waiting": {"reason": reason}} if reason else {},
            }],
        },
    }


# ═══════════════════════════════════════════════════════════════════════════════
# Builder: conversión de métricas
# ═══════════════════════════════════════════════════════════════════════════════

@requires_builder
class TestMetricParsing:
    def test_cpu_millicores(self):
        assert builder.cpu_m("250m") == 250.0
        assert builder.cpu_m("2") == 2000.0
        assert builder.cpu_m(None) == 0.0
        assert builder.cpu_m("abc") == 0.0

    def test_memory_mib(self):
        assert builder.mem_mib("256Mi") == 256.0
        assert builder.mem_mib("1Gi") == 1024.0
        assert builder.mem_mib("1024Ki") == 1.0
        assert builder.mem_mib(None) == 0.0

    def test_parse_top_text(self):
        text = "pod-a c1 50m 128Mi\npod-a c2 25m 64Mi\npod-b c1 10m 32Mi\n"
        top = builder.parse_top_text(text)
        assert top["pod-a"]["cpu_m"] == 75.0
        assert top["pod-a"]["mem_mib"] == 192.0
        assert top["pod-b"]["cpu_m"] == 10.0


# ═══════════════════════════════════════════════════════════════════════════════
# Builder: severidad y análisis de ambiente
# ═══════════════════════════════════════════════════════════════════════════════

@requires_builder
class TestSeverity:
    @pytest.mark.parametrize("reason", [
        "CrashLoopBackOff", "OOMKilled", "ImagePullBackOff",
        "CreateContainerConfigError", "Failed",
    ])
    def test_critical_reasons(self, reason):
        assert builder.severity(reason, 0) == "critical"

    def test_warning_by_restarts(self):
        assert builder.severity("Running", 5) == "warning"

    def test_warning_transient_states(self):
        assert builder.severity("Pending", 0) == "warning"
        assert builder.severity("ContainerCreating", 0) == "warning"

    def test_ok(self):
        assert builder.severity("Running", 2) == "ok"

    def test_pod_reason_uses_waiting_reason(self):
        pod = _pod("p", restarts=3, reason="CrashLoopBackOff")
        assert builder.pod_reason(pod) == "CrashLoopBackOff"

    def test_pod_reason_falls_back_to_phase(self):
        assert builder.pod_reason(_pod("p")) == "Running"


@requires_builder
class TestAnalyzeEnvironment:
    def test_health_score_penaliza_criticos(self):
        pods = [_pod("ok-1"), _pod("bad-1", restarts=9,
                                 reason="CrashLoopBackOff")]
        a = builder.analyze_environment(pods, [], [], [], {})
        assert a["critical"] == 1
        assert a["healthy"] == 1
        assert a["health_score"] == 100 - 12 - 1  # 12 por crítico + 1 pod con restarts
        assert a["metrics_available"] is False
        assert a["cpu_eff"] is None

    def test_efficiency_vs_requests(self):
        pods = [_pod("p1", cpu="1000m", mem="1Gi")]
        top = {"p1": {"cpu_m": 100.0, "mem_mib": 512.0}}
        a = builder.analyze_environment(pods, [], [], [], top)
        assert a["cpu_eff"] == 10.0
        assert a["mem_eff"] == 50.0
        assert a["cpu_waste_m"] == 900.0

    def test_eventos_warning_se_agregan(self):
        events = [{"type": "Warning", "reason": "BackOff",
                   "message": "back-off restarting",
                   "involvedObject": {"name": "pod-x"}}]
        a = builder.analyze_environment([_pod("pod-x")], [], events, [], {})
        assert len(a["events"]) == 1
        assert a["events"][0]["object"] == "pod-x"

    def test_error_logs_se_agregan_al_corpus(self):
        logs = [{"textPayload": "PERMISSION_DENIED en Pub/Sub",
                 "resource": {"labels": {"pod_name": "pod-y"}}}]
        a = builder.analyze_environment([_pod("pod-y")], [], [], logs, {})
        assert any(e["reason"] == "Cloud Logging" for e in a["events"])


# ═══════════════════════════════════════════════════════════════════════════════
# Builder: catálogo y recomendaciones
# ═══════════════════════════════════════════════════════════════════════════════

@requires_builder
@pytest.mark.skipif(not CATALOG_PATH.exists(), reason="catálogo ausente")
class TestCatalogAndRecommendations:
    def test_catalog_carga_y_adapta_namespace(self):
        catalog = builder.load_catalog(CATALOG_PATH, "tms")
        assert len(catalog) > 0
        queries = " ".join(str(item.get("query", "")) for item in catalog)
        assert 'namespace="tms"' in queries

    def test_recommended_checks_por_criticos(self):
        pods = [_pod("p", restarts=8, reason="OOMKilled")]
        a = builder.analyze_environment(pods, [], [], [], {})
        catalog = builder.load_catalog(CATALOG_PATH, "wms")
        recs = builder.recommended_checks({"dev": a, "qa": a, "stag": a},
                                          catalog)
        services = [r["service"] for r in recs]
        assert "GKE_POD_HEALTH" in services
        assert "GKE_LATENCY" in services

    def test_recommended_checks_baja_eficiencia(self):
        pods = [_pod("p", cpu="2000m", mem="2Gi")]
        top = {"p": {"cpu_m": 20.0, "mem_mib": 50.0}}
        a = builder.analyze_environment(pods, [], [], [], top)
        catalog = builder.load_catalog(CATALOG_PATH, "wms")
        recs = builder.recommended_checks({"dev": a}, catalog)
        services = [r["service"] for r in recs]
        assert "GKE_FINOPS" in services

    def test_build_html_genera_dashboard(self):
        a = builder.analyze_environment([_pod("p")], [], [], [], {})
        catalog = builder.load_catalog(CATALOG_PATH, "wms")
        html = builder.build_html({"dev": a, "qa": a, "stag": a},
                                  catalog, "wms", "WMS")
        assert "Observabilidad WMS" in html
        assert "observability_catalog.json" in html
        assert "DEV / QA / STAGING" in html


# ═══════════════════════════════════════════════════════════════════════════════
# Orquestador: resolución de proyectos y sistema
# ═══════════════════════════════════════════════════════════════════════════════

@requires_orch
class TestOrchestrator:
    def test_map_projects_by_env_por_token(self):
        mapping = orchestrator.map_projects_by_env(
            ["cpl-oms-dev-1", "cpl-oms-stag-1", "cpl-oms-qa-1"])
        assert mapping == {"dev": "cpl-oms-dev-1",
                           "qa": "cpl-oms-qa-1",
                           "stag": "cpl-oms-stag-1"}

    def test_map_projects_posicional(self):
        mapping = orchestrator.map_projects_by_env(["pa", "pb", "pc"])
        assert mapping == {"dev": "pa", "qa": "pb", "stag": "pc"}

    def test_default_namespace(self):
        assert orchestrator.default_namespace_for("WMS") == "wms"
        assert orchestrator.default_namespace_for("TMS") == "tms"
        assert orchestrator.default_namespace_for("CS-WMS") == "wms"

    def test_valid_project_id(self):
        assert orchestrator.valid_project_id("cpl-cs-wms-qa-30112023")
        assert not orchestrator.valid_project_id("X")
        assert not orchestrator.valid_project_id("")

    def test_normalize_system(self):
        assert orchestrator.normalize_system("wms") == "WMS"
        assert orchestrator.normalize_system("") is None

    def test_choose_system_acepta_numero_y_nombre(self):
        with patch("builtins.input", return_value="1"):
            assert orchestrator.choose_system_interactive() == "WMS"
        with patch("builtins.input", return_value="wms"):
            assert orchestrator.choose_system_interactive() == "WMS"
        with patch("builtins.input", return_value="CSC"):
            assert orchestrator.choose_system_interactive() == "CSC"

    def test_choose_system_alias_equipo(self):
        with patch("builtins.input", return_value="cs-wms"):
            assert orchestrator.choose_system_interactive() == "CS-WMS"
        with patch("builtins.input", return_value=""):
            assert orchestrator.choose_system_interactive() is None

    _GROUPS = {
        "cs-wms": ["cpl-cs-wms-dev-1", "cpl-cs-wms-qa-1",
                   "cpl-cs-wms-stag-1"],
        "oms": ["cpl-oms-dev-1", "cpl-oms-qa-1", "cpl-oms-stag-1"],
    }

    def test_choose_projects_matriz_alias_equipo(self):
        with patch("builtins.input", return_value="wms"):
            sel = orchestrator.choose_projects_interactive("WMS", self._GROUPS)
        assert sel == {"dev": "cpl-cs-wms-dev-1",
                       "qa": "cpl-cs-wms-qa-1",
                       "stag": "cpl-cs-wms-stag-1"}

    def test_choose_projects_enter_usa_equipo_del_sistema(self):
        with patch("builtins.input", return_value=""):
            sel = orchestrator.choose_projects_interactive("OMS", self._GROUPS)
        assert sel["qa"] == "cpl-oms-qa-1"

    def test_choose_projects_manual_devuelve_vacio(self):
        with patch("builtins.input", return_value="manual"):
            sel = orchestrator.choose_projects_interactive("WMS", self._GROUPS)
        assert sel == {}

    def test_choose_projects_lista_ids(self):
        with patch("builtins.input",
                   return_value="p-dev-1,p-qa-1,p-stag-1"):
            sel = orchestrator.choose_projects_interactive(
                "WMS", self._GROUPS)
        assert sel["dev"] == "p-dev-1"


def _args(**kw):
    """Namespace argparse-like con los campos que usa resolve_projects."""
    base = dict(project_dev=None, project_qa=None, project_stag=None,
                projects=None, project=None, multi_project=None)
    base.update(kw)
    return type("Args", (), base)()


class TestLauncherFlow:
    """Flujo estilo opción 1: proyectos llegan por --project /
    --multi-project del launcher; el sistema se deriva del equipo."""

    _GROUPS = {
        "cs-wms": ["cpl-cs-wms-dev-1", "cpl-cs-wms-qa-1",
                   "cpl-cs-wms-stag-1"],
        "oms": ["cpl-oms-dev-1", "cpl-oms-qa-1", "cpl-oms-stag-1"],
    }

    def test_multi_project_mapea_por_env(self):
        args = _args(multi_project="cpl-oms-dev-1,cpl-oms-qa-1,"
                                   "cpl-oms-stag-1")
        with patch.object(orchestrator, "_load_team_groups",
                          return_value=self._GROUPS):
            sel = orchestrator.resolve_projects(args, "")
        assert sel == {"dev": "cpl-oms-dev-1", "qa": "cpl-oms-qa-1",
                       "stag": "cpl-oms-stag-1"}

    def test_project_unico_autocompleta_equipo(self):
        args = _args(project="cpl-cs-wms-dev-1")
        with patch.object(orchestrator, "_load_team_groups",
                          return_value=self._GROUPS):
            sel = orchestrator.resolve_projects(args, "")
        assert sel["qa"] == "cpl-cs-wms-qa-1"
        assert sel["stag"] == "cpl-cs-wms-stag-1"

    def test_system_from_projects_deriva_equipo(self):
        projs = {"dev": "cpl-oms-dev-1", "qa": "cpl-oms-qa-1",
                 "stag": "cpl-oms-stag-1"}
        assert orchestrator.system_from_projects(projs) == "OMS"
        projs_wms = {"dev": "cpl-cs-wms-dev-1", "qa": "cpl-cs-wms-qa-1",
                     "stag": "cpl-cs-wms-stag-1"}
        assert orchestrator.system_from_projects(projs_wms) == "WMS"
        assert orchestrator.system_from_projects({}) is None

    def test_resolve_con_system_preselecciona_matriz(self):
        args = _args()
        with patch.object(orchestrator, "_load_team_groups",
                          return_value=self._GROUPS), \
             patch.object(orchestrator.sys.stdin, "isatty",
                          return_value=True), \
             patch("builtins.input", return_value=""):
            sel = orchestrator.resolve_projects(args, "OMS")
        assert sel["dev"] == "cpl-oms-dev-1"


# ═══════════════════════════════════════════════════════════════════════════════
# Enrichment: disponibilidad y forma del resultado
# ═══════════════════════════════════════════════════════════════════════════════

@requires_enr
class TestEnrichment:
    def test_builder_cargado(self):
        assert enrichment.SHIFTLEFT_ENRICHMENT_AVAILABLE is True

    def test_catalog_source(self):
        catalog = enrichment.load_shiftleft_catalog()
        assert len(catalog) > 0
        assert enrichment.CATALOG_PATH.name == "observability_catalog.json"
        assert enrichment.CATALOG_PATH.parent.name == "shift-left"

    def test_enrich_sin_clusters(self):
        with patch.object(enrichment, "collect_error_logs",
                          return_value=[]):
            result = enrichment.enrich_project_shiftleft("proj-1", [])
        assert result["enabled"] is True
        assert result["clusters"] == {}
        assert result["error_logs"] == []

    def test_enrich_cluster_mocked(self):
        pod = _pod("pod-bad", restarts=7, reason="CrashLoopBackOff")
        fake_cluster = {"name": "gke-1", "location": "us-central1"}

        pods_json = {"items": [pod]}
        events_json = {"items": [{"type": "Warning", "reason": "BackOff",
                                  "message": "boom",
                                  "involvedObject": {"name": "pod-bad"}}]}
        calls = {"n": 0}

        def fake_kubectl(context, kube_env, args_list, timeout=60, logger=None):
            if "events" in args_list:
                return events_json
            calls["n"] += 1
            return pods_json

        with patch.object(enrichment, "ensure_gke_cluster_credentials",
                          return_value=True), \
             patch.object(enrichment, "_kubectl_json",
                          side_effect=fake_kubectl), \
             patch.object(enrichment, "_kubectl_top_pods",
                          return_value="pod-bad c1 50m 128Mi"), \
             patch.object(enrichment, "collect_error_logs",
                          return_value=[]):
            result = enrichment.enrich_project_shiftleft(
                "proj-1", [fake_cluster], namespace="wms")

        clusters = result["clusters"]
        assert "gke-1" in clusters
        ph = clusters["gke-1"]["pod_health"]
        assert ph["critical"] == 1
        assert ph["cpu_eff"] is not None
        assert clusters["gke-1"]["events"][0]["reason"] == "BackOff"


# ═══════════════════════════════════════════════════════════════════════════════
# gcp_monitor: flags --shift-left opt-in
# ═══════════════════════════════════════════════════════════════════════════════

@requires_monitor
class TestMonitorShiftLeftFlags:
    def test_flags_default_off(self):
        with patch.object(sys, "argv", ["gcp_monitor.py"]):
            args = gcp_monitor.get_args()
        assert args.shift_left is False
        assert args.shift_left_hours == 6
        assert args.namespace is None

    def test_flags_opt_in(self):
        with patch.object(sys, "argv",
                          ["gcp_monitor.py", "--shift-left",
                           "--shift-left-hours", "12",
                           "--namespace", "wms"]):
            args = gcp_monitor.get_args()
        assert args.shift_left is True
        assert args.shift_left_hours == 12
        assert args.namespace == "wms"

    def test_work_items_desde_shift_left(self):
        data = {
            "proj-1": {
                "shift_left": {
                    "hours": 6,
                    "error_logs": [{"textPayload": "boom"}],
                    "clusters": {
                        "gke-1": {
                            "pod_health": {
                                "critical": 2, "warning": 0,
                                "cpu_eff": 10.0, "mem_eff": 20.0,
                                "rows": [],
                            },
                            "events": [],
                        }
                    },
                }
            }
        }
        items = gcp_monitor.collect_work_items(data)
        areas = [i["area"] for i in items]
        assert "GKE Pods" in areas
        assert "GKE FinOps" in areas
        assert "Cloud Logging" in areas
        crit = [i for i in items if i["area"] == "GKE Pods"][0]
        assert crit["severity"] == "CRÍTICO"
        assert "2 pod(s)" in crit["finding"]

    def test_work_items_sin_shift_left(self):
        items = gcp_monitor.collect_work_items({"p": {}})
        assert items == []


# ═══════════════════════════════════════════════════════════════════════════════
# tools.py: opción 26 registrada
# ═══════════════════════════════════════════════════════════════════════════════

class TestToolsRegistry:
    def test_opcion_26_registrada(self):
        gcp_tools = _load("gcp_tools_mod", _SCM / "gcp" / "tools.py")
        if gcp_tools is None:
            pytest.skip("tools.py no importable en este entorno")
        tool = gcp_tools.TOOLS.get("26")
        assert tool is not None
        assert tool["path"] == "shift-left/gcp_shift_left_dashboard.py"
        assert tool["group"] == "monitoring"
        assert tool.get("interactive") is True
        script = _SCM / "gcp" / tool["path"]
        assert script.exists()


# ═══════════════════════════════════════════════════════════════════════════════
# Dashboard opción 1: pestaña Shift-Left (iframe srcdoc con el reporte de la 26)
# ═══════════════════════════════════════════════════════════════════════════════

dashboard_gen = _load(
    "generate_gcp_dashboard",
    _SCM / "gcp" / "monitoring" / "generate_gcp_dashboard.py")


def _analysis_stub():
    """Mínimo dict con la forma de analyze_environment (pod_health)."""
    return {
        "project": "p1", "pods": 2, "deployments": 0, "healthy": 1,
        "warning": 1, "critical": 0, "restarts": 5, "health_score": 92,
        "req_cpu_m": 500.0, "use_cpu_m": 120.0,
        "req_mem_mib": 1024.0, "use_mem_mib": 300.0,
        "cpu_eff": 24.0, "mem_eff": 29.3,
        "cpu_waste_m": 380.0, "mem_waste_mib": 724.0,
        "metrics_available": True,
        "rows": [{"name": "pod-a", "phase": "Running", "reason": "Running",
                  "restarts": 5, "req_cpu_m": 100.0, "cpu_m": 10.0,
                  "req_mem_mib": 256.0, "mem_mib": 50.0,
                  "severity": "warning"}],
        "events": [{"reason": "BackOff", "message": "x failed",
                    "object": "pod-a"}],
        "cluster": "clus-1", "location": "us-central1",
    }


@pytest.mark.skipif(dashboard_gen is None,
                    reason="generate_gcp_dashboard no importable")
class TestDashboardShiftLeftTab:
    def _json(self):
        return {"data": {"cpl-oms-dev-1": {"shift_left": {
            "enabled": True, "namespace": "oms", "hours": 6,
            "clusters": {"clus-1": {"location": "us-central1",
                                    "pod_health": _analysis_stub(),
                                    "events": []}},
            "error_logs": [], "recommendations": []}}}}

    def test_iframe_con_datos(self):
        frag = dashboard_gen.build_shiftleft_iframe(self._json())
        assert "srcdoc=" in frag
        assert "shiftleft-frame" in frag

    def test_iframe_sin_datos_devuelve_vacio(self):
        assert dashboard_gen.build_shiftleft_iframe({"data": {}}) == ""

    def test_tab_shiftleft_en_dashboard(self):
        html = dashboard_gen.generate_html_dashboard(self._json(), "")
        assert 'data-tab="shiftleft"' in html
        assert 'id="tab-shiftleft"' in html
        assert "srcdoc=" in html

    def test_tab_shiftleft_sin_flag_muestra_aviso(self):
        html = dashboard_gen.generate_html_dashboard({"data": {}}, "")
        assert 'data-tab="shiftleft"' in html
        assert "Sin datos Shift-Left" in html

    def test_shiftleft_label_corta_y_unica(self):
        used = set()
        l1 = dashboard_gen._shiftleft_label(
            "cpl-cs-wms-dev-30112023", "gke-cs-wms-dev-01", used)
        l2 = dashboard_gen._shiftleft_label(
            "cpl-cs-wms-dev-30112023", "gke-cs-wms-dev-03", used)
        l3 = dashboard_gen._shiftleft_label(
            "cpl-oms-qa-08062023", "gke-oms-qa-01", used)
        assert l1 == "cs-wms-dev"
        assert l2 == "cs-wms-dev·03"
        assert l3 == "oms-qa"
        assert len({l1, l2, l3}) == 3
