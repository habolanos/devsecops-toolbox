"""
Tests unitarios para azdo_release_branch_cleanup.py — opción 59.
"""

import json
import sys
from pathlib import Path

import pytest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from scm.azdo.azdo_release_branch_cleanup import (
    DELETE_OBJECT_ID,
    build_cleanup_payload,
    build_delete_payload,
    delete_branches,
    get_pattern_refs,
    org_name_from_url,
    parse_repo_spec,
    plan_cleanup,
    resolve_target_repos,
    sort_branches_desc,
    version_key,
)


def _b(name, locked=False, commit=None):
    return {"name": name,
            "commit_id": commit or "c_" + name.split("-")[-1],
            "locked": locked}


# ═══════════════════════════════════════════════════════════════════════════════
# version_key / sort_branches_desc
# ═══════════════════════════════════════════════════════════════════════════════
class TestVersionSort:

    @pytest.mark.unit
    def test_semver_desc_basico(self):
        branches = [_b("release/release-1.0.0"), _b("release/release-1.0.7"),
                    _b("release/release-1.0.6"), _b("release/release-1.0.5")]
        ordered = [b["name"] for b in sort_branches_desc(branches)]
        assert ordered == ["release/release-1.0.7", "release/release-1.0.6",
                           "release/release-1.0.5", "release/release-1.0.0"]

    @pytest.mark.unit
    def test_semver_doble_digito(self):
        """1.0.10 debe ordenar después de 1.0.9 (natural sort, no lexicográfico)."""
        branches = [_b("release/release-1.0.9"), _b("release/release-1.0.10")]
        ordered = [b["name"] for b in sort_branches_desc(branches)]
        assert ordered == ["release/release-1.0.10", "release/release-1.0.9"]

    @pytest.mark.unit
    def test_version_key_estable_con_texto(self):
        keys = [version_key("release/release-2.1.0-rc"),
                version_key("release/release-2.1.0")]
        assert keys[0] != keys[1]
        assert all(isinstance(k, tuple) for k in keys)


# ═══════════════════════════════════════════════════════════════════════════════
# plan_cleanup
# ═══════════════════════════════════════════════════════════════════════════════
class TestPlanCleanup:

    BRANCHES = [_b("release/release-1.0.0"), _b("release/release-1.0.7"),
                _b("release/release-1.0.5"), _b("release/release-1.0.6")]

    @pytest.mark.unit
    def test_keep_2_elimina_antiguas(self):
        """Ejemplo del requerimiento: quedan 1.0.7 y 1.0.6, borra 1.0.5 y 1.0.0."""
        plan = plan_cleanup(self.BRANCHES, keep=2)
        assert [b["name"] for b in plan["kept"]] == \
            ["release/release-1.0.7", "release/release-1.0.6"]
        assert [b["name"] for b in plan["to_delete"]] == \
            ["release/release-1.0.5", "release/release-1.0.0"]
        assert plan["skipped"] == []

    @pytest.mark.unit
    def test_menos_ramas_que_keep_no_borra(self):
        plan = plan_cleanup(self.BRANCHES[:2], keep=2)
        assert len(plan["kept"]) == 2
        assert plan["to_delete"] == []

    @pytest.mark.unit
    def test_locked_fuera_del_keep_se_omite(self):
        branches = self.BRANCHES + [_b("release/release-0.9.0", locked=True)]
        plan = plan_cleanup(branches, keep=2)
        assert [b["name"] for b in plan["skipped"]] == ["release/release-0.9.0"]
        assert plan["skipped"][0]["action"] == "locked"
        assert "release/release-0.9.0" not in \
            [b["name"] for b in plan["to_delete"]]

    @pytest.mark.unit
    def test_default_branch_nunca_se_borra(self):
        branches = self.BRANCHES + [_b("release/release-0.1.0")]
        plan = plan_cleanup(branches, keep=2,
                            default_branch="refs/heads/release/release-0.1.0")
        assert [b["name"] for b in plan["skipped"]] == ["release/release-0.1.0"]
        assert plan["skipped"][0]["action"] == "default"

    @pytest.mark.unit
    def test_ranks_secuenciales(self):
        plan = plan_cleanup(self.BRANCHES, keep=1)
        assert [b["rank"] for b in plan["ordered"]] == [1, 2, 3, 4]

    @pytest.mark.unit
    def test_lista_vacia(self):
        plan = plan_cleanup([], keep=2)
        assert plan["kept"] == [] and plan["to_delete"] == []


