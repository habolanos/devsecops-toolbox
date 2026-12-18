# -*- coding: utf-8 -*-
"""Tests unitarios de azdo_release_profile_generate (opción 56 azdo).

Sin red: se construyen releases fixture y se valida collect_context /
infer_profile / emit_yaml."""
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "azdo"))
import azdo_release_profile_generate as gen  # noqa: E402


# ═════════════════════════════════════════════════════════════════════════════
# Fixtures
# ═════════════════════════════════════════════════════════════════════════════
def _env(name, vars_=None, task_names=None, script="echo ok",
         secure_file=""):
    tasks = [
        {"name": t, "enabled": True,
         "inputs": {"script": script,
                    "secureFile": secure_file if "secure" in t.lower() else ""}}
        for t in (task_names or ["get file properties", "kubectl apply"])]
    return {"name": name, "variables": vars_ or {},
            "deployPhasesSnapshot": [{"workflowTasks": tasks}]}


def _rel(**over):
    rel = {
        "id": 65385, "name": "Release-44",
        "releaseDefinition": {
            "id": 1941,
            "name": "di-com-x-springboot-java-21-OMS-GCP-CD"},
        "variables": {
            "SECURE_FILE_NAME": {"value": "sa.json"},
            "cluster_name": {"value": "gke-prod"},
            "project_name": {"value": "proj-1"},
            "tuSecret": {"value": ""},
            "RELEASE_ID": {"value": "65385"}},
        "environments": [
            _env("Develop", {
                "artifact.nameSpace": {"value": "team"},
                "baseUrl": {"value": "https://dev"},
                "DB_PWD": {"value": "x", "isSecret": True}}),
            _env("QA", {
                "artifact.nameSpace": {"value": "team"},
                "baseUrl": {"value": "https://qa"},
                "DB_PWD": {"value": "x", "isSecret": True}}),
            _env("Production", {
                "artifact.nameSpace": {"value": "team"},
                "baseUrl": {"value": "https://prod"},
                "DB_PWD": {"value": "x", "isSecret": True},
                "serviceAccount": {"value": "sa-prod"}}),
            _env("SCM Inspection"),
            _env("Validator"),
            _env("Production-Rollback"),
            _env("Dispacher-oms"),
        ],
        "artifacts": [
            {"type": "Git", "alias": "_properties",
             "definitionReference": {
                 "repository": {"name": "props"},
                 "branch": {"id": "master"}}},
            {"type": "Build", "definitionReference": {
                "version": {"id": "7001"},
                "branch": {"id": "refs/pull/1/merge"}}}],
    }
    rel.update(over)
    return rel


def _ctx(rel=None):
    return gen.collect_context(rel or _rel())


# ═════════════════════════════════════════════════════════════════════════════
# collect_context
# ═════════════════════════════════════════════════════════════════════════════
class TestCollectContext:

    def test_functional_excludes_infra_stages(self):
        ctx = _ctx()
        assert ctx["functional"] == ["Develop", "QA", "Production"]
        for infra in ("SCM Inspection", "Validator",
                      "Production-Rollback", "Dispacher-oms"):
            assert infra not in ctx["functional"]

    def test_validator_stage_detected(self):
        assert _ctx()["validator_stage"] == "Validator"

    def test_validador_alias_detected(self):
        rel = _rel(environments=[_env("Develop"), _env("Validador")])
        assert _ctx(rel)["validator_stage"] == "Validador"

    def test_no_validator(self):
        rel = _rel(environments=[_env("Develop"), _env("QA")])
        ctx = _ctx(rel)
        assert ctx["validator_stage"] is None
        profile, _ = gen.infer_profile(ctx)
        assert not [c for c in profile["checks"]
                    if c["category"] == "validator"]

    def test_properties_artifact_detected(self):
        assert _ctx()["has_properties_art"] is True


# ═════════════════════════════════════════════════════════════════════════════
# profile_slug
# ═════════════════════════════════════════════════════════════════════════════
class TestProfileSlug:

    def test_distinctive_tokens(self):
        pid, rx = gen.profile_slug(
            "di-com-x-springboot-java-21-OMS-GCP-CD")
        assert pid == "springboot-java-21-oms-gcp"
        assert "springboot" in rx and "OMS" in rx and "GCP" in rx

    def test_fallback_last_tokens(self):
        pid, rx = gen.profile_slug("my-release-pipeline")
        assert pid  # no revienta, toma tokens de respaldo


