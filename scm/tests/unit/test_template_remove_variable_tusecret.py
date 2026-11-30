"""
Tests para el template pipe_cd_remove_variable_tuSecret.yaml.

Cubren:
- El template carga y pasa la validacion estructural.
- UpdateEngine remueve 'tuSecret' de definition.variables (scope release).
- Las variables de environments[].variables NO se tocan con scope release.
- Si la variable no existe, el remove es no-op (sin cambios).
"""

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "azdo"))

from pipeline_updater.template_parser import TemplateParser
from pipeline_updater.validator import TemplateValidator
from pipeline_updater.update_engine import UpdateEngine
from pipeline_updater.models import TemplateOptions

TEMPLATE_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "scm" / "templates" / "pipe_cd_remove_variable_tuSecret.yaml"
)


def _make_definition():
    return {
        'variables': {
            'tuSecret': {'value': 'abc', 'allowOverride': True, 'isSecret': True},
            'otraVar': {'value': 'x', 'allowOverride': False},
        },
        'environments': [
            {
                'name': 'QA',
                'variables': {'tuSecret': {'value': 'env'}},
            }
        ],
    }


def _engine(definition, update_rules):
    return UpdateEngine(definition, [], update_rules, TemplateOptions())


@pytest.fixture(scope='module')
def parser():
    return TemplateParser(str(TEMPLATE_PATH))


def test_template_loads_and_validates(parser):
    assert parser.validate()
    validator = TemplateValidator(parser.to_dict())
    assert validator.validate(), validator.get_errors()


def test_remove_tusecret_release_scope(parser):
    definition = _make_definition()
    engine = _engine(definition, parser.get_update_rules())

    assert engine.apply_updates()
    assert 'tuSecret' not in definition['variables']
    assert 'otraVar' in definition['variables']

    change = engine.get_changes()[0]
    assert change['type'] == 'variable_remove'
    assert change['name'] == 'tuSecret'
    assert change['scope'] == 'release'


def test_remove_does_not_touch_environment_scope(parser):
    """scope release no elimina variables de environments[].variables."""
    definition = _make_definition()
    engine = _engine(definition, parser.get_update_rules())
    engine.apply_updates()

    env_vars = definition['environments'][0]['variables']
    assert 'tuSecret' in env_vars


def test_remove_missing_variable_is_noop(parser):
    definition = _make_definition()
    del definition['variables']['tuSecret']
    engine = _engine(definition, parser.get_update_rules())

    assert engine.apply_updates()
    assert engine.get_changes_count() == 0
