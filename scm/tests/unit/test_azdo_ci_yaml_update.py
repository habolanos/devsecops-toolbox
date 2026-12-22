# -*- coding: utf-8 -*-
"""Tests de azdo_ci_yaml_update — transformación de YAMLs de pipelines CI."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "azdo"))

from azdo_ci_yaml_update import (
    remove_params_component_gap, set_harbor_project, transform,
    resolve_files, resolve_repo_root, _find_in_repo,
    build_commit_message, write_summary, main,
)


SIMPLE = """\
extends:
  template: framework.yml@archetype
  parameters:
    ${{ if or(eq(parameters.branchExecution, 'master'),eq(parameters.branchExecution, 'QA'),eq(parameters.branchExecution, 'develop')) }}:
      scArtifactRegistry: 'gcr-cds-wms-001-${{parameters.branchExecution}}'
    ${{ else }}:
      scArtifactRegistry: 'gcr-cds-wms-001-stag'
    component:
      framework: 'java' # (mandatory), type: string
      harborProject: 'wms' # (mandatory), type: string, set harbor project name
      apmAgent: 'none'
"""

NESTED = """\
extends:
  template: framework.yml@archetype
  parameters:
    ${{ if or(eq(parameters.branchExecution, 'QA'),eq(parameters.branchExecution, 'develop')) }}:
      scArtifactRegistry: 'ecr-cpl-aws-cds-acc-${{parameters.branchExecution}}-001'
    ${{ else }}:
      ${{ if startsWith(parameters.branchExecution, 'release') }}:
        scArtifactRegistry: 'ecr-cpl-aws-cds-acc-stag-001'
      ${{ else }}:
        scArtifactRegistry: ''

    component:
      framework: 'angular' # (mandatory)
      harborProject: 'wms' # (mandatory), type: string, set harbor project name
"""

EXPECTED_NESTED = """\
extends:
  template: framework.yml@archetype
  parameters:
    component:
      framework: 'angular' # (mandatory)
      harborProject: 'cadena_de_suministros' # (mandatory), type: string, set harbor project name
