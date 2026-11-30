"""
Tests para el gate 'old_value' / 'when' en reglas de update.

Cubre:
- 'old_value' como precondición por campo (exacto, wildcards, ausente)
- Campos omitidos registrados en 'skipped' (no cuentan como cambio)
- 'when' como precondición ATÓMICA a nivel regla (todas las condiciones)
- Gate en fields de stages, artifacts y triggers (misma semántica)
- get_skipped() / get_skipped_count()
"""

import unittest
from .update_engine import UpdateEngine
from .models import Match, TemplateOptions


def _defn_with_task(inputs, task_name='kubectl apply', stage='Production'):
    return {
        'environments': [{
            'name': stage,
            'deployPhases': [{'workflowTasks': [
                {'name': task_name, 'inputs': dict(inputs)}]}],
        }],
        'variables': {},
    }


def _task_match(defn, stage='Production', task='kubectl apply'):
    obj = defn['environments'][0]['deployPhases'][0]['workflowTasks'][0]
    return Match(type='task', name=task, location='env[0]',
                 object=obj, stage_name=stage)


def _rules_task(fields, when=None, name='kubectl apply'):
    rule = {'name': name, 'fields': fields}
    if when:
        rule['when'] = when
    return {'tasks': [rule]}


SECRET_INPUTS = {
    'command': 'apply',
    'secretType': 'generic',
    'secretName': '$(artifact.name)',
    'secretArguments': '--from-literal=TU-SECRET=MuySecreto',
}

FIELDS_CLEAR = [
    {'path': 'inputs.secretType', 'new_value': ''},
    {'path': 'inputs.secretName', 'new_value': ''},
    {'path': 'inputs.secretArguments', 'new_value': ''},
]


class TestOldValueGate(unittest.TestCase):
    """old_value en fields = precondición por campo."""

    def _run(self, defn, fields, stage='Production'):
        eng = UpdateEngine(defn, [_task_match(defn, stage)],
                           _rules_task(fields), TemplateOptions())
        self.assertTrue(eng.apply_updates())
        return eng

    def test_old_value_match_updates(self):
        defn = _defn_with_task(SECRET_INPUTS)
        eng = self._run(defn, [
            {'path': 'inputs.secretArguments',
             'old_value': '--from-literal=TU-SECRET=MuySecreto',
             'new_value': ''}])
        self.assertEqual(len(eng.changes), 1)
        self.assertEqual(eng.changes[0]['new'], '')
        self.assertEqual(
            defn['environments'][0]['deployPhases'][0]
            ['workflowTasks'][0]['inputs']['secretArguments'], '')
        self.assertEqual(eng.get_skipped_count(), 0)

    def test_old_value_mismatch_skips(self):
        inputs = dict(SECRET_INPUTS,
                      secretArguments='--from-literal=OTRO=X')
        defn = _defn_with_task(inputs)
        eng = self._run(defn, [
            {'path': 'inputs.secretArguments',
             'old_value': '--from-literal=TU-SECRET=MuySecreto',
             'new_value': ''}])
        self.assertEqual(eng.get_changes_count(), 0)
        self.assertEqual(eng.get_skipped_count(), 1)
        s = eng.get_skipped()[0]
        self.assertEqual(s['reason'], 'old_value mismatch')
        self.assertEqual(s['field'], 'inputs.secretArguments')
        self.assertEqual(s['expected'], '--from-literal=TU-SECRET=MuySecreto')
        self.assertEqual(s['actual'], '--from-literal=OTRO=X')
        # valor intacto
        self.assertEqual(
            defn['environments'][0]['deployPhases'][0]
            ['workflowTasks'][0]['inputs']['secretArguments'],
            '--from-literal=OTRO=X')

    def test_old_value_wildcard(self):
        defn = _defn_with_task(SECRET_INPUTS)
        eng = self._run(defn, [
            {'path': 'inputs.secretArguments',
             'old_value': '--from-literal=TU-SECRET=*',
             'new_value': ''}])
        self.assertEqual(len(eng.changes), 1)

    def test_no_old_value_always_applies(self):
        """Backward compatible: sin old_value el campo siempre se actualiza."""
        inputs = dict(SECRET_INPUTS, secretArguments='cualquier cosa')
        defn = _defn_with_task(inputs)
        eng = self._run(defn, [
            {'path': 'inputs.secretArguments', 'new_value': ''}])
        self.assertEqual(len(eng.changes), 1)

    def test_old_value_missing_field_counts_as_empty(self):
        """Path inexistente evalúa como '' — old_value '' coincide."""
        inputs = dict(SECRET_INPUTS)
        inputs.pop('secretArguments')
        defn = _defn_with_task(inputs)
        eng = self._run(defn, [
            {'path': 'inputs.secretArguments', 'old_value': '',
             'new_value': 'x'}])
        self.assertEqual(len(eng.changes), 1)

    def test_old_value_missing_field_no_match_nonempty(self):
        inputs = dict(SECRET_INPUTS)
        inputs.pop('secretArguments')
        defn = _defn_with_task(inputs)
        eng = self._run(defn, [
            {'path': 'inputs.secretArguments', 'old_value': 'algo',
             'new_value': 'x'}])
        self.assertEqual(eng.get_changes_count(), 0)
        self.assertEqual(eng.get_skipped_count(), 1)


