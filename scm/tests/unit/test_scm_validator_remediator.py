"""Tests para SCM Validator Remediator (opción 47 azdo)."""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import scm.azdo.tools as azdo_tools
from scm.azdo import scm_validator_remediator as vr


GUID = "215186c4-4e48-4666-8129-f87b84af02f6"

LOG_SECUREFILE = """2026-11-25T00:00:00Z ##[section]Starting: Download secure file
2026-11-25T00:00:01Z ##[error]Error: Input required: secureFile
2026-11-25T00:00:01Z ##[section]Finishing: Download secure file
"""

LOG_VSO_VARS = """2026-11-25T00:00:00Z --- TAREA 4: Obtener Release de Rollback ---
2026-11-25T00:00:01Z ##vso[task.logissue type=error;]Variable requerida vacía o nula: RELEASE_ID
2026-11-25T00:00:02Z ##[error]Bash exited with code '1'.
"""

LOG_CLONE = """2026-11-25T00:00:00Z ERROR: VALIDADOR_REPO_URL no configurado
2026-11-25T00:00:01Z ERROR: Fallo al clonar tras 3 intentos
"""

LOG_BENIGN_FATAL = """2026-11-25T00:00:00Z fatal: destination path '.' already exists and is not an empty directory.
"""

LOG_KUBECTL = """2026-11-25T00:00:00Z Error from server (NotFound): deployments.apps "ds-csc-useractivitysorm" not found
2026-11-25T00:00:01Z ##[error]The process '/usr/local/bin/kubectl' failed with exit code 1
"""

DEFINITION = {
    "name": "ds-csc-test-CD",
    "variables": {
        "GROUP_ID": {"value": "238"},
        "SECURE_FILE_NAME": {"value": ""},
        "artifact.nameSpace": {"value": "csc"},
    },
    "variableGroups": [198, 197, 332],
    "environments": [
        {"id": 1, "name": "Develop"},
        {"id": 29332, "name": "Validador", "variableGroups": [],
         "variables": {},
         "deployPhases": [{"workflowTasks": [
             {"name": "Download secure file", "refName": "sa",
              "taskId": "2a6ca863-f11d-4f4d-8c8f-a5e96e97e9a5",
              "inputs": {"secureFile": ""}},
             {"name": "Variables Job"},
         ]}]},
    ],
}

RELEASE = {
    "id": 64546, "name": "Release-1",
    "variables": {},
    "variableGroups": [{"id": 198}, {"id": 197}],
    "environments": [
        {"id": 344258, "name": "Validador",
         "variableGroups": [],
         "variables": {},
         "workflowTasks": [],
         "deployPhasesSnapshot": [{"workflowTasks": [
             {"name": "Download secure file", "refName": "sa",
              "taskId": "2a6ca863-f11d-4f4d-8c8f-a5e96e97e9a5",
              "inputs": {"secureFile": ""}},
         ]}]},
    ],
}

VGS = [
    {"id": 904, "name": "credenciales_validador",
     "variables": {"VALIDADOR_REPO_URL": {}, "PAT_REPO": {},
                   "PATS": {}, "API_VERSION": {}},
     "raw": {"id": 904, "name": "credenciales_validador",
             "type": "Vsts"}},
    {"id": 238, "name": "Git", "variables": {"PAT": {}}, "raw": {"id": 238}},
]

SECURE_FILES = [{"id": GUID, "name": "ar-sa-csc(CSC)-prod-001.json"},
                {"id": "aaaaaaaa-0000-0000-0000-000000000001",
                 "name": "gke-sa-wms(WMS)-prod-001.json"}]


def _v(rule, variable="", detail="", task="t", sev="HIGH"):
    return {"rule": rule, "severity": sev, "variable": variable,
            "detail": detail, "task": task, "tarea": ""}


def _ctx(**kw):
    ctx = {"stage": "Validador", "secure_files": SECURE_FILES,
           "variable_groups": VGS}
    ctx.update(kw)
    return ctx