"""


class TestRemoveParamsComponentGap:
    def test_simple_if_else(self):
        new, removed = remove_params_component_gap(SIMPLE)
        assert "scArtifactRegistry" not in new
        assert "${{" not in new
        assert "parameters:\n    component:" in new
        assert removed == 4

    def test_nested_conditionals(self):
        new, removed = remove_params_component_gap(NESTED)
        assert "scArtifactRegistry" not in new
        assert "${{" not in new
        assert removed == 8            # 7 líneas + 1 en blanco

    def test_removes_commented_and_blank_too(self):
        text = ("  parameters:\n"
                "    #scArtifactRegistry: HarborProd-Cadena_de_Suministros\n"
                "\n"
                "    component:\n"
                "      a: 1\n")
        new, removed = remove_params_component_gap(text)
        assert new == "  parameters:\n    component:\n      a: 1\n"
        assert removed == 2

    def test_params_without_component_untouched(self):
        text = ("  parameters:\n"
                "    otherKey: 'b'\n"
                "    second: 'c'\n"
                "next:\n")
        new, removed = remove_params_component_gap(text)
        assert new == text
        assert removed == 0

    def test_component_nested_not_direct_child_untouched(self):
        # `component:` solo anidado (indent > primer hijo) → no remueve
        text = ("  parameters:\n"
                "    ${{ if eq(parameters.x, 'y') }}:\n"
                "      component:\n"
                "        a: 1\n")
        new, removed = remove_params_component_gap(text)
        assert new == text
        assert removed == 0

    def test_content_after_component_kept(self):
        text = ("  parameters:\n"
                "    junk: 1\n"
                "    component:\n"
                "      a: 1\n"
                "    otherParam: 'x'\n")
        new, removed = remove_params_component_gap(text)
        assert "junk" not in new
        assert "otherParam" in new
        assert removed == 1

    def test_multiple_parameters_blocks(self):
        text = ("a:\n"
                "  parameters:\n"
                "    junk: 1\n"
                "    component:\n"
                "      x: 1\n"
                "b:\n"
                "  parameters:\n"
                "    junk2: 2\n"
                "    component:\n"
                "      y: 2\n")
        new, removed = remove_params_component_gap(text)
        assert removed == 2
        assert "junk" not in new and "junk2" not in new


class TestSetHarborProject:
    def test_replaces_value_keeps_comment(self):
        new, n = set_harbor_project(SIMPLE, ["wms"], "cadena_de_suministros")
        assert n == 1
        assert "harborProject: 'cadena_de_suministros' # (mandatory)" in new

    def test_star_replaces_any_value(self):
        text = "      harborProject: 'ims' # c\n"
        new, n = set_harbor_project(text, ["*"], "x")
        assert n == 1
        assert "harborProject: 'x' # c" in new

    def test_star_skips_already_target(self):
        text = "      harborProject: 'x'\n"
        new, n = set_harbor_project(text, ["*"], "x")
        assert n == 0 and new == text

    def test_no_match(self):
        new, n = set_harbor_project(SIMPLE, ["ims"], "cadena_de_suministros")
        assert n == 0
        assert new == SIMPLE

    def test_unquoted_value(self):
        text = "      harborProject: wms\n"
        new, n = set_harbor_project(text, ["wms"], "x")
        assert n == 1
        assert "harborProject: 'x'" in new


class TestTransformAndFiles:
    def test_transform_full_expected(self):
        new, stats = transform(NESTED, True, True, ["*"],
                               "cadena_de_suministros")
        assert stats["params_removed"] == 8
        assert stats["harbor_set"] == 1
        assert new == EXPECTED_NESTED

    def test_transform_only_harbor(self):
        new, stats = transform(SIMPLE, False, True, ["wms"], "x")
        assert stats["params_removed"] == 0
        assert "scArtifactRegistry" in new
        assert "harborProject: 'x'" in new

    def test_resolve_files(self, tmp_path):
        (tmp_path / "a").mkdir()
        (tmp_path / "a" / "f.yml").write_text("x", encoding="utf-8")
        files = resolve_files("a/f.yml, missing.yml", tmp_path)
        assert files[0][0].name == "f.yml"
        assert files[1][1] == "missing.yml"

    def test_resolve_repo_root_sibling(self, tmp_path, monkeypatch):
        # ../repo y repo se resuelven como siblings del toolbox
        sibling = Path(__file__).resolve().parents[3] / "cds_pipelines-projects"
        if sibling.is_dir():
            got = resolve_repo_root("../cds_pipelines-projects")
            assert got == sibling.resolve()
        else:
            assert resolve_repo_root("/no/existe/xyz") is None

    def test_find_in_repo_variants(self, tmp_path):
        d = tmp_path / "GCP" / "Proyecto X"
        d.mkdir(parents=True)
        f = d / "wsinsumos-springboot-java21-GCP.yml"
        f.write_text("x", encoding="utf-8")
        # nombre exacto sin extensión
        assert _find_in_repo(tmp_path, "wsinsumos-springboot-java21-GCP") == f
        # con sufijo -CI que no existe en el nombre real
        assert _find_in_repo(tmp_path,
                             "wsinsumos-springboot-java21-GCP-CI") == f
        # path parcial existente lo resuelve resolve_files por nombre
        got = resolve_files("wsinsumos-springboot-java21-GCP-CI", tmp_path)
        assert got[0][0] == f
        # inexistente → queda sin resolver
        assert _find_in_repo(tmp_path, "nada-que-ver") is None

    def test_main_dry_run_and_apply(self, tmp_path, capsys):
        f = tmp_path / "p.yml"
        f.write_text(NESTED, encoding="utf-8")
        rc = main(["--files", "p.yml", "--repo-root", str(tmp_path)])
        assert rc == 0
        assert "scArtifactRegistry" in f.read_text()   # dry-run no escribe
        rc = main(["--files", "p.yml", "--repo-root", str(tmp_path),
                   "--apply"])
        assert rc == 0
        assert f.read_text() == EXPECTED_NESTED

    def test_main_interactive_prompts(self, tmp_path, monkeypatch):
        f = tmp_path / "p.yml"
        f.write_text(SIMPLE, encoding="utf-8")
        answers = iter([str(tmp_path), "p.yml"])
        monkeypatch.setattr("builtins.input", lambda *a, **k: next(answers))
        rc = main(["--apply"])
        assert rc == 0
        assert "scArtifactRegistry" not in f.read_text()

    def test_main_missing_file(self, tmp_path):
        rc = main(["--files", "nope.yml", "--repo-root", str(tmp_path)])
        assert rc == 0                                   # warning, no error


class TestCommitSummary:
    def test_build_commit_message(self):
        results = [
            {"file": "a.yml", "params_removed": 8, "harbor_set": 1},
            {"file": "b.yml", "params_removed": 4, "harbor_set": 0},
        ]
        msg = build_commit_message(results, True, True,
                                   "cadena_de_suministros")
        assert "scArtifactRegistry" in msg
        assert "harborProject='cadena_de_suministros'" in msg
        assert "en 2 archivo(s)" in msg
        assert "- a.yml (params -8, harbor 1)" in msg
        assert "- b.yml (params -4, harbor 0)" in msg

    def test_commit_message_only_harbor(self):
        results = [{"file": "a.yml", "params_removed": 0, "harbor_set": 1}]
        msg = build_commit_message(results, False, True, "x")
        assert "scArtifactRegistry" not in msg
        assert "harborProject='x'" in msg

    def test_write_summary(self, tmp_path):
        out = tmp_path / "sum.md"
        results = [{"file": "a.yml", "params_removed": 8, "harbor_set": 1}]
        write_summary(out, tmp_path, True, results, ["m.yml"], [],
                      "chore: msg")
        text = out.read_text(encoding="utf-8")
        assert "Modo: APLICADO" in text
        assert "`a.yml`" in text and "`m.yml`" in text
        assert "chore: msg" in text

    def test_main_writes_summary_and_commit(self, tmp_path, monkeypatch,
                                            capsys):
        monkeypatch.setenv("DEVSECOPS_OUTPUT_DIR", str(tmp_path / "outcome"))
        f = tmp_path / "p.yml"
        f.write_text(NESTED, encoding="utf-8")
        rc = main(["--files", "p.yml", "--repo-root", str(tmp_path)])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Comentario de commit sugerido" in out
        assert "harborProject='cadena_de_suministros'" in out
        md = list((tmp_path / "outcome").glob("ci_yaml_update_*.md"))
        assert len(md) == 1
        assert "chore(ci-yaml)" in md[0].read_text(encoding="utf-8")
