"""
Tests unitarios para azdo_branches_to_delete.py — opción 55.
"""

import sys
from pathlib import Path

import pytest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from scm.azdo.azdo_branches_to_delete import (
    __version__,
    _branch_list,
    normalize_spec,
    build_repo_entry,
    find_repo,
    get_branch_refs,
    org_name_from_url,
)


# ═══════════════════════════════════════════════════════════════════════════════
# _branch_list
# ═══════════════════════════════════════════════════════════════════════════════
class TestBranchList:

    @pytest.mark.unit
    def test_csv_string(self):
        assert _branch_list("a,b, c ") == ["a", "b", "c"]

    @pytest.mark.unit
    def test_lista(self):
        assert _branch_list(["a", "b"]) == ["a", "b"]

    @pytest.mark.unit
    def test_vacios(self):
        assert _branch_list("") == []
        assert _branch_list(None) == []
        assert _branch_list(["", "  "]) == []


# ═══════════════════════════════════════════════════════════════════════════════
# normalize_spec
# ═══════════════════════════════════════════════════════════════════════════════
class TestNormalizeSpec:

    @pytest.mark.unit
    def test_lista_simple(self):
        data = [{"name": "r1", "branches": ["a", "b"]}]
        assert normalize_spec(data) == [{"name": "r1", "branches": ["a", "b"]}]

    @pytest.mark.unit
    def test_repositories_wrapper_y_repo_key(self):
        data = {"repositories": [{"repo": "r1", "branches": "a,b"}]}
        assert normalize_spec(data) == [{"name": "r1", "branches": ["a", "b"]}]

    @pytest.mark.unit
    def test_reusa_formato_salida_branches_to_delete(self):
        """Un output previo (name + branches_to_delete) también sirve de input."""
        data = {"repositories": [{"name": "r1", "branches_to_delete": [
            {"name": "x", "commit_id": "aaa"}, {"name": "y"}]}]}
        assert normalize_spec(data) == [{"name": "r1", "branches": ["x", "y"]}]

    @pytest.mark.unit
    def test_descarta_entradas_sin_name_o_sin_ramas(self):
        data = [{"name": "", "branches": ["a"]},
                {"name": "r2", "branches": []},
                {"branches": ["a"]},
                {"name": "r3", "branches": ["ok"]}]
        assert normalize_spec(data) == [{"name": "r3", "branches": ["ok"]}]

    @pytest.mark.unit
    def test_input_invalido(self):
        assert normalize_spec("no-json") == []
        assert normalize_spec({"foo": 1}) == [{"name": "", "branches": []}] or \
               normalize_spec({"foo": 1}) == []


# ═══════════════════════════════════════════════════════════════════════════════
# build_repo_entry / find_repo
# ═══════════════════════════════════════════════════════════════════════════════
class TestBuildRepoEntry:

    REFS = {
        "feature/x": {"name": "feature/x", "commit_id": "sha_x"},
        "task/y":    {"name": "task/y",    "commit_id": "sha_y"},
    }

    @pytest.mark.unit
    def test_estructura_output(self):
        entry, missing = build_repo_entry(
            self.REFS, "mi-repo", ["feature/x", "task/y"])
        assert entry == {
            "name": "mi-repo",
            "branches_to_delete": [
                {"name": "feature/x", "commit_id": "sha_x"},
                {"name": "task/y",    "commit_id": "sha_y"},
            ],
        }
        assert missing == []

    @pytest.mark.unit
    def test_case_insensitive_y_nombre_real(self):
        entry, _ = build_repo_entry(self.REFS, "r", ["FEATURE/X"])
        assert entry["branches_to_delete"][0]["name"] == "feature/x"

    @pytest.mark.unit
    def test_missing_separa_los_no_encontrados(self):
        entry, missing = build_repo_entry(self.REFS, "r", ["feature/x", "nope"])
        assert [b["name"] for b in entry["branches_to_delete"]] == ["feature/x"]
        assert missing == ["nope"]


class TestFindRepo:

    REPOS = [{"id": "1", "name": "ps-om-com-alpha"},
             {"id": "2", "name": "ps-om-com-beta"}]

    @pytest.mark.unit
    def test_exacto_case_insensitive(self):
        assert find_repo(self.REPOS, "PS-OM-COM-ALPHA")["id"] == "1"

    @pytest.mark.unit
    def test_substring_unico(self):
        assert find_repo(self.REPOS, "alpha")["id"] == "1"

    @pytest.mark.unit
    def test_substring_ambiguo_o_inexistente(self):
        assert find_repo(self.REPOS, "ps-om-com") is None
        assert find_repo(self.REPOS, "gamma") is None


# ═══════════════════════════════════════════════════════════════════════════════
# API helpers (mocked)
# ═══════════════════════════════════════════════════════════════════════════════
class TestApiHelpers:

    @pytest.mark.unit
    def test_get_branch_refs_mapea_name_y_objectid(self):
        payload = {"value": [
            {"name": "refs/heads/feature/x", "objectId": "abc123"},
            {"name": "refs/tags/v1",         "objectId": "zzz"},
        ]}
        with patch("scm.azdo.azdo_branches_to_delete.api_get",
                   return_value=payload) as m:
            refs = get_branch_refs("org", "proj", "repo1", {})
        assert refs == {"feature/x": {"name": "feature/x",
                                      "commit_id": "abc123"}}
        # solo heads/, endpoint refs con filtro
        url, params = m.call_args[0][0], m.call_args[0][2]
        assert "/_apis/git/repositories/repo1/refs" in url
        assert params["filter"] == "heads/"

    @pytest.mark.unit
    def test_org_name_from_url(self):
        assert org_name_from_url("https://dev.azure.com/Coppel-Retail/") == \
            "Coppel-Retail"


# ═══════════════════════════════════════════════════════════════════════════════
# Registro en el launcher
# ═══════════════════════════════════════════════════════════════════════════════
class TestLauncherRegistration:

    @pytest.mark.unit
    def test_opcion_55_registrada_y_archivo_existe(self):
        tools_path = Path(__file__).parent.parent.parent / "azdo" / "tools.py"
        content = tools_path.read_text(encoding="utf-8")
        assert '"55"' in content
        assert "azdo_branches_to_delete.py" in content
        script = Path(__file__).parent.parent.parent / "azdo" / \
            "azdo_branches_to_delete.py"
        assert script.exists()