# ═══════════════════════════════════════════════════════════════════════════════
# parse_repo_spec / resolve_target_repos
# ═══════════════════════════════════════════════════════════════════════════════
class TestRepoSpec:

    @pytest.mark.unit
    def test_all_vacio_y_wildcard_significan_todos(self):
        assert parse_repo_spec("all") == []
        assert parse_repo_spec("ALL") == []
        assert parse_repo_spec("*") == []
        assert parse_repo_spec("todos") == []
        assert parse_repo_spec("") == []

    @pytest.mark.unit
    def test_csv(self):
        assert parse_repo_spec(" a , b ,c ") == ["a", "b", "c"]

    REPOS = [{"id": "1", "name": "ps-om-com-alpha"},
             {"id": "2", "name": "ps-om-com-beta"},
             {"id": "3", "name": "wms-front"}]

    @pytest.mark.unit
    def test_resolve_all(self):
        sel, missing = resolve_target_repos(self.REPOS, [])
        assert len(sel) == 3 and missing == []

    @pytest.mark.unit
    def test_resolve_csv_exacto_y_substring(self):
        sel, missing = resolve_target_repos(self.REPOS, ["ps-om-com-alpha", "front"])
        assert [r["name"] for r in sel] == ["ps-om-com-alpha", "wms-front"]
        assert missing == []

    @pytest.mark.unit
    def test_resolve_missing_y_ambiguo(self):
        sel, missing = resolve_target_repos(self.REPOS, ["no-existe", "ps-om-com"])
        assert sel == []
        assert set(missing) == {"no-existe", "ps-om-com"}


# ═══════════════════════════════════════════════════════════════════════════════
# API helpers (mocked)
# ═══════════════════════════════════════════════════════════════════════════════
class TestApiHelpers:

    @pytest.mark.unit
    def test_get_pattern_refs_filtra_y_mapea(self):
        payload = {"value": [
            {"name": "refs/heads/release/release-1.0.7", "objectId": "abc",
             "isLocked": False},
            {"name": "refs/heads/release/release-1.0.0", "objectId": "def",
             "isLocked": True},
            {"name": "refs/tags/v1", "objectId": "zzz"},
        ]}
        with patch("scm.azdo.azdo_release_branch_cleanup.api_get",
                   return_value=payload) as m:
            refs = get_pattern_refs("org", "proj", "repo1", "release/release-", {})
        assert refs == [
            {"name": "release/release-1.0.7", "commit_id": "abc", "locked": False},
            {"name": "release/release-1.0.0", "commit_id": "def", "locked": True},
        ]
        url, params = m.call_args[0][0], m.call_args[0][2]
        assert "/_apis/git/repositories/repo1/refs" in url
        assert params["filter"] == "heads/release/release-"

    @pytest.mark.unit
    def test_delete_branches_body_y_resultados(self):
        captured = {}

        def fake_post(url, headers, body, debug=False):
            captured["url"] = url
            captured["body"] = body
            return {"ok": True, "status": 200, "data": {"value": [
                {"name": "refs/heads/release/release-1.0.5",
                 "success": True},
                {"name": "refs/heads/release/release-1.0.0",
                 "success": False, "customMessage": "protected"},
            ]}, "error": None}

        with patch("scm.azdo.azdo_release_branch_cleanup.api_post",
                   side_effect=fake_post):
            resp = delete_branches("org", "proj", "repo1",
                                   [{"name": "release/release-1.0.5",
                                     "commit_id": "s5"},
                                    {"name": "release/release-1.0.0",
                                     "commit_id": "s0"}], {})

        assert resp["ok"] is True
        # Body: refs completos, oldObjectId = commit, newObjectId = 0000…
        assert captured["body"][0] == {
            "name": "refs/heads/release/release-1.0.5",
            "oldObjectId": "s5", "newObjectId": DELETE_OBJECT_ID}
        assert DELETE_OBJECT_ID == "0" * 40
        # Mapeo por nombre sin prefijo
        assert resp["results"]["release/release-1.0.5"] == (True, "")
        assert resp["results"]["release/release-1.0.0"] == (False, "protected")


# ═══════════════════════════════════════════════════════════════════════════════
# build_cleanup_payload / org_name_from_url — JSON completo + formato opción 55
# ═══════════════════════════════════════════════════════════════════════════════
def _r(repo, name, rank, action, commit=None):
    return {"repo": repo, "name": name, "rank": rank, "action": action,
            "commit_id": commit or "c_" + name.split("-")[-1]}


