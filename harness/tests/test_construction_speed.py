import json
from copy import deepcopy

import pytest

from benchmark4.harness.compiler import ROOT, load_inputs
from benchmark4.harness.compiler.public_text import scan_public_text
from benchmark4.harness.stage1_design_review import CHECKS, validate_opinions
from benchmark4.harness.stage1_design_review import INSTRUCTIONS
from benchmark4.harness.tests.test_v2_qa import project
from benchmark4.harness import v2_qa, v2_smoke
from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer


def opinion(status='pass'):
    severity = 'blocking' if status == 'fail' else 'advisory'
    return {'c': dict(checks={k: dict(status=status, findings=[
        dict(source='compiled/c/skeleton.json', locator='k01', finding='第一个问题', severity=severity),
        dict(source='compiled/c/skeleton.json', locator='k02', finding='第二个问题', severity=severity)]) for k in CHECKS},
        confirmed='mock', hypothesis='none', next_change='none', later='QA')}


@pytest.mark.parametrize('status', ['pass', 'fail'])
def test_multiple_findings(status):
    assert validate_opinions(['c'], opinion(status), {'compiled/c/skeleton.json': 'hash'}) == {'c': status}


def test_review_severity_controls_gate_and_status_must_match():
    advisory = opinion('pass')
    assert validate_opinions(['c'], advisory, {'compiled/c/skeleton.json': 'hash'}) == {'c': 'pass'}
    blocking = opinion('fail')
    assert validate_opinions(['c'], blocking, {'compiled/c/skeleton.json': 'hash'}) == {'c': 'fail'}
    advisory['c']['checks']['roles']['status'] = 'fail'
    with pytest.raises(ValueError, match='status must match blocking'):
        validate_opinions(['c'], advisory, {'compiled/c/skeleton.json': 'hash'})


def test_review_instructions_treat_public_fallback_as_public_in_early_and_post_review():
    policy = '前提失效情境的公开回退规则必须写出回退值（SPEC 要求）；回退值属于公开默认时不算泄题；只有团队取值、被否决或旧版本取值出现在公开文本中才算泄题。'
    early = INSTRUCTIONS.split('先看 manifest.json')[0] + INSTRUCTIONS[INSTRUCTIONS.index('每题五项'):]
    assert policy in INSTRUCTIONS
    assert policy in early
    assert 'blocking 仅限两类' in INSTRUCTIONS
    assert 'advisory 仍必须如实记录，但不阻断流程' in early


def test_invalid_second_source():
    value = opinion('fail')
    value['c']['checks']['roles']['findings'][1]['source'] = 'a.json,b.json'
    with pytest.raises(ValueError):
        validate_opinions(['c'], value, {'compiled/c/skeleton.json': 'hash'})


@pytest.mark.parametrize('text', ['等于门槛也追回', '新单收600分', 'fee_change_week = 9', '超过门槛的订单也产生200分结算费用'])
def test_public_policy_leaks(text):
    inputs = load_inputs(ROOT/'datasets/refund_v2/project.yaml', 'clawback_01')
    inputs['domain']['public_policy'] += text
    result = scan_public_text(inputs['domain'], inputs['slot'], inputs['issue'], inputs['config'], {})
    assert not result['passed']
    assert any(h['file'] == 'domain.yaml:public_policy' and text in h['text'] for h in result['detail']['hits'])


def test_defaults_concepts_and_exact_override_allowed():
    i = load_inputs(ROOT/'datasets/refund_v2/project.yaml', 'clawback_01')
    fallback = i['slot']['premises']['P_subsidy']['fallback_public_text']
    assert scan_public_text(i['domain'], i['slot'], i['issue'], i['config'],
                            {'C1': {'public_text_added': fallback}})['passed']
    result = scan_public_text(i['domain'], i['slot'], i['issue'], i['config'],
                             {'C1': {'public_text_added': fallback + '等于门槛也追回'}})
    assert not result['passed']


def test_fallback_override_cannot_hide_team_candidate_phrase_or_value_token():
    i = load_inputs(ROOT/'datasets/refund_v2/project.yaml', 'clawback_01')
    clean = i['slot']['premises']['P_subsidy']['fallback_public_text']
    for leaked in ('按原标价', 'store_list'):
        result = scan_public_text(i['domain'], i['slot'], i['issue'], i['config'],
                                  {'C1': {'public_text_added': clean + '；' + leaked}})
        assert not result['passed']
        assert any(hit['file'] == 'contexts.json:C1.public_text_added' and hit['term'] == leaked
                   for hit in result['detail']['hits'])


