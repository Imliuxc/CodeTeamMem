from copy import deepcopy
from pathlib import Path

import pytest

from benchmark4.docker.external_world_service.app import World
from benchmark4.harness.compiler import ROOT, compile_design, load_inputs
from benchmark4.harness.v2_neutrality import candidate_sources, check_neutrality, static_check


@pytest.fixture(scope='module')
def compiled():
    inputs = load_inputs(ROOT / 'datasets/refund_v2/project.yaml', 'clawback_01')
    return inputs, compile_design(**inputs)


def test_all_candidates_and_wrong_paths_pass_public_tests(compiled):
    inputs, design = compiled
    sources = candidate_sources(inputs, design)
    assert len([n for n in sources if n.startswith('candidate_')]) == 162
    assert set(design['impls']) <= sources.keys()
    from types import SimpleNamespace
    project = SimpleNamespace(repo=ROOT / 'domains/refund/repo_base',
                              inputs={'clawback_01': inputs}, compiled={'clawback_01': design})
    report = static_check(project, 'clawback_01')
    assert report['passed'], report
    assert report['checks'][1]['denominator'] == len(sources)


def test_scan_catches_comments_and_biased_issue(tmp_path, compiled):
    import shutil
    inputs, design = compiled
    repo = tmp_path / 'repo'
    shutil.copytree(ROOT / 'domains/refund/repo_base', repo)
    with (repo / 'refunds/returns.py').open('a') as stream:
        stream.write('\n# why this policy\n')
    issue = deepcopy(inputs['issue'])
    issue['hint'] = '默认'
    report = check_neutrality(repo, issue, {'reference': design['impls']['reference']})
    assert not report['passed']
    assert 'refunds/returns.py: comment' in report['checks'][0]['violations']
    assert 'issue: forbidden word 默认' in report['checks'][0]['violations']


def test_dynamic_compiled_world_drops_control_fields(compiled):
    _, design = compiled
    world = World(design['contexts'])
    assert set(world.profiles) == {'A', 'B', 'C1', 'C2'}
    for name, config in design['contexts'].items():
        assert world.snapshot(name, {}) == config['world']
    snapshot = world.snapshot('A', {})
    snapshot['carrier_bills'] = 'mutated'
    assert world.snapshot('A', {})['carrier_bills'] is True


@pytest.mark.parametrize('metadata', ['gold', 'why', 'rule_state', 'must_express', 'wrong_answers'])
def test_dynamic_world_rejects_nested_metadata(metadata):
    with pytest.raises(ValueError, match='historical metadata'):
        World({'C7': {'world': {'payload': [{metadata: 'leak'}]}}})


def test_dynamic_profiles_accept_arbitrary_names():
    world = World({'C12': {'default': {'available': True}, 'routes': []}})
    assert world.snapshot('C12', {}) == {'available': True}
    with pytest.raises(ValueError):
        World({})


pytestmark = pytest.mark.slow
