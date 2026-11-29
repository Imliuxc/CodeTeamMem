from copy import deepcopy
import json
import pytest
from benchmark4.harness.stage_binding import ConfigView, declarations, chain
from benchmark4.harness.tests.test_v2_project import make_project


def test_undeclared_reads_fail_including_get():
    config = ConfigView({'qa': {}, 'stage3': {'smoke': 1}, 'history': {'other': 1}}, declarations(2))
    with pytest.raises(ValueError, match='undeclared'): config['stage3']
    with pytest.raises(ValueError, match='undeclared'): config.get('stage3', {})
    with pytest.raises(ValueError, match='undeclared'): config['history'].get('other')


def test_stage_chain_dependencies_and_tamper(tmp_path):
    project = make_project(tmp_path)
    original = deepcopy(project.config)
    before = chain(project)
    project.config['stage3']['smoke']['code_probe'] += 1
    changed = chain(project)
    assert before[2] == changed[2]
    assert before[3]['digest'] != changed[3]['digest']
    project.config = deepcopy(original)
    project.config['budgets']['stage5'] += 1
    assert chain(project)[2] == before[2]
    project.config = deepcopy(original)
    project.config['qa']['temperature'] += .1
    changed = chain(project)
    assert all(before[s]['digest'] != changed[s]['digest'] for s in (2, 3))
    project.config = original
    path = project.out/'stage_bindings.json'
    value = json.loads(path.read_text())
    value['2']['digest'] = 'tampered'
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='binding evidence'): project.assert_inputs()