# ═════════════════════════════════════════════════════════════════════════════
# infer_profile
# ═════════════════════════════════════════════════════════════════════════════
class TestInferProfile:

    def test_release_vars_become_not_empty_checks(self):
        profile, _ = gen.infer_profile(_ctx())
        names = {c["args"].get("name") for c in profile["checks"]
                 if c["source"] == "release_variable"}
        assert {"SECURE_FILE_NAME", "cluster_name", "project_name",
                "RELEASE_ID"} <= names

    def test_empty_release_var_goes_to_warnings_not_check(self):
        profile, warns = gen.infer_profile(_ctx())
        assert not [c for c in profile["checks"]
                    if c["args"].get("name") == "tuSecret"]
        assert any("tuSecret" in w for w in warns)

    def test_same_value_across_stages(self):
        """artifact.nameSpace = 'team' en los 3 funcionales →
        same_across_stages."""
        profile, _ = gen.infer_profile(_ctx())
        c = next(c for c in profile["checks"]
                 if c["args"].get("name") == "artifact.nameSpace")
        assert c["assert"]["operator"] == "same_across_stages"

    def test_different_values_become_not_empty_all(self):
        """baseUrl difiere por stage → not_empty_all (no same_across)."""
        profile, _ = gen.infer_profile(_ctx())
        c = next(c for c in profile["checks"]
                 if c["args"].get("name") == "baseUrl")
        assert c["assert"]["operator"] == "not_empty_all"

    def test_secret_name_var_becomes_is_secret_all(self):
        profile, _ = gen.infer_profile(_ctx())
        c = next(c for c in profile["checks"]
                 if c["args"].get("name") == "DB_PWD")
        assert c["assert"]["operator"] == "is_secret_all"
        assert c["rule"] == "RULE_1_SECRET"
        assert c["fix"]["action"] == "mark_secret"

    def test_partial_env_var_warns_no_check(self):
        """serviceAccount solo en Production → warning, no check."""
        profile, warns = gen.infer_profile(_ctx())
        assert not [c for c in profile["checks"]
                    if c["args"].get("name") == "serviceAccount"]
        assert any("serviceAccount" in w for w in warns)

    def test_validator_checks(self):
        profile, _ = gen.infer_profile(_ctx())
        val = [c for c in profile["checks"] if c["category"] == "validator"]
        assert len(val) == 4
        ops = {c["assert"]["operator"] for c in val}
        assert {"exists_any", "equals", "empty", "all_present"} == ops

    def test_common_tasks_become_present_in_all(self):
        profile, _ = gen.infer_profile(_ctx())
        tnames = {c["args"].get("task_name") for c in profile["checks"]
                  if c["assert"]["operator"] == "present_in_all"}
        assert {"get file properties", "kubectl apply"} <= tnames

    def test_inspection_rules_checks(self):
        profile, _ = gen.infer_profile(_ctx())
        ins = [c for c in profile["checks"]
               if c["source"] == "inspection_rules"]
        assert len(ins) == 3
        assert all(c["assert"]["operator"] == "no_violations" for c in ins)

    def test_match_rules(self):
        profile, _ = gen.infer_profile(_ctx())
        kinds = {list(m)[0] for m in profile["match"] if isinstance(m, dict)
                 for k in m if k in ("pipeline_name_regex",
                                     "variable_present", "has_stage_any",
                                     "artifact_kind",
                                     "release_variable_present")}
        assert "pipeline_name_regex" in kinds
        assert "has_stage_any" in kinds
        assert "artifact_kind" in kinds
        assert "release_variable_present" in kinds

    def test_require_stages(self):
        profile, _ = gen.infer_profile(_ctx())
        req = profile["require_stages"]
        assert req["any_of"] == [["Validator", "Validador"]]
        assert req["functional_min"] == 3

    def test_generated_from_metadata(self):
        profile, _ = gen.infer_profile(_ctx())
        gf = profile["profile"]["generated_from"]
        assert gf["release_id"] == 65385
        assert gf["definition_id"] == 1941
        assert gf["pipeline_name"].startswith("di-com")

    def test_warnings_in_metadata(self):
        profile, warns = gen.infer_profile(_ctx())
        assert profile["metadata"]["inference_warnings"] == warns

    def test_override_id_title(self):
        profile, _ = gen.infer_profile(
            _ctx(), profile_id="custom-id", title="Mi API")
        assert profile["profile"]["id"] == "custom-id"
        assert profile["profile"]["title"] == "Mi API"


# ═════════════════════════════════════════════════════════════════════════════
# emit_yaml
# ═════════════════════════════════════════════════════════════════════════════
class TestEmitYaml:

    def test_output_parses_and_keeps_schema(self, tmp_path):
        profile, _ = gen.infer_profile(_ctx())
        out = gen.emit_yaml(profile, tmp_path / "p.yaml")
        assert out.exists()
        text = out.read_text(encoding="utf-8")
        assert text.startswith("#")
        loaded = yaml.safe_load(text)
        assert loaded["profile"]["id"] == profile["profile"]["id"]
        assert len(loaded["checks"]) == len(profile["checks"])
        assert "match" in loaded and "require_stages" in loaded