class TestWhenCondition(unittest.TestCase):
    """'when' = precondición atómica a nivel regla."""

    WHEN = [{'path': 'inputs.secretArguments',
             'equals': '--from-literal=TU-SECRET=MuySecreto'}]

    def _run(self, defn, when, stage='Production'):
        eng = UpdateEngine(defn, [_task_match(defn, stage)],
                           _rules_task(FIELDS_CLEAR, when=when),
                           TemplateOptions())
        self.assertTrue(eng.apply_updates())
        return eng

    def _inputs(self, defn):
        return (defn['environments'][0]['deployPhases'][0]
                ['workflowTasks'][0]['inputs'])

    def test_when_met_clears_all_fields(self):
        defn = _defn_with_task(SECRET_INPUTS)
        eng = self._run(defn, self.WHEN)
        self.assertEqual(len(eng.changes), 3)
        self.assertEqual(self._inputs(defn)['secretArguments'], '')
        self.assertEqual(self._inputs(defn)['secretName'], '')
        self.assertEqual(self._inputs(defn)['secretType'], '')

    def test_when_not_met_touches_nothing(self):
        """Atómico: la condición falla → ningún campo se modifica."""
        inputs = dict(SECRET_INPUTS,
                      secretArguments='--from-literal=OTRO=X')
        defn = _defn_with_task(inputs)
        eng = self._run(defn, self.WHEN)
        self.assertEqual(eng.get_changes_count(), 0)
        self.assertEqual(eng.get_skipped_count(), 1)
        self.assertEqual(eng.skipped[0]['reason'], 'when condition not met')
        # los 3 inputs intactos
        self.assertEqual(self._inputs(defn), inputs)

    def test_when_multiple_conditions_and(self):
        when = self.WHEN + [{'path': 'inputs.secretType',
                             'equals': 'generic'}]
        defn = _defn_with_task(SECRET_INPUTS)
        eng = self._run(defn, when)
        self.assertEqual(len(eng.changes), 3)

    def test_when_second_condition_fails(self):
        when = self.WHEN + [{'path': 'inputs.secretType',
                             'equals': 'dockerRegistry'}]
        defn = _defn_with_task(SECRET_INPUTS)
        eng = self._run(defn, when)
        self.assertEqual(eng.get_changes_count(), 0)
        self.assertEqual(self._inputs(defn), SECRET_INPUTS)

    def test_when_wildcard_equals(self):
        when = [{'path': 'inputs.secretArguments',
                 'equals': '--from-literal=TU-SECRET=*'}]
        defn = _defn_with_task(SECRET_INPUTS)
        eng = self._run(defn, when)
        self.assertEqual(len(eng.changes), 3)

    def test_when_dict_shorthand(self):
        """'when' también acepta un dict suelto (no lista)."""
        when = {'path': 'inputs.secretArguments',
                'equals': '--from-literal=TU-SECRET=MuySecreto'}
        defn = _defn_with_task(SECRET_INPUTS)
        eng = self._run(defn, when)
        self.assertEqual(len(eng.changes), 3)

    def test_no_when_always_applies(self):
        inputs = dict(SECRET_INPUTS, secretArguments='otro')
        defn = _defn_with_task(inputs)
        eng = self._run(defn, None)
        self.assertEqual(len(eng.changes), 3)


class TestGateInOtherScopes(unittest.TestCase):
    """El gate de old_value también aplica en fields de stage/artifact."""

    def test_stage_field_old_value_skips(self):
        defn = {'environments': [{'name': 'Prod', 'rank': 1,
                                  'owner': {'id': 'u1'}}],
                'variables': {}}
        match = Match(type='stage', name='Prod', location='env[0]',
                      object=defn['environments'][0], stage_name='Prod')
        rules = {'stages': [{'name': 'Prod', 'fields': [
            {'path': 'owner.id', 'old_value': 'OTRO', 'new_value': 'u2'}]}]}
        eng = UpdateEngine(defn, [match], rules, TemplateOptions())
        eng.apply_updates()
        self.assertEqual(eng.get_changes_count(), 0)
        self.assertEqual(eng.get_skipped_count(), 1)
        self.assertEqual(defn['environments'][0]['owner']['id'], 'u1')

    def test_artifact_field_old_value_applies(self):
        artifact = {'alias': 'app', 'definitionReference': {
            'branch': {'id': 'refs/heads/old'}}}
        defn = {'environments': [], 'artifacts': [artifact],
                'variables': {}}
        match = Match(type='artifact', name='app', location='art[0]',
                      object=artifact)
        rules = {'artifacts': [{'name': 'app', 'fields': [
            {'path': 'definitionReference.branch.id',
             'old_value': 'refs/heads/old',
             'new_value': 'refs/heads/new'}]}]}
        eng = UpdateEngine(defn, [match], rules, TemplateOptions())
        eng.apply_updates()
        self.assertEqual(len(eng.changes), 1)
        self.assertEqual(artifact['definitionReference']['branch']['id'],
                         'refs/heads/new')

    def test_trigger_field_old_value_skips(self):
        defn = {'environments': [], 'variables': {}, 'triggers': [{
            'triggerType': 'artifactSource',
            'triggerConfiguration': {'artifactName': 'app',
                                     'branch': 'old'}}]}
        rules = {'triggers': [{
            'action': 'update', 'triggerType': 'artifactSource',
            'artifactName': 'app',
            'fields': [{'path': 'branch', 'old_value': 'distinto',
                        'new_value': 'new'}]}]}
        eng = UpdateEngine(defn, [], rules, TemplateOptions())
        eng.apply_updates()
        self.assertEqual(eng.get_changes_count(), 0)
        self.assertEqual(defn['triggers'][0]['triggerConfiguration']
                         ['branch'], 'old')


if __name__ == '__main__':
    unittest.main()