class TestBuildCleanupPayload:

    ROWS = [
        _r("repo-a", "release/release-2.0.1", 1, "keep"),
        _r("repo-a", "release/release-2.0.0", 2, "keep"),
        _r("repo-a", "release/release-1.0.0", 3, "delete"),
        _r("repo-b", "release/release-1.0.9", 1, "keep"),
        _r("repo-b", "release/release-1.0.0", 2, "delete"),
        _r("repo-b", "release/release-0.9.0", 3, "locked"),
    ]

    @pytest.mark.unit
    def test_summary_counts(self):
        payload = build_cleanup_payload(
            self.ROWS, repos_scanned=10, repos_with_pattern=2,
            org="https://dev.azure.com/Coppel-Retail/", project="MiProyecto",
            pattern="release/release-", keep=2)
        s = payload["summary"]
        assert s["repos_scanned"] == 10
        assert s["repos_with_pattern"] == 2
        assert s["repos_in_payload"] == 2
        assert s["branches_found"] == 6
        assert s["branches_kept"] == 3
        assert s["branches_skipped"] == 1
        assert s["branches_to_delete"] == 2

    @pytest.mark.unit
    def test_repositorios_ordenados_con_detalle(self):
        payload = build_cleanup_payload(
            self.ROWS, 10, 2, "org", "proj", "release/release-", 2)
        repos = payload["repositories"]
        assert [r["name"] for r in repos] == ["repo-a", "repo-b"]
        ra = repos[0]
        assert ra["branches_found"] == 3
        assert [d["rank"] for d in ra["branches_detail"]] == [1, 2, 3]
        assert [d["action"] for d in ra["branches_detail"]] == \
            ["keep", "keep", "delete"]
        # bloque compatible opción 55
        assert ra["branches_to_delete"] == [
            {"name": "release/release-1.0.0",
             "commit_id": _r("", "release/release-1.0.0", 0, "")["commit_id"]}]
        # la clave "branches" NO debe existir (la opción 55 la lee como strings)
        assert "branches" not in ra

    @pytest.mark.unit
    def test_compatible_con_normalize_spec_opcion_55(self):
        """El parser de la opción 55 debe extraer las ramas a borrar."""
        from scm.azdo.azdo_branches_to_delete import normalize_spec
        payload = build_cleanup_payload(
            self.ROWS, 10, 2, "org", "proj", "release/release-", 2)
        spec = normalize_spec(payload)
        assert spec == [
            {"name": "repo-a", "branches": ["release/release-1.0.0"]},
            {"name": "repo-b", "branches": ["release/release-1.0.0"]},
        ]


class TestBuildDeletePayload:
    """JSON puro formato opción 55 (input del procesador de borrado)."""

    ROWS = TestBuildCleanupPayload.ROWS
    TO_DELETE = [r for r in ROWS if r["action"] == "delete"]

    @pytest.mark.unit
    def test_estructura_exacta_opcion_55(self):
        payload = build_delete_payload(
            self.TO_DELETE, "https://dev.azure.com/Coppel-Retail/", "Proj")
        assert set(payload) == {"organization", "project", "repositories"}
        assert payload["organization"] == "Coppel-Retail"
        assert payload["project"] == "Proj"
        assert payload["repositories"] == [
            {"name": "repo-a", "branches_to_delete": [
                {"name": "release/release-1.0.0", "commit_id": "c_1.0.0"}]},
            {"name": "repo-b", "branches_to_delete": [
                {"name": "release/release-1.0.0", "commit_id": "c_1.0.0"}]},
        ]

    @pytest.mark.unit
    def test_compatible_con_normalize_spec_opcion_55(self):
        from scm.azdo.azdo_branches_to_delete import normalize_spec
        spec = normalize_spec(
            build_delete_payload(self.TO_DELETE, "o", "p"))
        assert spec == [
            {"name": "repo-a", "branches": ["release/release-1.0.0"]},
            {"name": "repo-b", "branches": ["release/release-1.0.0"]},
        ]

    @pytest.mark.unit
    def test_vacio(self):
        assert build_delete_payload([], "o", "p")["repositories"] == []


def _rows(n_repos, branches_per_repo=1):
    """n_repos repos con branches_per_repo ramas 'delete' cada uno."""
    rows = []
    for i in range(n_repos):
        for b in range(branches_per_repo):
            rows.append({"repo": f"repo-{i:03d}", "rank": b + 1,
                         "name": f"release/release-1.0.{b}",
                         "action": "delete", "commit_id": f"sha-{i}-{b}"})
    return rows


