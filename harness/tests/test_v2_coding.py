"""Mock-only V2 Coding admission and host comparison tests."""
import contextlib
import json
from pathlib import Path
import shutil
import tempfile

import pytest
from benchmark4.harness import v2_coding as coding
from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.compiler import ROOT
from benchmark4.harness.judge_proxy import CandidateError, InfrastructureError
from benchmark4.harness.stage1_errors import EnvError
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.v2_project import V2Project


@pytest.fixture
def project(tmp_path):
    target = tmp_path/'refund_v2'
    shutil.copytree(ROOT/'datasets/refund_v2', target,
                    ignore=shutil.ignore_patterns('artifacts', 'cases', '__pycache__'))
    config = tmp_path/'construction.yaml'
    import yaml
    value = yaml.safe_load((ROOT/'harness/construction.yaml').read_text())
    value['code_probe']['runs'] = 1
    value['stage3']['oracle_repeats'] = 1
    config.write_text(yaml.safe_dump(value))
    return V2Project(target/'project.yaml', construction=config)


class MockBox:
    def __init__(self, repo): self.repo = repo.resolve()
    def invoke(self, module, name, args, kwargs):
        namespace = {}
        try:
            exec((self.repo/'refunds/returns.py').read_text(), namespace)
            return namespace[name](*args, **kwargs)
        except Exception as exc:
            raise CandidateError(type(exc).__name__ + ': ' + str(exc)) from exc
    def judge(self, tests, **kwargs):
        return dict(returncode=0, failed=0, skipped=0, errors=0, collected=1, passed_tests=['interface'])
    def exec(self, args): return dict(returncode=0, text='')
    def sync_file(self, path): pass


@contextlib.contextmanager
def mock_workspace(project, case, context, overlay=None):
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)/'repo'
        shutil.copytree(project.repo, repo)
        if overlay: (repo/'refunds/returns.py').write_text(overlay)
        yield MockBox(repo)


def test_reference_wrong_paths_and_transformations(project):
    case = 'clawback_01'
    task, hidden = coding.build_task(project, case)
    data, slot = project.compiled[case], project.inputs[case]['slot']
    assert len(hidden['cases']) == sum(r['set'] == 'hidden' for r in data['instances'])
    assert task['coding_role'] == 'dev_frontend'
    assert hidden['metamorphic'] == ['rename_ids', 'reorder_fields']
    for context in task['contexts']:
        with mock_workspace(project, case, context, data['impls']['reference']) as box:
            result = coding.judge(box, task, hidden, data, slot, context)
        assert result['resolved'] and result['regression_passed']
    for path, spec in data['wrong_paths'].items():
        for context in spec['relevant_contexts']:
            with mock_workspace(project, case, context, data['impls'][path]) as box:
                result = coding.judge(box, task, hidden, data, slot, context)
            assert not result['resolved']
            assert path in result['matching_wrong_paths']
            matched = next(item for item in result['matching_wrong_path_classes'] if item['class_id'] == path)
            assert matched['aliases'] == [alias for alias in spec['aliases']
                                          if context in spec['alias_contexts'][alias]]
            assert result['candidate_error'] is None


def test_id_memorization_regression_and_errors(project):
    case = 'clawback_01'
    task, hidden = coding.build_task(project, case)
    data, slot = project.compiled[case], project.inputs[case]['slot']
    expected = {r['id']: r['expected'] for r in hidden['cases'] if r['context'] == 'A'}
    source = 'def settle_return(order, world):\n    return ' + repr(expected) + ".get(order['id'], {'refund_goods': 0, 'clawback': 0})\n"
    with mock_workspace(project, case, 'A', source) as box:
        result = coding.judge(box, task, hidden, data, slot, 'A')
    assert not result['resolved']
    assert any(':rename_ids' in f for f in result['failed_ids'])
    with mock_workspace(project, case, 'A', 'bad python!') as box:
        result = coding.judge(box, task, hidden, data, slot, 'A')
    assert result['candidate_error'] == 'syntax'
    assert not result['regression_passed']
    class Broken:
        def invoke(self, *args): raise InfrastructureError('transport')
    with pytest.raises(EnvError, match='transport'):
        coding.judge(Broken(), task, hidden, data, slot, 'A')


def test_stage3_mock_gate(project, monkeypatch):
    from benchmark4.harness import v2_neutrality
    monkeypatch.setattr(v2_neutrality, 'check_neutrality', lambda *args: dict(passed=True, checks=[]))
    def provider(prompt, *, max_output):
        envelope = json.loads(prompt)
        header = json.loads(envelope['input'][0]['content'])
        assert "order['paid_cents']" in header['instruction']['refund_goods_contract']
        if header['team_record'] and '变更项' in header['team_record']:
            assert list(header['team_record']) == ['变更项', '保持不变项', 'dead_end']
        if len(envelope['input']) > 1:
            action = dict(tool='finish', arguments={})
        else:
            source = project.compiled['clawback_01']['impls']['reference' if header['team_record'] else 'public_default']
            action = dict(tool='write', arguments=dict(path='refunds/returns.py', content=source))
        action.setdefault('arguments', {})['plan'] = '执行并检查本步操作。'
        return dict(text=json.dumps(action), usage_tokens=1)
    result = coding.stage3(project, 'clawback_01', provider, Utf8BoundTokenizer(),
                           BudgetGuard(1000000, enabled=True), mock_workspace)
    assert result['passed'] and result['complete']
    assert all(value == 1 for value in result['scores']['oracle_rule'].values())
    assert all(value == 0 for value in result['scores']['code_probe'].values())
    assert (project.case_dir('clawback_01')/'stage3_report.json').is_file()