class TestParseValidatorLog:
    def test_securefile_input_required(self):
        vs = vr.parse_validator_log(LOG_SECUREFILE, "Download secure file", 2)
        assert len(vs) == 1
        v = vs[0]
        assert v["rule"] == "VAL_SECUREFILE" and v["severity"] == "CRITICAL"
        assert v["variable"] == "secureFile" and v["attempt"] == 2

    def test_vso_logissue_y_tarea(self):
        vs = vr.parse_validator_log(LOG_VSO_VARS, "Validador Unified Script")
        reglas = {v["rule"] for v in vs}
        assert "VAL_MISSING_VAR" in reglas
        assert "VAL_TASK_FAILED" in reglas
        mv = next(v for v in vs if v["rule"] == "VAL_MISSING_VAR")
        assert mv["variable"] == "RELEASE_ID"
        assert mv["tarea"] == "TAREA 4: Obtener Release de Rollback"

    def test_repo_url_y_fallo_clonar(self):
        vs = vr.parse_validator_log(LOG_CLONE, "unified")
        reglas = {v["rule"] for v in vs}
        assert reglas == {"VAL_REPO_URL", "VAL_REPO_CLONE"}

    def test_fatal_already_exists_es_benigno(self):
        assert vr.parse_validator_log(LOG_BENIGN_FATAL, "unified") == []

    def test_fatal_authentication_es_clone(self):
        log = "fatal: Authentication failed for 'https://x'\n"
        vs = vr.parse_validator_log(log, "unified")
        assert vs[0]["rule"] == "VAL_REPO_CLONE"

    def test_deployment_not_found(self):
        vs = vr.parse_validator_log(LOG_KUBECTL, "Get imagen deployment")
        reglas = [v["rule"] for v in vs]
        assert "VAL_DEPLOY" in reglas
        dv = next(v for v in vs if v["rule"] == "VAL_DEPLOY")
        assert dv["variable"] == "ds-csc-useractivitysorm"

    def test_rollback_no_encontrado(self):
        log = ("##vso[task.logissue type=error;]No se encontró Release "
               "rollback para tag v1.2.3\n")
        vs = vr.parse_validator_log(log, "t")
        assert vs[0]["rule"] == "VAL_ROLLBACK"
        assert vs[0]["variable"] == "v1.2.3"

    def test_credenciales_git_vencidas(self):
        log = "##vso[task.logissue type=error;]Credenciales GIT vencidas\n"
        vs = vr.parse_validator_log(log, "t")
        assert vs[0]["rule"] == "VAL_GIT_CREDS"

    def test_warning_degrada_severidad(self):
        log = "##[warning]Error: Input required: secureFile\n"
        vs = vr.parse_validator_log(log, "t")
        assert vs[0]["severity"] == "MEDIUM"


class TestHelpers:
    def test_find_task_definicion(self):
        env = DEFINITION["environments"][1]
        t = vr.find_task(env, r"secure file", ref_name="sa")
        assert t["name"] == "Download secure file"

    def test_find_task_release_snapshot(self):
        env = RELEASE["environments"][0]
        t = vr.find_task(env, r"secure file", ref_name="sa")
        assert t["inputs"]["secureFile"] == ""

    def test_linked_vg_ids(self):
        assert vr._linked_vg_ids(DEFINITION, "Validador") == {198, 197, 332}

    def test_find_vg_for_vars_prefiere_validador(self):
        vgs = VGS + [{"id": 999, "name": "otro",
                      "variables": {"VALIDADOR_REPO_URL": {},
                                    "PAT_REPO": {}, "PATS": {}}}]
        g = vr.find_vg_for_vars(vgs, ["VALIDADOR_REPO_URL", "PAT_REPO",
                                      "PATS"])
        assert g["id"] == 904

    def test_resolve_secure_file_por_guid_arg(self):
        guid, name, note = vr.resolve_secure_file(
            _ctx(secure_file_arg=GUID), DEFINITION, "Validador", RELEASE)
        assert guid == GUID and name == "ar-sa-csc(CSC)-prod-001.json"

    def test_resolve_secure_file_desde_definicion(self):
        d = {"environments": [dict(DEFINITION["environments"][0]),
                              {"name": "Validador", "deployPhases": [
                                  {"workflowTasks": [
                                      {"name": "Download secure file",
                                       "refName": "sa",
                                       "inputs": {"secureFile": GUID}}]}]}],
             "variables": DEFINITION["variables"]}
        guid, name, note = vr.resolve_secure_file(
            _ctx(), d, "Validador", RELEASE)
        assert guid == GUID and "definición" in note

    def test_resolve_secure_file_sin_fuente(self):
        guid, name, note = vr.resolve_secure_file(
            _ctx(secure_files=[]), DEFINITION, "Validador", {})
        assert guid is None