class TestWriteEmitFiles:

    @pytest.mark.unit
    def test_escribe_los_dos_json(self, tmp_path):
        from scm.azdo.azdo_release_branch_cleanup import write_emit_files
        rows = TestBuildCleanupPayload.ROWS
        to_delete = [r for r in rows if r["action"] == "delete"]
        del_paths, sum_path = write_emit_files(
            rows, to_delete, 10, 2, "o", "p", "release/release-", 2,
            str(tmp_path / "del.json"), quiet=True)
        assert len(del_paths) == 1
        assert del_paths[0].exists() and sum_path.exists()
        assert sum_path.name == "del_summary.json"

        del_data = json.loads(del_paths[0].read_text(encoding="utf-8"))
        assert set(del_data) == {"organization", "project", "repositories"}
        sum_data = json.loads(sum_path.read_text(encoding="utf-8"))
        assert "summary" in sum_data and "branches_detail" in \
            sum_data["repositories"][0]

    @pytest.mark.unit
    def test_particion_en_archivos_de_chunk_size(self, tmp_path):
        """5 repos con chunk=2 → 3 partes (2+2+1), schema 55 en cada una."""
        from scm.azdo.azdo_release_branch_cleanup import write_emit_files
        rows = _rows(5)
        del_paths, _ = write_emit_files(
            rows, rows, 5, 5, "o", "p", "release/release-", 2,
            str(tmp_path / "del.json"), quiet=True, chunk_size=2)
        assert [p.name for p in del_paths] == \
            ["del_part1.json", "del_part2.json", "del_part3.json"]
        counts = []
        for p in del_paths:
            d = json.loads(p.read_text(encoding="utf-8"))
            assert set(d) == {"organization", "project", "repositories"}
            counts.append(len(d["repositories"]))
        assert counts == [2, 2, 1]

    @pytest.mark.unit
    def test_partes_reconstruyen_el_total(self, tmp_path):
        from scm.azdo.azdo_release_branch_cleanup import write_emit_files
        rows = _rows(5, branches_per_repo=3)
        del_paths, _ = write_emit_files(
            rows, rows, 5, 5, "o", "p", "release/release-", 2,
            str(tmp_path / "del.json"), quiet=True, chunk_size=2)
        repos = []
        for p in del_paths:
            repos += json.loads(p.read_text(encoding="utf-8"))["repositories"]
        assert repos == build_delete_payload(rows, "o", "p")["repositories"]

    @pytest.mark.unit
    def test_chunk_size_0_un_solo_archivo(self, tmp_path):
        from scm.azdo.azdo_release_branch_cleanup import write_emit_files
        rows = _rows(5)
        del_paths, _ = write_emit_files(
            rows, rows, 5, 5, "o", "p", "release/release-", 2,
            str(tmp_path / "del.json"), quiet=True, chunk_size=0)
        assert [p.name for p in del_paths] == ["del.json"]
        d = json.loads(del_paths[0].read_text(encoding="utf-8"))
        assert len(d["repositories"]) == 5

    @pytest.mark.unit
    def test_chunk_mayor_que_repos_un_solo_archivo(self, tmp_path):
        from scm.azdo.azdo_release_branch_cleanup import write_emit_files
        rows = _rows(3)
        del_paths, _ = write_emit_files(
            rows, rows, 3, 3, "o", "p", "release/release-", 2,
            str(tmp_path / "del.json"), quiet=True, chunk_size=100)
        assert [p.name for p in del_paths] == ["del.json"]

    @pytest.mark.unit
    def test_metadata(self):
        payload = build_cleanup_payload(
            [], 0, 0, "https://dev.azure.com/Coppel-Retail/", "Proj",
            "release/release-", 3)
        assert payload["organization"] == "Coppel-Retail"
        assert payload["project"] == "Proj"
        assert payload["pattern"] == "release/release-"
        assert payload["keep"] == 3
        assert payload["repositories"] == []

    @pytest.mark.unit
    def test_org_name_from_url(self):
        assert org_name_from_url("https://dev.azure.com/Coppel-Retail/") == \
            "Coppel-Retail"
        assert org_name_from_url("https://dev.azure.com/Org") == "Org"


# ═══════════════════════════════════════════════════════════════════════════════
# Registro en el launcher
# ═══════════════════════════════════════════════════════════════════════════════
class TestLauncherRegistration:

    @pytest.mark.unit
    def test_opcion_59_registrada_y_archivo_existe(self):
        tools_path = Path(__file__).parent.parent.parent / "azdo" / "tools.py"
        content = tools_path.read_text(encoding="utf-8")
        assert '"59"' in content
        assert "azdo_release_branch_cleanup.py" in content
        script = Path(__file__).parent.parent.parent / "azdo" / \
            "azdo_release_branch_cleanup.py"
        assert script.exists()