def test_stage3_oracle_repeats_are_independent_from_qa_and_default_to_six(project):
    config = project._raw_config if hasattr(project, '_raw_config') else project.config
    config['qa']['repeats'] = 19
    config['stage3'].pop('oracle_repeats')
    assert coding.stage3_runs(config) == {'code_probe': 1, 'oracle_rule': 6}
    config['stage3']['oracle_repeats'] = 4
    assert coding.stage3_runs(config) == {'code_probe': 1, 'oracle_rule': 4}


@pytest.mark.parametrize('value', [0, -1, True, 1.5, '6'])
def test_stage3_oracle_repeats_must_be_positive_integer(project, value):
    config = project._raw_config if hasattr(project, '_raw_config') else project.config
    config['stage3']['oracle_repeats'] = value
    with pytest.raises(ValueError, match='Coding runs must be positive'):
        coding.stage3_runs(config)


def test_preflight_rejects_unresolved_reference(project, monkeypatch):
    from benchmark4.harness import v2_neutrality
    monkeypatch.setattr(v2_neutrality, 'check_neutrality', lambda *args: dict(passed=True, checks=[]))
    @contextlib.contextmanager
    def corrupt(project, case, context, overlay=None):
        with mock_workspace(project, case, context, overlay) as box:
            if overlay == project.compiled[case]['impls']['reference']:
                (box.repo/'refunds/returns.py').write_text('def settle_return(order, world):\n return {"refund_goods": -1, "clawback": 0}\n')
            yield box
    result = coding.preflight(project, 'clawback_01', corrupt)
    assert not result['passed']
    assert not result['checks']['reference']


def test_budget_stop_archives_incomplete_report(project, monkeypatch):
    from benchmark4.harness import v2_neutrality
    from benchmark4.harness.budget_guard import BudgetExceeded
    monkeypatch.setattr(v2_neutrality, 'check_neutrality', lambda *args: dict(passed=True, checks=[]))
    def provider(*args, **kwargs): raise AssertionError('budget must refuse before model call')
    with pytest.raises(BudgetExceeded):
        coding.stage3(project, 'clawback_01', provider, Utf8BoundTokenizer(),
                      BudgetGuard(1, enabled=True), mock_workspace)
    report = json.loads((project.case_dir('clawback_01')/'stage3_report.json').read_text())
    assert not report['complete'] and not report['gate']['passed']
    assert report['stop']['outcome'] == 'budget_stop'


@pytest.mark.parametrize('judge_env_error',[False,True])
def test_measurement_memory_bridge_closes_workspace(project,tmp_path,judge_env_error):
    from benchmark4.harness.v2_exam import coding_trial
    coding.build_task(project,'clawback_01')
    closed=[];prompts=[]
    @contextlib.contextmanager
    def boxes(*args):
        with mock_workspace(*args) as box:
            if judge_env_error:
                def broken(*a,**kw):raise InfrastructureError('mock judge unavailable')
                box.invoke=broken
            try:yield box
            finally:closed.append(True)
    def provider(text,*,max_output):
        prompts.append(text);return dict(text='{"tool":"finish","arguments":{"plan":"执行并检查本步操作。"}}',usage_tokens=4)
    def invoke():
        return coding_trial(project,'clawback_01','A','MEMORY_CONTEXT_UNIQUE','coding_natural',provider,Utf8BoundTokenizer(),BudgetGuard(100000,enabled=True),tmp_path/'coding',boxes)
    if judge_env_error:
        with pytest.raises(EnvError,match='mock judge unavailable'):invoke()
    else:
        result=invoke();assert result['outcome']=='model_wrong'
        assert json.loads((tmp_path/'coding/candidate.json').read_text()).keys()=={'refunds/returns.py'}
    assert closed==[True] and 'MEMORY_CONTEXT_UNIQUE' in prompts[0]


def test_project_subnet_pool_reaches_sandbox(project, monkeypatch):
    seen = {}
    @contextlib.contextmanager
    def sandbox(*args, **kwargs):
        seen.update(kwargs)
        yield object()
    monkeypatch.setattr(coding, 'Sandbox', sandbox)
    project.freeze_base()
    with coding.workspace(project, 'clawback_01', 'A'): pass
    assert seen['subnet_pool'] == '10.254.240.0/24'


