# -*- coding: utf-8 -*-
"""Tests unitarios — azdo_secret_yaml_manager (opción 52)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve()
                       .parents[2] / "azdo"))

import azdo_secret_yaml_manager as m  # noqa: E402


# ── parse_ids ──────────────────────────────────────────────────────────
def test_parse_ids_single():
    assert m.parse_ids("1234") == [1234]


def test_parse_ids_commas():
    assert m.parse_ids("1234, 5678 ,90") == [1234, 5678, 90]


def test_parse_ids_empty():
    assert m.parse_ids("") == []


# ── stringdata_keys ────────────────────────────────────────────────────
SAMPLE = """apiVersion: v1
kind: Secret
metadata:
  name: comp
type: Opaque
stringData:
  EXISTING_KEY: "valor-secreto"
  OTHER: "x"
"""


def test_stringdata_keys_parses():
    assert set(m.stringdata_keys(SAMPLE)) == {"EXISTING_KEY", "OTHER"}


def test_stringdata_keys_empty():
    assert m.stringdata_keys("") == []
    assert m.stringdata_keys("no yaml: [") == []


# ── split_secret_keys ──────────────────────────────────────────────────
def test_split_pass_token_goes_to_data():
    sd, dt = m.split_secret_keys(
        ["API_KEY", "DB_PASS", "USER_PASSWORD", "AUTH_TOKEN",
         "REGULAR"])
    assert set(sd) == {"API_KEY", "REGULAR"}
    assert set(dt) == {"DB_PASS", "USER_PASSWORD", "AUTH_TOKEN"}


def test_split_none_matching():
    sd, dt = m.split_secret_keys(["A", "B"])
    assert dt == [] and set(sd) == {"A", "B"}


# ── all_secret_keys / var_value ────────────────────────────────────────
SAMPLE_DATA = """apiVersion: v1
kind: Secret
metadata:
  name: comp
stringData:
  API_KEY: "x"
data:
  DB_PASS: "eA=="