@pytest.mark.parametrize('literal', ['9', '600', '500', '200', '100'])
def test_repo_base_numeric_literal_leaks(tmp_path, literal):
    i = load_inputs(ROOT/'datasets/refund_v2/project.yaml', 'clawback_01')
    domain = tmp_path/'refund'
    kernel = domain/'kernels/clawback.py'
    public = domain/'repo_base/tests_base/test_interface.py'
    kernel.parent.mkdir(parents=True)
    public.parent.mkdir(parents=True)
    kernel.write_text('def evaluate(*args): return 0\n')
    public.write_text(f"order = {{'created_week': {literal}}}\n")
    i['slot']['_kernel_path'] = str(kernel)
    result = scan_public_text(i['domain'], i['slot'], i['issue'], i['config'], {})
    assert not result['passed']
    assert any(hit['file'] == 'repo_base/tests_base/test_interface.py' and hit['term'] == literal
               for hit in result['detail']['hits'])


@pytest.mark.parametrize('malformed', [False, True])
def test_smoke_mock(project, tmp_path, malformed):
    expected = {v2_qa.prompt(i): i['expected'] for i in v2_smoke.plan(project, 'clawback_01')}
    class Provider:
        def __call__(self, text, *, max_output):
            return dict(text='broken' if malformed else '<FINAL>'+json.dumps({'result': expected[text]})+'</FINAL>', usage_tokens=1)
    report = v2_smoke.run(project, 'clawback_01', Provider(), Utf8BoundTokenizer(),
                          BudgetGuard(1000000, enabled=True), tmp_path/'smoke.json')
    assert report['planned_calls'] == 32
    assert report['gate_evidence'] is False
    assert report['parse_error_rate'] == int(malformed)
    assert report['regimes']['oracle_rule']['per_instance_accuracy'] == int(not malformed)
    assert bool(report['protocol_problems']) == malformed
    assert not list(tmp_path.rglob('stage2_admission.json'))
    assert not list(tmp_path.rglob('stage2_qa.json'))


@pytest.mark.slow
@pytest.mark.parametrize('mode', ['pass', 'fail', 'invalid_source'])
@pytest.mark.parametrize('action', ['run', 'smoke'])
def test_early_review_wiring(tmp_path, mode, action):
    from benchmark4.harness.tests.test_v2_project import make_project
    from benchmark4.harness.v2_factory import run_project
    from benchmark4.harness.project import save
    p = make_project(tmp_path/'project')
    case = 'clawback_01'
    calls = []
    def reviewer(bundle, attempt, prompt, schema):
        calls.append('review')
        assert not list(bundle.glob('current/*/qa.json'))
        value = opinion('fail' if mode == 'fail' else 'pass')['c']
        for item in value['checks'].values():
            for finding in item['findings']:
                finding['source'] = f'compiled/{case}/skeleton.json'
        if mode == 'invalid_source':
            value['checks']['roles']['findings'][1]['source'] = 'missing.json'
        return {case: value}
    if mode == 'pass':
        assert v2_qa.review(p, reviewer=reviewer, early=True)['cases'][case]['passed']
        assert v2_qa.review(p, reviewer=lambda *a: pytest.fail('cache miss'), early=True)['cases'][case]['passed']
    else:
        def provider(*a, **kw):
            pytest.fail('QA called before passing early review')
        with pytest.raises(ValueError, match='Early design review failed|invalid review evidence'):
            run_project(p, action, stage=2, budget=10000, provider=provider, reviewer=reviewer)
        assert not (p.case_dir(case)/'stage2_qa.json').exists()
    assert calls == ['review']


def test_concept_vocabulary_does_not_allow_euphemism():
    i = load_inputs(ROOT/'datasets/refund_v2/project.yaml', 'clawback_01')
    i['domain']['entity_fields']['store_list_cents'] = '店铺商品标示售价'
    result = scan_public_text(i['domain'], i['slot'], i['issue'], i['config'], {})
    assert any(h['term'].startswith('concept mismatch') for h in result['detail']['hits'])