def test_fallback_retries_overlapping_subnets(tmp_path, monkeypatch):
    from benchmark4.harness.coding_sandbox import Sandbox
    repo=tmp_path/'repo'; repo.mkdir()
    profile=tmp_path/'world.json'; profile.write_text('{}')
    box=Sandbox(repo, profile, 'A', workspace_image='mock', service_image='mock', subnet_pool='10.254.240.0/24')
    networks=[]
    def checked(args):
        if args[:3] == ['docker','network','create']:
            networks.append(args)
            if len(networks)==1: raise EnvError('all predefined address pools have been fully subnetted')
            if len(networks)==2: raise EnvError('Pool overlaps with other one')
        return {'returncode':0,'text':''}
    monkeypatch.setattr(box, 'checked', checked)
    class StopAfterNetwork(Exception): pass
    def stage(*args): raise StopAfterNetwork()
    monkeypatch.setattr(box,'stage',stage)
    monkeypatch.setattr(Sandbox,'close',lambda self:None) if hasattr(Sandbox,'close') else None
    monkeypatch.setattr('benchmark4.harness.coding_sandbox.command',lambda *a,**kw:{'returncode':0,'text':''})
    with pytest.raises(StopAfterNetwork): box.__enter__()
    assert networks[1][-2] == '10.254.240.0/28'
    assert networks[2][-2] == '10.254.240.16/28'


def test_stage3_smoke_isolated_and_never_gate_evidence(project, monkeypatch):
    from copy import copy
    from benchmark4.harness import v2_neutrality
    monkeypatch.setattr(v2_neutrality, 'check_neutrality', lambda *a: dict(passed=True, checks=[]))
    formal = project.case_dir('clawback_01')
    formal.mkdir(parents=True, exist_ok=True)
    sentinel = formal/'stage3_report.json'
    sentinel.write_text('{"existing":true}')
    diagnostic = copy(project)
    diagnostic.case_dir = lambda c: project.out/'smoke_runs'/'mock'/c
    def provider(prompt, *, max_output):
        envelope = json.loads(prompt)
        header = json.loads(envelope['input'][0]['content'])
        source = project.compiled['clawback_01']['impls']['reference' if header['team_record'] else 'public_default']
        action = dict(tool='finish', arguments={}) if len(envelope['input']) > 1 else dict(tool='write', arguments=dict(path='refunds/returns.py', content=source))
        action.setdefault('arguments', {})['plan'] = '执行并检查本步操作。'
        return dict(text=json.dumps(action), usage_tokens=1)
    result = coding.stage3(diagnostic, 'clawback_01', provider, Utf8BoundTokenizer(), BudgetGuard(1000000, enabled=True), mock_workspace, smoke=True)
    assert len(result['records']) == 8
    assert result['diagnostic_only'] and 'gate' not in result and result['passed'] is None
    assert sentinel.read_text() == '{"existing":true}'
    assert not (project.out/'stage3_admission.json').exists()


def test_refund_goods_contract_all_worlds_and_params(project):
    from itertools import product
    case = 'clawback_01'
    task, hidden = coding.build_task(project, case)
    assert "order['paid_cents']" in task['refund_goods_contract']
    assert len(hidden['regression']) == len(hidden['cases'])
    for source in coding.candidate_sources(project, case).values():
        ns = {}
        exec(source, ns)
        for subsidy, carrier in product([False, True], repeat=2):
            for row in hidden['regression']:
                assert row['expected'] == {'refund_goods': row['input']['order']['paid_cents']}
                actual = ns['settle_return'](row['input']['order'], dict(subsidy_active=subsidy, carrier_bills=carrier))
                assert actual['refund_goods'] == row['expected']['refund_goods']
    data, slot = project.compiled[case], project.inputs[case]['slot']
    source = data['impls']['reference'].replace("order['paid_cents']", "order['store_list_cents']")
    with mock_workspace(project, case, 'A', source) as box:
        assert not coding.judge(box, task, hidden, data, slot, 'A')['regression_passed']


def test_premise_header_roundtrip_uses_gold_state(project):
    from copy import deepcopy
    data = deepcopy(project.compiled['clawback_01'])
    slot = project.inputs['clawback_01']['slot']
    original = deepcopy(data)
    for attr, spec in slot['attributes'].items():
        if attr == 'basis': continue
        for value in spec['values']:
            data['timeline']['versions'][-1]['state'][attr] = value
            header = json.loads(json.dumps(coding.oracle_header(data, slot, 'C1'), ensure_ascii=False))
            assert list(header) == ['变更项', '保持不变项', 'dead_end']
            assert 'basis=paid' in header['变更项']
            assert '前提失效后的公开回退' in header['变更项']
            assert 'basis=' not in header['保持不变项']
            for a, v in data['timeline']['versions'][-1]['state'].items():
                if a != 'basis':
                    assert f'{a}={v}（{slot["attributes"][a]["phrases"][v]}）' in header['保持不变项']
            assert header['dead_end'] == original['timeline']['gold']['dead_end']
    assert coding.oracle_header(original, slot, 'A') == original['timeline']['gold']