class TestBuildActionables:
    def test_securefile_desde_definicion_a_release(self):
        """Def tiene GUID y release no → task_rule con el GUID."""
        d = {"name": "p", "variables": DEFINITION["variables"],
             "environments": [{"name": "Validador", "deployPhases": [
                 {"workflowTasks": [
                     {"name": "Download secure file", "refName": "sa",
                      "taskId": "2a6ca863-1",
                      "inputs": {"secureFile": GUID}}]}]}]}
        a = vr.build_actionables(
            d, [_v("VAL_SECUREFILE", "secureFile")],
            release=RELEASE, ctx=_ctx())
        assert a["task_rules"][0]["fields"][0]["new_value"] == GUID
        assert "release" in a["task_rules"][0]["note"]

    def test_securefile_ya_configurado_en_ambos(self):
        d = {"name": "p", "variables": {},
             "environments": [{"name": "Validador", "deployPhases": [
                 {"workflowTasks": [
                     {"name": "Download secure file", "refName": "sa",
                      "inputs": {"secureFile": GUID}}]}]}]}
        rel = {"environments": [{"name": "Validador",
                                 "deployPhasesSnapshot": [
                                     {"workflowTasks": [
                                         {"name": "Download secure file",
                                          "inputs": {"secureFile": GUID}}]}]}],
               "variables": {}}
        a = vr.build_actionables(d, [_v("VAL_SECUREFILE", "secureFile")],
                                 release=rel, ctx=_ctx())
        assert a["task_rules"] == []
        assert any("ya configurado" in m for m in a["manual"])

    def test_securefile_sin_resolucion_manual(self):
        a = vr.build_actionables(
            DEFINITION, [_v("VAL_SECUREFILE", "secureFile")],
            release=RELEASE, ctx=_ctx(secure_files=[]))
        assert a["task_rules"] == []
        assert any("secureFile" in m for m in a["manual"])

    def test_repo_url_vincula_vg_validador(self):
        a = vr.build_actionables(
            DEFINITION, [_v("VAL_REPO_URL", "VALIDADOR_REPO_URL"),
                         _v("VAL_PAT_REPO", "PAT_REPO")],
            release=RELEASE, ctx=_ctx())
        assert len(a["vg_rules"]) == 1
        vg = a["vg_rules"][0]
        assert vg["id"] == 904 and vg["action"] == "add"
        assert vg["scope"] == "release" and vg.get("group")

    def test_repo_url_vg_ya_vinculado_manual(self):
        d = dict(DEFINITION)
        d["variableGroups"] = [904]
        a = vr.build_actionables(
            d, [_v("VAL_REPO_URL", "VALIDADOR_REPO_URL"),
                _v("VAL_PAT_REPO", "PAT_REPO")],
            release=RELEASE, ctx=_ctx())
        assert a["vg_rules"] == []
        assert any("ya está vinculado" in m for m in a["manual"])

    def test_missing_var_con_valor(self):
        a = vr.build_actionables(
            DEFINITION, [_v("VAL_MISSING_VAR", "REGION")],
            values={"REGION": "us-central1"},
            release=RELEASE, ctx=_ctx())
        r = a["rules"][0]
        assert r["name"] == "REGION" and r["value"] == "us-central1"
        assert r["action"] == "add" and r["scope"] == "release"

    def test_missing_var_va_a_pending(self):
        a = vr.build_actionables(
            DEFINITION, [_v("VAL_MISSING_VAR", "REGION")],
            release=RELEASE, ctx=_ctx())
        assert "REGION" in a["pending"]
        assert a["rules"] == []

    def test_missing_var_provista_por_vg_suelto(self):
        vgs = VGS + [{"id": 555, "name": "GCP", "raw": {"id": 555},
                      "variables": {"GCP_PROJECT_ID": {}}}]
        a = vr.build_actionables(
            DEFINITION, [_v("VAL_MISSING_VAR", "GCP_PROJECT_ID")],
            release=RELEASE, ctx=_ctx(variable_groups=vgs))
        assert a["vg_rules"][0]["id"] == 555

    def test_missing_var_provista_por_vg_vinculado_manual(self):
        d = dict(DEFINITION)
        d["variableGroups"] = [238]
        a = vr.build_actionables(
            d, [_v("VAL_MISSING_VAR", "PAT")],
            release=RELEASE, ctx=_ctx())
        assert a["vg_rules"] == []
        assert any("la provee el VG" in m for m in a["manual"])

    def test_missing_var_varias_en_una_linea(self):
        a = vr.build_actionables(
            DEFINITION, [_v("VAL_MISSING_VAR", "REGION, PROJECT_ID")],
            values={"REGION": "r", "PROJECT_ID": "p"},
            release=RELEASE, ctx=_ctx())
        names = {r["name"] for r in a["rules"]}
        assert names == {"REGION", "PROJECT_ID"}

    def test_missing_var_remove(self):
        d = dict(DEFINITION)
        d["variables"] = dict(DEFINITION["variables"],
                              LEGACY={"value": "x"})
        a = vr.build_actionables(
            d, [_v("VAL_MISSING_VAR", "LEGACY")],
            removes={"LEGACY"}, release=RELEASE, ctx=_ctx())
        r = a["rules"][0]
        assert r["action"] == "remove" and r["name"] == "LEGACY"

    def test_missing_var_remove_inexistente_es_manual(self):
        a = vr.build_actionables(
            DEFINITION, [_v("VAL_MISSING_VAR", "LEGACY")],
            removes={"LEGACY"}, release=RELEASE, ctx=_ctx())
        assert a["rules"] == []
        assert any("ya ausente" in m for m in a["manual"])

    def test_deploy_notfound_es_manual(self):
        a = vr.build_actionables(
            DEFINITION, [_v("VAL_DEPLOY", "my-deploy", task="kubectl")],
            release=RELEASE, ctx=_ctx())
        assert a["rules"] == [] and a["task_rules"] == []
        assert any("VAL_DEPLOY" in m for m in a["manual"])