"""


def test_all_secret_keys_counts_both_sections():
    assert m.all_secret_keys(SAMPLE_DATA) == {"API_KEY", "DB_PASS"}
    assert m.all_secret_keys("") == set()


def test_var_value_release_and_stage():
    d = {"variables": {"artifact.namespace": {"value": "ns-rel"}},
         "environments": [
             {"name": "QA",
              "variables": {"artifact.namespace": {"value": "ns-st"},
                            "otro": {"value": "x"}}}]}
    assert m.var_value(d, "artifact.namespace") == "ns-rel"
    d2 = {"variables": {},
          "environments": [{"name": "QA", "variables":
                            {"artifact.namespace": {"value": "ns-st"}}}]}
    assert m.var_value(d2, "artifact.namespace") == "ns-st"
    assert m.var_value(d2, "no.existe") == ""


# ── merge_secret_yaml ─────────────────────────────────────────────────
def test_merge_new_file():
    text, newk, keep = m.merge_secret_yaml(
        None, "comp", ["B_KEY", "A_KEY"], [])
    assert newk == ["A_KEY", "B_KEY"] and keep == []
    assert "stringData:" in text
    assert "\ndata:" not in text
    import re as _re
    assert _re.search(r"A_KEY:\s*(''|\"\")", text)
    assert "kind: Secret" in text and 'name: comp' in text


def test_merge_new_file_with_data_and_namespace():
    text, newk, keep = m.merge_secret_yaml(
        None, "comp", ["API_KEY"], ["DB_PASS", "AUTH_TOKEN"],
        namespace="my-ns")
    assert set(newk) == {"API_KEY", "DB_PASS", "AUTH_TOKEN"}
    assert "stringData:" in text and "\ndata:" in text
    assert "namespace: my-ns" in text
    data_tail = text.split("\ndata:")[1]
    assert "DB_PASS" in data_tail and "AUTH_TOKEN" in data_tail


def test_merge_no_overwrite_existing():
    text, newk, keep = m.merge_secret_yaml(
        SAMPLE, "comp", ["EXISTING_KEY", "NEW_KEY"], [])
    assert newk == ["NEW_KEY"]
    assert keep == ["EXISTING_KEY"]
    # valor existente preservado, nueva llave agregada
    assert "valor-secreto" in text
    import re as _re
    assert _re.search(r"NEW_KEY:\s*(''|\"\")", text)


def test_merge_existing_data_key_not_duplicated():
    """Llave ya en data: no se re-agrega a stringData."""
    text, newk, keep = m.merge_secret_yaml(
        SAMPLE_DATA, "comp", ["API_KEY", "NEW"], ["DB_PASS",
                                                 "OTRO_TOKEN"])
    assert set(newk) == {"NEW", "OTRO_TOKEN"}
    assert set(keep) == {"API_KEY", "DB_PASS"}
    import re as _re
    assert _re.search(r"OTRO_TOKEN", text)


def test_merge_all_existing():
    text, newk, keep = m.merge_secret_yaml(
        SAMPLE, "comp", ["EXISTING_KEY", "OTHER"], [])
    assert newk == [] and set(keep) == {"EXISTING_KEY", "OTHER"}


def test_merge_doc_without_stringdata():
    doc = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\n"
    text, newk, keep = m.merge_secret_yaml(doc, "comp", ["K1"], [])
    assert newk == ["K1"]
    assert "stringData" in text


# ── secret_variables ──────────────────────────────────────────────────
DEF = {
    "name": "my-comp-CD",
    "variables": {"PLAIN": {"value": "v"},
                  "DB_PASS": {"isSecret": True}},
    "environments": [
        {"name": "Production",
         "variables": {"API_KEY": {"isSecret": True},
                       "NORMAL": {"value": "1"}},
         "deployPhases": [{"workflowTasks": [
             {"name": "apply secrets",
              "enabled": True,
              "inputs": {"script": "kubectl apply -f secret.yaml"}},
             {"name": "otro", "inputs": {"script": "echo hi"}}]}]},
    ],
    "artifacts": [{"type": "Git",
                   "definitionReference":
                       {"repository": {"name": "my-comp"}}},
                  {"type": "Git",
                   "definitionReference":
                       {"repository": {"name": "properties"}}}],
}


def test_secret_variables_scopes():
    sv = m.secret_variables(DEF)
    # DB_PASS isSecret (release), API_KEY isSecret (stage) y
    # NORMAL no entra — PLAIN tampoco.
    assert set(sv.keys()) == {"DB_PASS", "API_KEY"}
    assert sv["DB_PASS"]["scope"] == "release"
    assert sv["DB_PASS"]["secret"] is True
    assert sv["DB_PASS"]["value"] == ""
    assert sv["API_KEY"]["scope"] == "stage:Production"


def test_secret_variables_name_match_nonsecret():
    """Vars NO-secretas con PASS/PWD/TOKEN/API/KEY en el nombre se
    incluyen con su valor real; el resto se ignora."""
    d = {"variables": {
        "PLAIN_TOKEN": {"value": "tok123"},
        "DB_PWD": {"value": "pwd!"},
        "API_BASE": {"value": "https://api"},
        "KEY_VAULT": {"value": "kv"},
        "DB_USER": {"value": "usr"},
        "GSA_EMAIL": {"value": "sa@proj.iam"},
        "KSA_NAME": {"value": "ksa-x"},
        "OTHER": {"value": "no"},
        "MARKED": {"isSecret": True}}}
    sv = m.secret_variables(d)
    assert set(sv.keys()) == {"PLAIN_TOKEN", "DB_PWD", "API_BASE",
                              "KEY_VAULT", "DB_USER", "GSA_EMAIL",
                              "KSA_NAME", "MARKED"}
    assert sv["DB_USER"] == {"scope": "release", "secret": False,
                             "value": "usr"}
    assert sv["PLAIN_TOKEN"] == {"scope": "release", "secret": False,
                                 "value": "tok123"}
    assert sv["MARKED"]["secret"] is True
    assert sv["MARKED"]["value"] == ""


def test_secret_variables_stage_overrides_value():
    """Var en stage con valor distinto: primer scope gana salvo
    upgrade a secreta."""
    d = {"variables": {"TK_TOKEN": {"value": "release-val"}},
         "environments": [{"name": "QA", "variables":
                           {"TK_TOKEN": {"value": "stage-val"}}}]}
    sv = m.secret_variables(d)
    assert sv["TK_TOKEN"]["scope"] == "release"
    assert sv["TK_TOKEN"]["value"] == "release-val"
    # upgrade: misma var marcada secreta en stage → se queda secreta
    d2 = {"variables": {"TK_TOKEN": {"value": "release-val"}},
          "environments": [{"name": "QA", "variables":
                            {"TK_TOKEN": {"isSecret": True}}}]}
    sv2 = m.secret_variables(d2)
    assert sv2["TK_TOKEN"]["secret"] is True
    assert sv2["TK_TOKEN"]["value"] == ""


def test_merge_nonsecret_values_and_b64_data():
    """Valores reales: plano en stringData, base64 en data:."""
    import base64 as _b64
    text, newk, keep = m.merge_secret_yaml(
        None, "comp", ["API_KEY"], ["DB_PASS"],
        values={"API_KEY": "key-plain", "DB_PASS": "sup3r"})
    assert 'API_KEY: key-plain' in text
    enc = _b64.b64encode(b"sup3r").decode()
    data_tail = text.split("\ndata:")[1]
    assert f"DB_PASS: {enc}" in data_tail


def test_component_repo_name_skips_properties():
    repo = {"name": "properties"}
    assert m.component_repo_name(DEF, repo) == "my-comp"


def test_component_repo_name_no_git_artifact():
    """Sin artifact Git source → "" (el pipeline se omite)."""
    d = {"name": "fallback-comp-CD", "artifacts": []}
    assert m.component_repo_name(d, None) == ""
    d2 = {"name": "x-CD",
          "artifacts": [{"type": "Build",
                         "definitionReference": {}}]}
    assert m.component_repo_name(d2, None,
                                 [{"id": "a", "name": "x"}]) == ""


def test_component_repo_name_by_id_and_prefix():
    """2748: repository trae solo id → resolver via repos + prefijo
    del nombre de la def."""
    d = {"name": "cds-oms-businessunit-address-daily-dag-CD",
         "artifacts": [
             {"type": "Git",
              "definitionReference":
                  {"repository": {"id": "guid-props"}}},
             {"type": "Git",
              "definitionReference":
                  {"repository": {"id": "guid-comp"}}}]}
    props = {"id": "guid-props", "name": "properties"}
    repos = [{"id": "guid-props", "name": "properties"},
             {"id": "guid-comp",
              "name": "cds-oms-businessunit-address-daily"}]
    assert m.component_repo_name(d, props, repos) == \
        "cds-oms-businessunit-address-daily"


def test_component_repo_name_definition_name_and_alias():
    """Export real 2748: Git artifact con definition.name + alias."""
    d = {"name": "cds-oms-businessunit-address-daily-dag-CD",
         "artifacts": [
             {"type": "Git",
              "alias": "_cds-oms-businessunit-address-daily",
              "definitionReference":
                  {"definition":
                      {"id": "e4efb8ab",
                       "name": "cds-oms-businessunit-address-daily"}}},
             {"type": "Build",
              "alias": "_cds-oms-businessunit-address-daily-dag-CI",
              "definitionReference":
                  {"definition":
                      {"id": "21425",
                       "name": "cds-oms-businessunit-address"
                               "-daily-dag-CI"}}}]}
    props = {"id": "guid-props", "name": "properties"}
    assert m.component_repo_name(d, props, []) == \
        "cds-oms-businessunit-address-daily"


def test_component_repo_name_alias_fallback():
    """Solo alias disponible → '_<repo>' → '<repo>'."""
    d = {"name": "x-CD",
         "artifacts": [{"type": "Git",
                        "alias": "_my-comp",
                        "definitionReference": {}}]}
    assert m.component_repo_name(d, None, []) == "my-comp"


def test_component_repo_name_build_artifact_skipped():
    """Artifact Build con repository no cuenta — solo type Git."""
    d = {"name": "comp-CD",
         "artifacts": [{"type": "Build",
                        "definitionReference":
                            {"repository": {"id": "guid-b"}}}]}
    props = {"id": "guid-props", "name": "properties"}
    repos = [{"id": "guid-props", "name": "properties"},
             {"id": "guid-b", "name": "comp"}]
    assert m.component_repo_name(d, props, repos) == ""


# ── tasks_read_secret_yaml ────────────────────────────────────────────
def test_tasks_read_secret_yaml_hit():
    hits = m.tasks_read_secret_yaml(DEF)
    assert len(hits) == 1
    assert hits[0]["stage"] == "Production"
    assert hits[0]["task"] == "apply secrets"


def test_tasks_read_secret_yaml_none():
    d = {"environments": [{"name": "QA", "deployPhases":
         [{"workflowTasks": [{"name": "t",
                              "inputs": {"script": "ls"}}]}]}]}
    assert m.tasks_read_secret_yaml(d) == []


def test_tasks_read_secret_yml_variant():
    d = {"environments": [{"name": "QA", "deployPhases":
         [{"workflowTasks": [{"name": "t",
                              "inputs": {"file": "secret.yml"}}]}]}]}
    assert len(m.tasks_read_secret_yaml(d)) == 1


# ── stringdata_filled_keys ────────────────────────────────────────────
FILLED = """apiVersion: v1
kind: Secret
stringData:
  CON_VALOR: "secreto123"
  VACIO_DOBLE: ""
  VACIO_SIMPLE: ''
  NULL_VAL:
