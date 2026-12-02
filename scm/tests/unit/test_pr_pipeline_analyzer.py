"""
Tests unitarios para azdo_pr_pipeline_analyzer.py

Cubre: default --branches all, columna Días (get_pr_days_old) y
ordenamiento por antigüedad descendente.
"""

import inspect
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from scm.azdo.azdo_pr_pipeline_analyzer import (
    SUPPORTED_BRANCHES,
    get_args,
    get_pr_days_old,
)


def _pr(days_ago=None, **extra):
    pr = dict(extra)
    if days_ago is not None:
        pr["creationDate"] = (
            datetime.now(timezone.utc) - timedelta(days=days_ago)
        ).isoformat()
    return pr


# ═══════════════════════════════════════════════════════════════════════════════
# Default --branches = all
# ═══════════════════════════════════════════════════════════════════════════════
class TestBranchesDefaultAll:

    @pytest.mark.unit
    def test_default_es_all(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["prog", "--pat", "x"])
        args = get_args()
        assert args.branches == ["all"]

    @pytest.mark.unit
    def test_all_en_choices(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["prog", "--pat", "x", "--branches", "all"])
        args = get_args()
        assert args.branches == ["all"]

    @pytest.mark.unit
    def test_branches_explicitas_siguen_funcionando(self, monkeypatch):
        monkeypatch.setattr(
            sys, "argv", ["prog", "--pat", "x", "--branches", "master", "QA"])
        args = get_args()
        assert args.branches == ["master", "QA"]

    @pytest.mark.unit
    def test_all_expande_todas_las_ramas_soportadas(self):
        """'all' debe resolver a todas las ramas de SUPPORTED_BRANCHES
        (misma lógica que main())."""
        args_branches = ["all"]
        if "all" in args_branches:
            branches_to_query = list(SUPPORTED_BRANCHES)
        else:
            branches_to_query = args_branches
        assert branches_to_query == ["dev", "QA", "master", "release"]


# ═══════════════════════════════════════════════════════════════════════════════
# get_pr_days_old — columna Días
# ═══════════════════════════════════════════════════════════════════════════════
class TestGetPrDaysOld:

    @pytest.mark.unit
    def test_dias_desde_creacion(self):
        assert get_pr_days_old(_pr(days_ago=30)) == 30

    @pytest.mark.unit
    def test_pr_de_hoy(self):
        assert get_pr_days_old(_pr(days_ago=0)) == 0

    @pytest.mark.unit
    def test_sin_creation_date(self):
        assert get_pr_days_old({}) == 0

    @pytest.mark.unit
    def test_fecha_invalida(self):
        assert get_pr_days_old({"creationDate": "no-es-fecha"}) == 0

    @pytest.mark.unit
    def test_fecha_con_z(self):
        pr = {"creationDate": "2026-11-01T00:00:00Z"}
        assert get_pr_days_old(pr) >= 30


# ═══════════════════════════════════════════════════════════════════════════════
# Ordenamiento por antigüedad descendente
# ═══════════════════════════════════════════════════════════════════════════════
class TestSortByAgeDescending:

    @pytest.mark.unit
    def test_mas_antiguo_primero(self):
        prs = [_pr(days_ago=5, pullRequestId=1),
               _pr(days_ago=60, pullRequestId=2),
               _pr(days_ago=30, pullRequestId=3)]
        prs.sort(key=get_pr_days_old, reverse=True)
        assert [p["pullRequestId"] for p in prs] == [2, 3, 1]

    @pytest.mark.unit
    def test_tabla_usa_dias_y_sort_antiguedad(self):
        """La tabla incluye la columna Días y el orden es por días desc."""
        import scm.azdo.azdo_pr_pipeline_analyzer as mod
        src = inspect.getsource(mod.print_pr_table)
        assert '"Días"' in src
        assert "get_pr_days_old" in src
        main_src = inspect.getsource(mod.main)
        assert "get_pr_days_old" in main_src
        assert "reverse=True" in main_src

    @pytest.mark.unit
    def test_export_incluye_days_old(self):
        import scm.azdo.azdo_pr_pipeline_analyzer as mod
        src = inspect.getsource(mod)
        assert '"days_old"' in src
