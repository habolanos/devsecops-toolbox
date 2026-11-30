# -*- coding: utf-8 -*-
"""Tests para azdo_cd_variable_audit — parsers y clasificadores puros
(sin llamadas a la API de AzDO)."""

import pytest

from scm.azdo.azdo_cd_variable_audit import (
    BUILTIN_PREFIXES,
    _mask,
    classify_variables,
    collect_defined_vars,
    collect_used_refs,
    is_builtin_var,
    is_replacetokens_task,
    iter_env_tasks,
    release_variable_names,
    scan_logs_for_tokens,
    scan_refs_in_value,
)


# ═══════════════════════════════════════════════════════════════════════════════
# scan_refs_in_value
# ═══════════════════════════════════════════════════════════════════════════════

class TestScanRefs:
    def test_macro_ref(self):
        assert scan_refs_in_value("kubectl -n $(nameSpace)") == {"nameSpace"}

    def test_token_ref(self):
        assert scan_refs_in_value("name: #{artifact.name}#") == {"artifact.name"}

    def test_cond_var_ref(self):
        assert scan_refs_in_value("eq(variables['Deploy'], 'true')") == {"Deploy"}
        assert scan_refs_in_value('eq(variables["Flag"], 1)') == {"Flag"}

    def test_multiple_refs(self):
        refs = scan_refs_in_value("$(A) y #{B}# y variables['C']")
        assert refs == {"A", "B", "C"}

    def test_nested_dict_and_list(self):
        refs = scan_refs_in_value({
            "a": "$(X)",
            "b": ["#{Y}#", {"c": "variables['Z']"}],
        })
        assert refs == {"X", "Y", "Z"}

    def test_no_refs(self):
        assert scan_refs_in_value("plain text") == set()
        assert scan_refs_in_value(None) == set()
        assert scan_refs_in_value(42) == set()

    def test_strips_whitespace(self):
        assert scan_refs_in_value("$(  name  )") == {"name"}


# ═══════════════════════════════════════════════════════════════════════════════
# is_builtin_var
# ═══════════════════════════════════════════════════════════════════════════════

class TestBuiltinVars:
    @pytest.mark.parametrize("name", [
        "Release.Deployment.StartTime", "System.ArtifactsDirectory",
        "Agent.OS", "Build.BuildId", "Pipeline.Workspace",
        "Environment.Name", "Deployment.Group", "system.debug",
    ])
    def test_builtin_prefixes(self, name):
        assert is_builtin_var(name)

    @pytest.mark.parametrize("name", [
        "artifact.name", "branchConfig", "hpaMaxReplicas", "limit_cpu",
        "k8ManifestPath",
    ])
    def test_user_vars_not_builtin(self, name):
        assert not is_builtin_var(name)

    def test_empty(self):
        assert not is_builtin_var("")


# ═══════════════════════════════════════════════════════════════════════════════
# collect_defined_vars
# ═══════════════════════════════════════════════════════════════════════════════

GROUP_VARS = {
    10: {"name": "grp-shared", "vars": {"SHARED_KEY": "abc", "SEC": None}},
    20: {"name": "grp-env", "vars": {"ENV_KEY": "v2"}},
}


def _definition():
    return {
        "variables": {
            "branchConfig": {"value": "master", "allowOverride": False},
            "tuSecret": {"value": None, "isSecret": True},
        },
        "variableGroups": [10],
        "environments": [
            {
                "name": "QA",
                "variables": {"NODE_VERSION": {"value": "18"}},
                "variableGroups": [20],
                "deployPhases": [{
                    "deploymentInput": {"queueId": 100},
                    "workflowTasks": [
                        {"name": "Deploy", "inputs": {"ns": "$(nameSpace)"}},
                    ],
                }],
            },
            {
                "name": "Production",
                "variables": {},
                "deployPhases": [],
            },
        ],
    }


