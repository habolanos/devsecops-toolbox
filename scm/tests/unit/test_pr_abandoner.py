"""
Tests unitarios para azdo_pr_abandoner.py
"""

import sys
from pathlib import Path

import pytest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from scm.azdo.azdo_pr_abandoner import (
    parse_pr_ids,
    get_pull_request,
    abandon_pull_request,
    build_pr_url,
)


# ═══════════════════════════════════════════════════════════════════════════════
# parse_pr_ids
# ═══════════════════════════════════════════════════════════════════════════════
class TestParsePrIds:

    @pytest.mark.unit
    def test_ids_simple(self):
        assert parse_pr_ids("543879,529371") == [543879, 529371]

    @pytest.mark.unit
    def test_espacios_y_duplicados(self):
        assert parse_pr_ids(" 543879 , 529371,543879 ") == [543879, 529371]

    @pytest.mark.unit
    def test_tokens_no_numericos_ignorados(self):
        assert parse_pr_ids("543879,abc,,529371,") == [543879, 529371]

    @pytest.mark.unit
    def test_vacio(self):
        assert parse_pr_ids("") == []
        assert parse_pr_ids("abc,xyz") == []

    @pytest.mark.unit
    def test_orden_preservado(self):
        assert parse_pr_ids("300,100,200") == [300, 100, 200]


# ═══════════════════════════════════════════════════════════════════════════════
# API helpers (mocked)
# ═══════════════════════════════════════════════════════════════════════════════
class TestApiHelpers:

    @pytest.mark.unit
    def test_get_pr_project_endpoint(self):
        with patch("scm.azdo.azdo_pr_abandoner.api_get",
                   return_value={"pullRequestId": 1, "repository": {"id": "r1"}}) as m:
            pr = get_pull_request("org", "proj", 1, {})
        assert pr["repository"]["id"] == "r1"
        # endpoint cross-repo del proyecto
        assert "/_apis/git/pullrequests/1" in m.call_args[0][0]

    @pytest.mark.unit
    def test_get_pr_not_found(self):
        with patch("scm.azdo.azdo_pr_abandoner.api_get", return_value=None):
            assert get_pull_request("org", "proj", 999, {}) is None

    @pytest.mark.unit
    def test_abandon_patch_body_y_url(self):
        with patch("scm.azdo.azdo_pr_abandoner.api_patch",
                   return_value={"ok": True, "status": 200,
                                 "data": {"status": "abandoned"}}) as m:
            resp = abandon_pull_request("org", "proj", "repo-123", 7, {})
        assert resp["ok"] and resp["data"]["status"] == "abandoned"
        url, body = m.call_args[0][0], m.call_args[0][2]
        assert "/repositories/repo-123/pullrequests/7" in url
        assert body == {"status": "abandoned"}

    @pytest.mark.unit
    def test_abandon_http_error(self):
        with patch("scm.azdo.azdo_pr_abandoner.api_patch",
                   return_value={"ok": False, "status": 404, "data": None,
                                 "error": "not found"}):
            resp = abandon_pull_request("org", "proj", "r", 7, {})
        assert resp["ok"] is False and resp["status"] == 404

    @pytest.mark.unit
    def test_build_pr_url(self):
        url = build_pr_url("https://dev.azure.com/Org", "Proj", "repo-x", 42)
        assert url == "https://dev.azure.com/Org/Proj/_git/repo-x/pullrequest/42"


# ═══════════════════════════════════════════════════════════════════════════════
# Registro en launcher
# ═══════════════════════════════════════════════════════════════════════════════
class TestLauncherRegistration:

    @pytest.mark.unit
    def test_opcion_53_registrada(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_azdo_tools_chk", Path(__file__).parent.parent.parent
            / "azdo" / "tools.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        tool = mod.TOOLS.get("53")
        assert tool is not None
        assert tool["path"] == "azdo_pr_abandoner.py"
        assert tool["group"] == "pr"
        assert "--pr-ids" in tool["args"]