"""


def test_filled_keys_only_non_empty():
    assert m.stringdata_filled_keys(FILLED) == ["CON_VALOR"]


def test_filled_keys_empty_text():
    assert m.stringdata_filled_keys("") == []


# ── list_release_definitions ──────────────────────────────────────────
def test_list_release_definitions_pagination(monkeypatch):
    calls = {"n": 0}

    class _R:
        def __init__(self, val, tok=None):
            self._v = val
            self.headers = (
                {"x-ms-continuationtoken": tok} if tok else {})

        def raise_for_status(self):
            pass

        def json(self):
            return {"value": self._v}

    def fake_get(url, headers=None, params=None, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return _R([{"id": 1}], "tok2")
        return _R([{"id": 2}, {"id": 3}])

    monkeypatch.setattr(m.requests, "get", fake_get)
    defs = m.list_release_definitions("https://dev.azure.com/o",
                                      "p", {})
    assert [d["id"] for d in defs] == [1, 2, 3]
    assert calls["n"] == 2


# ── validate_vars incluye componente (columna REPOSITORIO) ────────────
def test_validate_vars_row_has_component(monkeypatch):
    monkeypatch.setattr(
        m, "get_file_content",
        lambda *a, **k: 'stringData:\n  A: "x"\n')
    ctxs = [{"def_id": 1, "name": "p", "component": "my-repo",
             "secret_vars": {"A": "release", "B": "release"},
             "task_hits": [], "files": {}}]
    rows = m.validate_vars("o", "p", {}, ctxs, "rid",
                           ["develop"], False)
    assert len(rows) == 2
    assert rows[0]["component"] == "my-repo"
    assert rows[0]["present"] is True     # A está en stringData
    assert rows[1]["present"] is False    # B falta


# ── export_results (patrón ExportManager → JSON+HTML en outcome/) ──────
def test_export_results_flat_and_call(monkeypatch):
    calls = {}

    class FakeMgr:
        def __init__(self, name, ver):
            calls["name"] = name
            calls["ver"] = ver

        def export_default(self, data, **kw):
            calls["data"] = data
            calls["kw"] = kw
            return {"json": "j.json", "html": "h.html"}

        def export_excel(self, data, sheet_name=None, **kw):
            calls["excel"] = {"data": data, "sheet": sheet_name}
            return "e.xlsx"

    monkeypatch.setattr(m, "EXPORT_MANAGER_AVAILABLE", True)
    monkeypatch.setattr(m, "ExportManager", FakeMgr)
    m.export_results(
        "report",
        [{"def_id": 1, "component": "repo", "missing": ["A", "B"],
          "files": {"develop": {}}, "secret_vars": {"A": "r"},
          "branch": "develop"}],
        "org", "proj", {"variables_en_yaml": "50.0%"})
    assert calls["name"] == "azdo_secret_yaml_report"
    # _flat: listas → csv, dicts internos fuera
    assert calls["data"] == [{"def_id": 1, "component": "repo",
                              "missing": "A, B", "branch": "develop"}]
    assert calls["kw"]["title"] == "Secret.yaml — report"
    assert calls["kw"]["summary"]["variables_en_yaml"] == "50.0%"
    assert calls["kw"]["project"] == "proj"
    # Excel por defecto con los mismos datos aplanados
    assert calls["excel"]["data"] == calls["data"]
    assert calls["excel"]["sheet"].startswith("secret_yaml_")


# ── coverage_report ───────────────────────────────────────────────────
def test_coverage_report(monkeypatch):
    calls = {}

    def fake_file(org, project, repo, path, branch, headers, debug):
        calls.setdefault(branch, 0)
        if branch == "develop":
            return FILLED
        return None  # qa/master sin archivo

    monkeypatch.setattr(m, "get_file_content", fake_file)
    ctxs = [{"def_id": 1, "name": "p1", "component": "my-comp",
             "secret_vars": {"CON_VALOR": "release",
                             "FALTANTE": "release"},
             "task_hits": [], "files": {}}]
    rows, summary = m.coverage_report(
        "org", "proj", {}, ctxs, "repo-id",
        ["develop", "qa", "master"], False)
    assert len(rows) == 3
    dev = next(r for r in rows if r["branch"] == "develop")
    assert dev["file"] is True
    assert dev["present"] == 1 and dev["filled"] == 1
    assert dev["missing"] == ["FALTANTE"]
    # resumen: 1/3 archivos, repo existe, pipeline no (falta qa/master)
    assert summary["archivos"] == 100.0 / 3
    assert summary["repositorios"] == 100.0
    assert summary["pipelines"] == 0.0
    # vars: CON_VALOR+FALTANTE ×3 ramas = 6 slots; 1 presente con valor
    assert summary["variables_en_yaml"] == 100.0 / 6