class TestCollectDefinedVars:
    def test_release_scope(self):
        rows = collect_defined_vars(_definition(), GROUP_VARS)
        rel = {r["name"]: r for r in rows if r["scope"] == "release"}
        assert rel["branchConfig"]["value"] == "master"
        assert rel["tuSecret"]["isSecret"] is True

    def test_environment_scope(self):
        rows = collect_defined_vars(_definition(), GROUP_VARS)
        env = [r for r in rows if r["scope"] == "environment:QA"]
        assert [r["name"] for r in env] == ["NODE_VERSION"]
        assert env[0]["value"] == "18"

    def test_group_scope_global_and_env(self):
        rows = collect_defined_vars(_definition(), GROUP_VARS)
        scopes = {r["name"]: r["scope"] for r in rows
                  if r["scope"].startswith("group:")}
        assert scopes["SHARED_KEY"] == "group:grp-shared"
        assert scopes["ENV_KEY"] == "group:grp-env@QA"
        # secreta en group → value None marcada isSecret
        sec = next(r for r in rows if r["name"] == "SEC")
        assert sec["isSecret"] is True

    def test_unknown_group_id_falls_back(self):
        d = {"variables": {}, "variableGroups": [999], "environments": []}
        rows = collect_defined_vars(d, GROUP_VARS)
        assert rows == []


# ═══════════════════════════════════════════════════════════════════════════════
# iter_env_tasks / collect_used_refs
# ═══════════════════════════════════════════════════════════════════════════════

class TestIterEnvTasks:
    def test_workflow_tasks_preferred(self):
        env = {"deployPhases": [{
            "deploymentInput": {"tasks": [{"name": "old"}]},
            "workflowTasks": [{"name": "new"}],
        }]}
        names = [t.get("name") for t, _ in iter_env_tasks(env)]
        assert names == ["new"]

    def test_deployment_input_fallback(self):
        env = {"deployPhases": [{
            "deploymentInput": {"tasks": [{"displayName": "old"}]},
        }]}
        names = [t.get("displayName") for t, k in iter_env_tasks(env)
                 if k == "deploymentInput.tasks"]
        assert names == ["old"]

    def test_no_phases(self):
        assert iter_env_tasks({"deployPhases": []}) == []


class TestCollectUsedRefs:
    def test_task_inputs(self):
        used = collect_used_refs(_definition())
        assert "namespace" in used
        assert used["namespace"]["locations"][0].startswith("QA › Deploy")

    def test_condition_refs(self):
        d = {"variables": {}, "environments": [{
            "name": "QA",
            "deployPhases": [{"workflowTasks": [{
                "name": "t", "inputs": {},
                "condition": "eq(variables['Flag'], 'true')",
            }]}],
        }]}
        used = collect_used_refs(d)
        assert "flag" in used
        assert "condition" in used["flag"]["locations"][0]

    def test_nested_var_refs(self):
        d = {"variables": {"CHAIN": {"value": "$(BASE)-suffix"}},
             "environments": []}
        used = collect_used_refs(d)
        assert "base" in used
        assert "variable:CHAIN" in used["base"]["locations"][0]

    def test_locations_capped(self):
        inputs = {f"i{k}": "$(X)" for k in range(20)}
        d = {"variables": {}, "environments": [{
            "name": "S",
            "deployPhases": [{"workflowTasks": [
                {"name": f"task{k}", "inputs": {f"i{k}": "$(X)"}}
                for k in range(20)]}],
        }]}
        used = collect_used_refs(d)
        assert len(used["x"]["locations"]) <= 8


# ═══════════════════════════════════════════════════════════════════════════════
# is_replacetokens_task
# ═══════════════════════════════════════════════════════════════════════════════

class TestReplaceTokensDetection:
    def test_by_task_id(self):
        t = {"taskId": "qetza.replacetokens.replacetokens-task.replacetokens@5",
             "name": "Tokens"}
        assert is_replacetokens_task(t)

    def test_by_task_def_name(self):
        t = {"task": {"name": "replacetokens-task"}, "name": "X"}
        assert is_replacetokens_task(t)

    def test_by_display_name(self):
        t = {"displayName": "Replace Tokens in manifest"}
        assert is_replacetokens_task(t)

    def test_not_tokenizer(self):
        assert not is_replacetokens_task({"name": "kubectl apply"})


# ═══════════════════════════════════════════════════════════════════════════════
# classify_variables
# ═══════════════════════════════════════════════════════════════════════════════