class TestTemplates:
    def test_template_definicion(self, tmp_path):
        rules = [{"name": "X", "action": "add", "scope": "release",
                  "value": "1", "allowOverride": False}]
        task_rules = [{"name": "Download secure file",
                       "fields": [{"path": "inputs.secureFile",
                                   "new_value": GUID}]}]
        vg_rules = [{"id": 904, "name": "g", "action": "add",
                     "scope": "release", "group": {"id": 904}}]
        p = vr.generate_template(rules, task_rules, vg_rules, "3147",
                                 "pipe", "Validador", out_dir=tmp_path)
        tpl = yaml.safe_load(p.read_text(encoding="utf-8"))
        assert tpl["update"]["variables"][0]["name"] == "X"
        assert tpl["update"]["tasks"][0]["fields"][0]["new_value"] == GUID
        vgs = tpl["update"]["variable_groups"]
        assert vgs[0]["id"] == 904 and "group" not in vgs[0]
        assert tpl["search"]["tasks"][0]["stage"] == "Validador"
        assert "note" not in tpl["update"]["variables"][0]

    def test_template_release_scopes(self, tmp_path):
        rules = [
            {"name": "G", "action": "add", "scope": "release",
             "value": "1"},
            {"name": "E", "action": "update", "scope": "environment",
             "stage": "Validador", "value": "2"},
        ]
        vg_rules = [{"id": 904, "name": "g", "action": "add",
                     "scope": "release",
                     "group": {"id": 904, "name": "g"}}]
        p = vr.generate_release_template(
            rules, [], vg_rules, "64546", "Validador", out_dir=tmp_path)
        tpl = yaml.safe_load(p.read_text(encoding="utf-8"))
        assert tpl["release"]["ids"] == ["64546"]
        names_g = [v["name"] for v in tpl["update"]["global_vars"]]
        names_e = [v["name"] for v in tpl["update"]["env_vars"]]
        assert names_g == ["G"] and names_e == ["E"]
        sv = tpl["search"]["variables"]
        assert sv == [{"name": "E", "scope": "env"}]
        # Los variable groups NO van al release: la API no permite
        # modificarlos en una instancia ya creada (VS403016/VS403023)
        assert "variable_groups" not in tpl["update"]
        assert tpl["search"]["stages"] == [{"name": "Validador"}]


class TestReleaseEngine:
    """Regresión del engine opción 42 sobre release existente."""

    @staticmethod
    def _engine():
        import scm.azdo.pipeline_cd_update_release.pipeline_cd_update_release \
            as ur
        return ur

    def test_vg_rule_reporta_error_y_no_toca_payload(self):
        ur = self._engine()
        release = {"id": 1, "variables": {},
                   "variableGroups": [{"id": 198}],
                   "environments": [{"name": "Validador",
                                     "variableGroups": [],
                                     "variables": {}}]}
        payload, changes = ur.build_patch_payload(
            release, ["X=1"], [], False, "", None, None, ["Validador"],
            None, None, "", None, None,
            [{"id": 904, "action": "add", "scope": "release"}])
        # Los VG no se pueden tocar en un release existente: no entran al
        # payload (un PUT con ellos tiraría TODO el update con 400)
        assert "variableGroups" not in payload
        assert "environments" not in payload
        vg_err = [c for c in changes if c.get("type") == "variable_group"]
        assert len(vg_err) == 1 and "error" in vg_err[0]
        assert "no modificables" in vg_err[0]["error"]
        # El cambio válido sí se aplica
        assert payload["variables"]["X"]["value"] == "1"

    def test_load_template_value_null_a_vacio(self, tmp_path):
        ur = self._engine()
        tpl = {
            "metadata": {"name": "t"},
            "release": {"ids": ["1"]},
            "update": {"global_vars": [{"name": "PEND", "value": None}],
                       "env_vars": [{"name": "E", "stage": "S",
                                     "value": None}]},
        }
        p = tmp_path / "t.yaml"
        p.write_text(yaml.safe_dump(tpl), encoding="utf-8")
        parsed = ur.load_template(str(p))
        assert parsed["global_vars"] == ["PEND="]
        assert parsed["env_vars"] == ["S,E="]


class TestToolsRegistration:
    def test_opcion_52_registrada(self):
        t = azdo_tools.TOOLS["52"]
        assert t["path"] == "scm_validator_remediator.py"
        assert t["status"] == "ready"
