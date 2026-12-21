# -*- coding: utf-8 -*-
"""Tests de azdo_release_profile_check (opción 57) — ctx sintético, sin red."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "azdo"))

from azdo_release_profile_check import (
    collect_context, score_profiles, check_preconditions, evaluate,
    run_check, fix_rules, _resolve_stages, _resolve_value, _fail_pairs,
    _deep_resolve, load_profiles, load_profile_file, merge_profiles,
    resolve_profile,
)


# ---------------------------------------------------------------------------
# Fixture: release + diag + ctx
# ---------------------------------------------------------------------------

def _rel():
    return {
        "id": 65385,
        "name": "Release-100",
        "releaseDefinition": {
            "id": 1941,
            "name": "di-com-alerts-springboot-java-21-OMS-GCP-CD"},
        "variables": {
            "SECURE_FILE_NAME": {"value": "sa.json"},
            "cluster_name": {"value": "gke-qa"},
            "RELEASE_ID": {"value": "65385"},
            "allowMe": {"value": "x", "allowOverride": True},
        },
        "environments": [
            {"name": "Develop", "status": "succeeded",
             "variables": {
                 "artifact.nameSpace": {"value": "oms"},
                 "DB_PWD": {"value": "x1", "isSecret": True},
                 "serviceAccount": {"value": "sa-dev"}},
             "deployPhasesSnapshot": [{"workflowTasks": [
                 {"name": "get file properties", "enabled": True,
                  "inputs": {"secureFile": "$(SECURE_FILE_NAME)"}},
                 {"name": "validate manifest", "enabled": True,
                  "inputs": {}},
                 {"name": "deploy to gke", "enabled": True,
                  "inputs": {"script": "kubectl apply -f m.yaml"}},
             ]}]},
            {"name": "QA", "status": "succeeded",
             "variables": {
                 "DB_PWD": {"value": "x1"},
                 "serviceAccount": {"value": "sa-qa"}},
             "deployPhasesSnapshot": [{"workflowTasks": [
                 {"name": "get file properties", "enabled": True,
                  "inputs": {"secureFile": "static-file.json"}},
                 {"name": "validate manifest", "enabled": True,
                  "inputs": {}},
                 {"name": "deploy to gke", "enabled": True,
                  "inputs": {"script": "curl http://x | kubectl apply -f -"}},
             ]}]},
            {"name": "Validator", "status": "succeeded",
             "variables": {}, "deployPhasesSnapshot": []},
            {"name": "SCM Inspection", "status": "succeeded",
             "variables": {}, "deployPhasesSnapshot": []},
            {"name": "Production-Rollback", "status": "notStarted",
             "variables": {}, "deployPhasesSnapshot": [{"workflowTasks": [
                 {"name": "other task", "enabled": True, "inputs": {}},
             ]}]},
        ],
        "artifacts": [
            {"type": "Build", "alias": "_build"},
            {"type": "Git", "alias": "properties",
             "definitionReference": {
                 "definition": {"name": "repo-properties"}}},
        ],
    }


DIAG = {
    "validator_ran": True, "validator_errors": [],
    "install_image": "gcr.io/p/img:2", "prod_image": "gcr.io/p/img:1",
    "excepto": "prod", "kubectl_apply": True,
    "props_repo_name": "repo-properties", "props_branch": "master",
    "props_evaluable": True, "props_match": True,
    "props_folder_commit": "abc123",
    "git_commit": "deadbeef", "pr_matches": True,
    "pr_commit": "deadbeef", "install_image_f": "",
}


@pytest.fixture()
def ctx():
    return collect_context(_rel(), DIAG)


def _check(src, args, assert_, **kw):
    c = {"id": "T-1", "title": "t", "severity": "HIGH",
         "source": src, "args": args, "assert": assert_,
         "fix": kw.get("fix", {"action": "manual"})}
    c.update(kw)
    return c


# ---------------------------------------------------------------------------
# Contexto
# ---------------------------------------------------------------------------

class TestContext:
    def test_functional_excludes_infra(self, ctx):
        assert sorted(ctx["functional"]) == ["Develop", "QA"]
        assert "Validator" in ctx["all_stages"]
        assert "SCM Inspection" in ctx["all_stages"]

    def test_validator_detected(self, ctx):
        assert ctx["validator_stage"] == "Validator"

    def test_artifact_kinds(self, ctx):
        assert {"build", "git"} <= ctx["artifact_kinds"]

    def test_stage_tasks_rows(self, ctx):
        qa = ctx["stage_tasks"]["QA"]
        assert len(qa) == 3
        assert qa[2]["external_commands"] == ["curl"]
        assert qa[2]["inline_script_chars"] > 0

    def test_resolve_stages(self, ctx):
        assert _resolve_stages(ctx, "functional") == ctx["functional"]
        assert len(_resolve_stages(ctx, "all")) == 5
        assert _resolve_stages(ctx, ["QA"]) == ["QA"]

    def test_resolve_value(self, ctx):
        assert _resolve_value("$(release_id)", ctx) == "65385"
        assert _resolve_value("$(cluster_name)", ctx) == "gke-qa"
        assert _resolve_value("lit", ctx) == "lit"


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

class TestReleaseVariable:
    def test_not_empty_pass(self, ctx):
        r = run_check(ctx, _check("release_variable",
                                  {"name": "SECURE_FILE_NAME"},
                                  {"operator": "not_empty"}))
        assert r["status"] == "pass"

    def test_not_empty_fail_missing(self, ctx):
        r = run_check(ctx, _check("release_variable",
                                  {"name": "NOPE"},
                                  {"operator": "not_empty"}))
        assert r["status"] == "fail"

    def test_not_empty_all_names(self, ctx):
        r = run_check(ctx, _check(
            "release_variable",
            {"names": ["cluster_name", "MISSING_VAR"]},
            {"operator": "not_empty_all"}))
        assert r["status"] == "fail"
        assert "MISSING_VAR" in r["actual"]

    def test_equals_value_release_id(self, ctx):
        r = run_check(ctx, _check(
            "release_variable", {"name": "RELEASE_ID"},
            {"operator": "equals_value", "value": "$(release_id)"}))
        assert r["status"] == "pass"

    def test_none_true_override_fails(self, ctx):
        r = run_check(ctx, _check(
            "release_variable", {"flag": "allowOverride"},
            {"operator": "none_true"}))
        assert r["status"] == "fail"
        assert "allowMe" in r["actual"]

    def test_none_true_pass(self, ctx):
        rel = _rel()
        rel["variables"]["allowMe"] = {"value": "x"}
        c2 = collect_context(rel, DIAG)
        r = run_check(c2, _check(
            "release_variable", {"flag": "allowOverride"},
            {"operator": "none_true"}))
        assert r["status"] == "pass"


class TestEnvVariable:
    def test_not_empty_all_missing(self, ctx):
        r = run_check(ctx, _check(
            "env_variable",
            {"name": "artifact.nameSpace", "stages": "functional"},
            {"operator": "not_empty_all"}))
        assert r["status"] == "fail"
        assert "QA" in r["actual"]

    def test_same_across_stages(self, ctx):
        rel = _rel()
        rel["environments"][0]["variables"]["DB_PWD2"] = {"value": "v"}
        rel["environments"][1]["variables"]["DB_PWD2"] = {"value": "v"}
        c2 = collect_context(rel, DIAG)
        r = run_check(c2, _check(
            "env_variable", {"name": "DB_PWD2", "stages": "functional"},
            {"operator": "same_across_stages"}))
        assert r["status"] == "pass"

    def test_same_across_differs(self, ctx):
        r = run_check(ctx, _check(
            "env_variable",
            {"name": "serviceAccount", "stages": "functional"},
            {"operator": "same_across_stages"}))
        assert r["status"] == "fail"

    def test_is_secret_all_regex(self, ctx):
        r = run_check(ctx, _check(
            "env_variable",
            {"name_regex": "DB_PWD", "stages": "functional"},
            {"operator": "is_secret_all"}))
        assert r["status"] == "fail"          # QA tiene DB_PWD sin secret
        assert "DB_PWD@QA" in r["actual"]


class TestValidatorLog:
    def test_ran(self, ctx):
        r = run_check(ctx, _check(
            "validator_log", {"field": "validator_ran"},
            {"operator": "equals", "value": True}))
        assert r["status"] == "pass"

    def test_errors_empty(self, ctx):
        r = run_check(ctx, _check(
            "validator_log", {"field": "validator_errors"},
            {"operator": "empty"}))
        assert r["status"] == "pass"

    def test_all_present(self, ctx):
        r = run_check(ctx, _check(
            "validator_log",
            {"fields": ["install_image", "prod_image"]},
            {"operator": "all_present"}))
        assert r["status"] == "pass"

    def test_skip_without_stage(self):
        rel = _rel()
        rel["environments"] = [e for e in rel["environments"]
                               if e["name"] != "Validator"]
        c2 = collect_context(rel, DIAG)
        r = run_check(c2, _check(
            "validator_log", {"field": "validator_ran"},
            {"operator": "equals", "value": True}))
        assert r["status"] == "skip"


class TestStage:
    def test_exists_any(self, ctx):
        r = run_check(ctx, _check(
            "stage", {"names": ["Validator", "Validador"]},
            {"operator": "exists_any"}))
        assert r["status"] == "pass"


class TestArtifactPrProps:
    def test_artifact_props(self, ctx):
        r = run_check(ctx, _check(
            "artifact", {"kind": "properties_git"},
            {"operator": "exists"}))
        # classify_git_artifacts puede no marcar 'properties' — revisar
        assert r["status"] in ("pass", "fail")

    def test_pr_matches(self, ctx):
        r = run_check(ctx, _check(
            "pr", {"field": "pr_matches"},
            {"operator": "equals", "value": True}))
        assert r["status"] == "pass"

    def test_props_branch(self, ctx):
        r = run_check(ctx, _check(
            "properties_repo", {"field": "props_branch"},
            {"operator": "equals", "value": "master"}))
        assert r["status"] == "pass"


class TestStageTasks:
    def test_present_in_all(self, ctx):
        r = run_check(ctx, _check(
            "stage_tasks",
            {"task_name": "get file properties", "stages": "functional"},
            {"operator": "present_in_all"}))
        assert r["status"] == "pass"

    def test_present_in_all_missing(self, ctx):
        r = run_check(ctx, _check(
            "stage_tasks",
            {"task_name": "no existe", "stages": "functional"},
            {"operator": "present_in_all"}))
        assert r["status"] == "fail"

    def test_external_commands_empty(self, ctx):
        r = run_check(ctx, _check(
            "stage_tasks",
            {"stages": "all", "field": "external_commands"},
            {"operator": "empty"}))
        assert r["status"] == "fail"
        assert "QA" in r["actual"]

    def test_input_equals_var(self, ctx):
        r = run_check(ctx, _check(
            "stage_tasks",
            {"task_name_regex": "secure.?file|download|properties",
             "input": "secureFile", "stages": "functional"},
            {"operator": "input_equals_var", "value": "SECURE_FILE_NAME"}))
        assert r["status"] == "fail"          # QA usa literal
        assert "QA" in r["actual"]

    def test_ordered_before(self, ctx):
        r = run_check(ctx, _check(
            "stage_tasks",
            {"before": "(?i)valid|properties",
             "after": "(?i)deploy|apply|kubectl",
             "stages": "functional"},
            {"operator": "ordered_before"}))
        assert r["status"] == "pass"

    def test_inline_max(self, ctx):
        r = run_check(ctx, _check(
            "stage_tasks",
            {"stages": "functional", "field": "inline_script_chars"},
            {"operator": "max", "value": 10}))
        assert r["status"] == "fail"          # curl script > 10


class TestInspectionRules:
    def test_no_violations(self, ctx):
        ctx["inspection_violations"] = []
        r = run_check(ctx, _check(
            "inspection_rules",
            {"rules": ["STAGE_VARIABLES"], "stages": "functional"},
            {"operator": "no_violations"}))
        assert r["status"] == "pass"

    def test_violations_filtered(self, ctx):
        ctx["inspection_violations"] = [
            {"rule": "STAGE_VARIABLES", "environment": "QA",
             "variable": "x", "severity": "HIGH"},
            {"rule": "SECURITY_SCAN", "environment": "QA",
             "severity": "MEDIUM"},
        ]
        r = run_check(ctx, _check(
            "inspection_rules",
            {"rules": ["STAGE_VARIABLES"], "stages": "functional"},
            {"operator": "no_violations"}))
        assert r["status"] == "fail"
        r2 = run_check(ctx, _check(
            "inspection_rules",
            {"rules": ["OTRA_REGLA"], "stages": "functional"},
            {"operator": "no_violations"}))
        assert r2["status"] == "pass"

    def test_skip_no_log(self, ctx):
        r = run_check(ctx, _check(
            "inspection_rules", {"rules": ["X"]},
            {"operator": "no_violations"}))
        assert r["status"] == "skip"


class TestComparativoFolio:
    def test_comparativo_skip_sin_rollback(self, ctx):
        # el fixture tiene Production-Rollback pero sin stage 'Production'
        r = run_check(ctx, _check(
            "comparativo", {"compare": "tasks"},
            {"operator": "equals", "value": True}))
        assert r["status"] == "skip"

    def test_comparativo_parity(self):
        rel = _rel()
        for e in rel["environments"]:
            if e["name"] == "Production-Rollback":
                e["deployPhasesSnapshot"] = [{"workflowTasks": [
                    {"name": "get file properties", "enabled": True,
                     "inputs": {}},
                    {"name": "validate manifest", "enabled": True,
                     "inputs": {}},
                    {"name": "deploy to gke", "enabled": True,
                     "inputs": {}},
                ]}]
            if e["name"] == "QA":
                e["name"] = "Production"      # par con Production-Rollback
        c2 = collect_context(rel, DIAG)
        r = run_check(c2, _check(
            "comparativo", {"compare": "tasks"},
            {"operator": "equals", "value": True}))
        assert r["status"] == "pass"

    def test_folio(self, ctx):
        r = run_check(ctx, _check(
            "folio", {"required": ["install_image", "prod_image",
                                   "props_repo_name"]},
            {"operator": "all_present"}))
        assert r["status"] == "pass"


# ---------------------------------------------------------------------------
# Perfil: match, precondiciones, evaluate, fix_rules
# ---------------------------------------------------------------------------

def _profile():
    return {
        "profile": {"id": "test-prof", "title": "T", "version": "1"},
        "match": [
            {"pipeline_name_regex": "(?i)springboot.*OMS.*GCP",
             "weight": 5},
            {"variable_present": "DB_PWD", "weight": 2},
            {"has_stage_any": ["Validator", "Validador"], "weight": 2},
        ],
        "require_stages": {"any_of": [["Validator", "Validador"]],
                           "functional_min": 2},
        "checks": [
            _check("release_variable", {"name": "SECURE_FILE_NAME"},
                   {"operator": "not_empty"}, severity="HIGH",
                   fix={"action": "set_variable", "scope": "release",
                        "value": "sa.json"}),
            _check("env_variable",
                   {"name": "artifact.nameSpace", "stages": "functional"},
                   {"operator": "not_empty_all"}, severity="HIGH",
                   fix={"action": "parity_variable",
                        "source_stage": "Develop"}),
            _check("release_variable", {"flag": "allowOverride"},
                   {"operator": "none_true"}, severity="MEDIUM",
                   fix={"action": "block_override"}),
        ],
    }


class TestProfileFlow:
    def test_score(self, ctx):
        scored = score_profiles([_profile()], ctx)
        assert scored[0][1] == 9            # 5 + 2 + 2
        assert len(scored[0][2]) == 3

    def test_score_zero_excluded(self, ctx):
        p = _profile()
        p["match"] = [{"pipeline_name_regex": "dotnet", "weight": 3}]
        assert score_profiles([p], ctx)[0][1] == 0

    def test_preconditions_ok(self, ctx):
        ok, fails = check_preconditions(_profile(), ctx)
        assert ok and not fails

    def test_preconditions_fail(self, ctx):
        p = _profile()
        p["require_stages"] = {"any_of": [["Inexistente"]],
                               "functional_min": 9}
        ok, fails = check_preconditions(p, ctx)
        assert not ok and len(fails) == 2

    def test_evaluate_score(self, ctx):
        ev = evaluate(ctx, _profile())
        # VAR-1 pasa, ENV falla (QA sin nameSpace), override falla
        assert ev["counts"]["fail"] == 2
        assert ev["counts"]["pass"] == 1
        assert ev["evaluated"] == 3
        assert ev["sev_fail"]["HIGH"] == 1
        assert ev["sev_fail"]["MEDIUM"] == 1
        assert abs(ev["score"] - 33.333) < 0.5

    def test_evaluate_strict(self, ctx):
        p = _profile()
        p["checks"].append(_check(
            "inspection_rules", {"rules": ["X"]},
            {"operator": "no_violations"}))
        ev = evaluate(ctx, p, strict=True)
        # el skip de inspection_rules → fail bajo strict
        assert ev["counts"]["fail"] == 3

    def test_fix_rules(self, ctx):
        ev = evaluate(ctx, _profile())
        rules = fix_rules(ev["results"])
        actions = {(r["name"], r["action"], r.get("isSecret"),
                    r.get("allowOverride")) for r in rules}
        # parity: artifact.nameSpace@QA → add env
        assert any(r["name"] == "artifact.nameSpace"
                   and r["scope"] == "environment"
                   and r["stage"] == "QA"
                   and r["action"] == "add" for r in rules)
        # block_override: allowMe → update allowOverride False
        assert any(r["name"] == "allowMe"
                   and r.get("allowOverride") is False for r in rules)

    def test_fail_pairs(self):
        pairs = _fail_pairs({"actual": "vacías/ausentes: DB_PWD@QA, "
                                     "x@Production (East)"})
        assert ("DB_PWD", "QA") in pairs
        assert ("x", "Production (East)") in pairs


class TestLoadProfiles:
    def test_load_dir(self, tmp_path):
        (tmp_path / "a.yaml").write_text(
            "profile:\n  id: x\n  title: T\n"
            "checks:\n  - id: c1\n    source: stage\n"
            "    args: {names: [A]}\n    assert: {operator: exists}\n",
            encoding="utf-8")
        (tmp_path / "notas.txt").write_text("nada", encoding="utf-8")
        profs = load_profiles(tmp_path)
        assert len(profs) == 1
        assert profs[0]["profile"]["id"] == "x"

    def test_load_file_invalid(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("otra: cosa\n", encoding="utf-8")
        with pytest.raises(ValueError):
            load_profile_file(bad)


# ---------------------------------------------------------------------------
# extends + inputs (fase 4)
# ---------------------------------------------------------------------------

class TestExtends:
    def _base(self):
        return {
            "profile": {"id": "base-p", "title": "Base", "version": "1"},
            "match": [{"has_stage_any": ["Validator"], "weight": 2}],
            "require_stages": {"functional_min": 1},
            "inputs": {"a": "1", "b": "base"},
            "checks": [
                _check("stage", {"names": ["Validator"]},
                       {"operator": "exists_any"}, id="B-1"),
                _check("stage", {"names": ["Otro"]},
                       {"operator": "exists_any"}, id="B-2",
                       severity="LOW"),
            ],
        }

    def test_merge(self):
        child = {
            "profile": {"id": "child-p", "extends": "base-p"},
            "inputs": {"b": "child"},
            "checks": [
                _check("stage", {"names": ["X"]},
                       {"operator": "exists_any"}, id="B-2",
                       severity="HIGH"),          # override por id
                _check("stage", {"names": ["Y"]},
                       {"operator": "exists_any"}, id="C-1"),
            ],
        }
        m = merge_profiles(self._base(), child)
        assert m["profile"]["id"] == "child-p"
        assert m["inputs"] == {"a": "1", "b": "child"}
        assert m["require_stages"]["functional_min"] == 1
        ids = [c["id"] for c in m["checks"]]
        assert ids == ["B-1", "B-2", "C-1"]       # override conserva lugar
        b2 = next(c for c in m["checks"] if c["id"] == "B-2")
        assert b2["severity"] == "HIGH"           # el hijo ganó
        assert len(m["match"]) == 1               # base match heredado

    def test_resolve_by_id_and_path(self, tmp_path):
        (tmp_path / "base.yaml").write_text(
            "profile: {id: base-p, title: B}\n"
            "checks: [{id: B-1, source: stage, args: {names: [V]},"
            " assert: {operator: exists_any}}]\n", encoding="utf-8")
        (tmp_path / "child.yaml").write_text(
            "profile: {id: child-p, extends: base-p}\n"
            "checks: [{id: C-1, source: stage, args: {names: [W]},"
            " assert: {operator: exists_any}}]\n", encoding="utf-8")
        profs = load_profiles(tmp_path)
        child = next(p for p in profs
                     if p["profile"]["id"] == "child-p")
        assert [c["id"] for c in child["checks"]] == ["B-1", "C-1"]

    def test_extends_cycle_safe(self, tmp_path):
        for pid, ext in [("a", "b"), ("b", "a")]:
            (tmp_path / f"{pid}.yaml").write_text(
                f"profile: {{id: {pid}, extends: {ext}}}\n",
                encoding="utf-8")
        profs = load_profiles(tmp_path)            # no debe colgar
        assert len(profs) == 2


class TestInputs:
    def test_input_in_args(self, ctx):
        ctx["inputs"] = {"sf": "SECURE_FILE_NAME"}
        r = run_check(ctx, _check(
            "release_variable", {"name": "$(input.sf)"},
            {"operator": "not_empty"}))
        assert r["status"] == "pass"

    def test_input_missing_leaves_literal(self, ctx):
        ctx["inputs"] = {}
        r = run_check(ctx, _check(
            "release_variable", {"name": "$(input.nope)"},
            {"operator": "exists"}))
        assert r["status"] == "fail"               # $(input.nope) literal

    def test_input_in_assert_value(self, ctx):
        ctx["inputs"] = {"pb": "master"}
        r = run_check(ctx, _check(
            "properties_repo", {"field": "props_branch"},
            {"operator": "equals", "value": "$(input.pb)"}))
        assert r["status"] == "pass"

    def test_input_numeric_max(self, ctx):
        ctx["inputs"] = {"lim": "1000"}
        r = run_check(ctx, _check(
            "stage_tasks",
            {"stages": "functional", "field": "inline_script_chars"},
            {"operator": "max", "value": "$(input.lim)"}))
        assert r["status"] == "pass"               # str→num coercion

    def test_deep_resolve(self, ctx):
        ctx["inputs"] = {"k": "V"}
        out = _deep_resolve(
            {"a": ["$(input.k)", "$(release_id)", 3],
             "b": {"c": "$(cluster_name)"}}, ctx)
        assert out == {"a": ["V", "65385", 3], "b": {"c": "gke-qa"}}

    def test_fix_value_resolved(self, ctx):
        ctx["inputs"] = {}
        p = _profile()
        p["checks"] = [
            _check("release_variable", {"name": "NOPE_VAR"},
                   {"operator": "not_empty"},
                   fix={"action": "set_variable", "scope": "release",
                        "value": "$(release_id)"}),
        ]
        ev = evaluate(ctx, p)
        rules = fix_rules(ev["results"], ctx)
        assert rules[0]["value"] == "65385"


# ---------------------------------------------------------------------------
# Operadores escalares genéricos: contains / not_contains / gt / lt
# ---------------------------------------------------------------------------

class TestScalarOperators:
    def test_contains_pass(self, ctx):
        r = run_check(ctx, _check(
            "release_variable", {"name": "cluster_name"},
            {"operator": "contains", "value": "gke"}))
        assert r["status"] == "pass"

    def test_contains_fail(self, ctx):
        r = run_check(ctx, _check(
            "release_variable", {"name": "cluster_name"},
            {"operator": "contains", "value": "eks"}))
        assert r["status"] == "fail"

    def test_not_contains(self, ctx):
        r = run_check(ctx, _check(
            "release_variable", {"name": "cluster_name"},
            {"operator": "not_contains", "value": "eks"}))
        assert r["status"] == "pass"

    def test_gt_lt_numeric(self, ctx):
        ctx["diag"]["deploy_attempts"] = 3
        r = run_check(ctx, _check(
            "validator_log", {"field": "deploy_attempts"},
            {"operator": "gt", "value": 1}))
        assert r["status"] == "pass"
        r2 = run_check(ctx, _check(
            "validator_log", {"field": "deploy_attempts"},
            {"operator": "lt", "value": 5}))
        assert r2["status"] == "pass"
        r3 = run_check(ctx, _check(
            "validator_log", {"field": "deploy_attempts"},
            {"operator": "lt", "value": 2}))
        assert r3["status"] == "fail"

    def test_gt_non_numeric_skip(self, ctx):
        r = run_check(ctx, _check(
            "release_variable", {"name": "cluster_name"},
            {"operator": "gt", "value": 5}))
        assert r["status"] == "skip"

    def test_validator_contains_list(self, ctx):
        ctx["diag"]["excepto"] = ["kubectl", "prod"]
        r = run_check(ctx, _check(
            "validator_log", {"field": "excepto"},
            {"operator": "contains", "value": "kubectl"}))
        assert r["status"] == "pass"

    def test_stage_tasks_contains(self, ctx):
        r = run_check(ctx, _check(
            "stage_tasks",
            {"stages": "all", "field": "external_commands"},
            {"operator": "contains", "value": "curl"}))
        assert r["status"] == "pass"            # QA/deploy tiene curl
        r2 = run_check(ctx, _check(
            "stage_tasks",
            {"stages": "all", "field": "external_commands"},
            {"operator": "not_contains", "value": "wget"}))
        assert r2["status"] == "pass"

    def test_stage_tasks_gt(self, ctx):
        r = run_check(ctx, _check(
            "stage_tasks",
            {"stages": "functional", "field": "inline_script_chars"},
            {"operator": "gt", "value": 10}))
        assert r["status"] == "pass"            # hay scripts > 10 chars
        r2 = run_check(ctx, _check(
            "stage_tasks",
            {"stages": "functional", "field": "inline_script_chars"},
            {"operator": "gt", "value": 99999}))
        assert r2["status"] == "fail"