class TestClassify:
    def test_used_unused_group_unresolved(self):
        defined = [
            {"name": "USED", "scope": "release", "value": "1",
             "isSecret": False},
            {"name": "DEAD", "scope": "release", "value": "2",
             "isSecret": False},
            {"name": "GVAR", "scope": "group:g", "value": "3",
             "isSecret": False},
        ]
        used = {
            "used": {"name": "USED", "locations": ["QA › t › x"]},
            "ghost": {"name": "GHOST", "locations": ["QA › t › y"]},
            "system.debug": {"name": "System.Debug", "locations": ["z"]},
        }
        cls = classify_variables(defined, used, {"used"})

        assert [v["name"] for v in cls["used_vars"]] == ["USED"]
        assert cls["used_vars"][0]["in_release"] is True
        assert [v["name"] for v in cls["unused_vars"]] == ["DEAD"]
        assert [v["name"] for v in cls["group_unused_vars"]] == ["GVAR"]
        # GHOST no definida → unresolved; System.Debug es builtin → excluida
        assert [u["name"] for u in cls["unresolved_refs"]] == ["GHOST"]

    def test_case_insensitive_match(self):
        defined = [{"name": "BranchConfig", "scope": "release",
                    "value": "x", "isSecret": False}]
        used = {"branchconfig": {"name": "branchConfig",
                                 "locations": ["a"]}}
        cls = classify_variables(defined, used, set())
        assert cls["used_vars"][0]["used"] is True


# ═══════════════════════════════════════════════════════════════════════════════
# release_variable_names
# ═══════════════════════════════════════════════════════════════════════════════

class TestReleaseVarNames:
    def test_lowercased_set(self):
        rel = {"variables": {"A": {"value": "1"}, "b": {"value": "2"}}}
        assert release_variable_names(rel) == {"a", "b"}

    def test_empty(self):
        assert release_variable_names({}) == set()


# ═══════════════════════════════════════════════════════════════════════════════
# scan_logs_for_tokens
# ═══════════════════════════════════════════════════════════════════════════════

class TestScanLogs:
    def test_unrendered_token(self):
        logs = {"show manifest": "name: #{artifact.name}#\nkind: Deployment"}
        out = scan_logs_for_tokens(logs)
        kinds = {(t["token"], t["kind"], t["log"]) for t in out["unrendered"]}
        assert ("#{artifact.name}#", "token", "show manifest") in kinds

    def test_unrendered_macro_and_jinja(self):
        logs = {"task": "ns: $(nameSpace)\nx: {{ replicas }}"}
        out = scan_logs_for_tokens(logs)
        toks = {t["token"] for t in out["unrendered"]}
        assert "$(nameSpace)" in toks
        assert "{{replicas}}" in toks

    def test_builtin_macro_not_reported(self):
        logs = {"task": "dir: $(System.ArtifactsDirectory) ok"}
        out = scan_logs_for_tokens(logs)
        assert out["unrendered"] == []

    def test_variable_not_found(self):
        logs = {"replacetokens": "##[error]variable not found: 'MY_VAR'"}
        out = scan_logs_for_tokens(logs)
        assert {v["var"] for v in out["not_found"]} == {"MY_VAR"}

    def test_dedup_and_multiple_logs(self):
        logs = {
            "a": "#{x}#\n#{x}#",
            "b": "#{x}#\nvariable not found: V",
        }
        out = scan_logs_for_tokens(logs)
        # mismo token en 2 logs = 2 entradas; mismo token repetido en un log = 1
        assert len(out["unrendered"]) == 2
        assert len(out["not_found"]) == 1

    def test_empty_log(self):
        assert scan_logs_for_tokens({"t": ""}) == {
            "unrendered": [], "not_found": []}


# ═══════════════════════════════════════════════════════════════════════════════
# _mask
# ═══════════════════════════════════════════════════════════════════════════════

class TestMask:
    def test_secret(self):
        assert _mask({"isSecret": True, "value": "x"}) == "(secret)"

    def test_normal(self):
        assert _mask({"isSecret": False, "value": "abc"}) == "abc"

    def test_truncated(self):
        assert _mask({"value": "x" * 50}).endswith("...")

    def test_none(self):
        assert _mask({"value": None}) == ""
