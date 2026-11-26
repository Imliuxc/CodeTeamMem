"""Stage 1 regression tests: synthetic evidence only; no model or Docker."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

from benchmark4.harness.budget_guard import BudgetGuard, BudgetExceeded
from benchmark4.harness.common import read, write
from benchmark4.harness.factory import Factory, Stage1Runner, artifact_runner, CircuitOpen
from benchmark4.harness.run_qa_calibration import (
    calibrate_stage1, parse_exact, stage1_config, verify_stage1_report)
from benchmark4.harness.stage1_errors import EvidenceInsufficient, CalibrationFailed
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.validate_seed import validate

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def recipe():
    return read(ROOT/'seeds/C02_promo_shipping_refund.yaml')


class Plan:
    def __init__(self, seed, overrides=None):
        self.seed, self.overrides, self.calls = seed, overrides or {}, 0

    def __call__(self, prompt, *, max_output):
        i = self.calls
        self.calls += 1
        anchor, context = ('B0','B1','B2')[i//9], 'ABC'[(i % 9)//3]
        correct = anchor == 'B2' or (anchor == 'B1' and context != 'C')
        answer = self.seed['qa']['expected'][context] if correct else {
            k: {} if kind == 'string_int_map' else []
            for k, kind in self.seed['qa']['output_schema'].items()}
        return {'text': self.overrides.get(i, json.dumps(answer)), 'usage_tokens': 1}


def report(seed, overrides=None, *, config=None):
    return calibrate_stage1(seed, Plan(seed, overrides), Utf8BoundTokenizer(),
                            BudgetGuard(150000, enabled=True), config=config)


@pytest.mark.parametrize('indices,expected', [
    ([0], 'PASSED'),                    # B0 worst case 1/3 still allowed
    ([0,1], 'EVIDENCE_INSUFFICIENT'),    # B0 worst case 2/3
    (list(range(9)), 'EVIDENCE_INSUFFICIENT'),
    ([15,16], 'PASSED'),                # B1_C worst case 2/3 vs B2_C=1
    ([15,16,17], 'EVIDENCE_INSUFFICIENT'),
    ([18], 'PASSED'),                   # B2 parse errors do not fake a low negative control
    (list(range(27)), 'FAILED'),        # ordinary gate itself fails: old category remains
])
def test_negative_control_worst_case(recipe, indices, expected):
    value = report(recipe, {i:'invalid JSON' for i in indices})
    assert value['status'] == expected
    assert value['passed'] is (expected == 'PASSED')
    assert value['complete'] and value['denominator_per_cell'] == 3
    assert value['outcomes']['parse_error'] == len(indices)


def test_b1_c_worst_case_uses_actual_b2_c(recipe):
    value = report(recipe, {15:'invalid', 24:json.dumps({'charges':[]})})
    assert value['scores']['B2']['C'] == 2/3
    assert value['status'] == 'PASSED'  # 1/3 + 1/3 == 2/3
    value = report(recipe, {15:'invalid',16:'invalid',24:json.dumps({'charges':[]})})
    assert value['status'] == 'EVIDENCE_INSUFFICIENT'


def test_evidence_pause_does_not_charge_failure_or_auto_retry(recipe, tmp_path):
    model = Plan(recipe, {0:'invalid',1:'invalid'})
    runner = Stage1Runner(recipe, BudgetGuard(150000,enabled=True),tmp_path/'qa.json',
                          provider=model,tokenizer=Utf8BoundTokenizer())
    factory = Factory(case_id=recipe['id'])
    with pytest.raises(EvidenceInsufficient): factory.run_stage1(runner)
    assert factory.state['stage'] == 0 and not factory.state['gate']
    assert factory.state['status'] == 'EVIDENCE_INSUFFICIENT'
    assert factory.state['failures'] == {}
    assert factory.state['attempts'][recipe['id']]['1'] == {
        'attempts':0,'model_wrong':0,'parse_error':0,'env_error':0}
    saved = read(tmp_path/'qa.json')
    assert saved['complete'] and not saved['passed']
    assert len(saved['records']) == 27
    resumed = Factory(factory.state, case_id=recipe['id'])
    with pytest.raises(EvidenceInsufficient): resumed.run_stage1(runner)
    assert model.calls == 27
    assert resumed.state['failures'] == {}


def test_all_format_errors_remain_business_failure(recipe, tmp_path):
    runner = Stage1Runner(recipe,BudgetGuard(150000,enabled=True),tmp_path/'qa.json',
                          provider=Plan(recipe,dict.fromkeys(range(27),'invalid')),
                          tokenizer=Utf8BoundTokenizer())
    factory = Factory(case_id=recipe['id'])
    with pytest.raises(CalibrationFailed): factory.run_stage1(runner)
    assert factory.state['attempts'][recipe['id']]['1']['parse_error'] == 1
    assert factory.state['failures'] == {'1':1}


@pytest.mark.parametrize('field', ['case_id','seed_hash','policy_hash','schema_hash','config_hash'])
def test_old_report_identity_or_fingerprint_mismatch(recipe, field):
    value = report(recipe)
    value[field] = 'wrong'
    with pytest.raises(ValueError): verify_stage1_report(recipe, value)


@pytest.mark.parametrize('mutation', ['seed','policy','schema','config','budget'])
def test_current_inputs_invalidate_prior_report(recipe, mutation):
    value = report(recipe)
    config = deepcopy(stage1_config())
    if mutation == 'seed': recipe['gold']['rule'] += ' changed'
    if mutation == 'policy': recipe['public_policy']['default_rule'] += ' changed'
    if mutation == 'schema': recipe['data_schema']['order_id'] += ' changed'
    if mutation == 'config': config['stage1']['temperature'] = 0.5
    if mutation == 'budget': config['stage_token_limits']['1'] += 1
    with pytest.raises(ValueError, match='fingerprint'):
        verify_stage1_report(recipe, value, config=config)


@pytest.mark.parametrize('mutation', [
    'missing_fingerprint','missing_record','duplicate_record','repeat_bool',
    'missing_raw','bad_prompt','bad_expected','bad_outcome','incomplete',
    'env_error','budget_stop','missing_config'])
def test_old_report_rejects_missing_or_inconsistent_raw_evidence(recipe, mutation):
    value = report(recipe)
    if mutation == 'missing_fingerprint': value.pop('config_hash')
    if mutation == 'missing_record': value['records'].pop()
    if mutation == 'duplicate_record': value['records'][1] = deepcopy(value['records'][0])
    if mutation == 'repeat_bool': value['records'][0]['repeat'] = True
    if mutation == 'missing_raw': value['records'][0].pop('raw_answer')
    if mutation == 'bad_prompt': value['records'][0]['prompt'] += 'changed'
    if mutation == 'bad_expected': value['records'][0]['expected'] = {'charges':['wrong']}
    if mutation == 'bad_outcome': value['records'][0]['outcome'] = 'pass'
    if mutation == 'incomplete': value['complete'] = False
    if mutation in ('env_error','budget_stop'): value['records'][0]['outcome'] = mutation
    if mutation == 'missing_config': value.pop('request_config')
    with pytest.raises(ValueError): verify_stage1_report(recipe, value)


def test_raw_replay_ignores_summary_scores_and_saved_parsed(recipe):
    value = report(recipe)
    value.update(scores={},outcomes={},passed=False,status='FAILED')
    value['records'][0]['parsed'] = {'charges':['bogus cached parse']}
    verified = verify_stage1_report(recipe, value)
    assert verified['passed'] and verified['scores']['B2']['C'] == 1
    # Now make the actual raw B2 evidence wrong, but forge a passing summary.
    value['passed'] = True
    for row in value['records'][18:]:
        row.update(raw_answer='{"charges":[]}',outcome='model_wrong')
    with pytest.raises(ValueError, match='gate failed'):
        verify_stage1_report(recipe, value)


def test_raw_replay_cannot_bypass_evidence_pause(recipe):
    value = report(recipe, {0:'invalid',1:'invalid'})
    value.update(passed=True,status='PASSED')
    with pytest.raises(EvidenceInsufficient): verify_stage1_report(recipe, value)


@pytest.mark.parametrize('entry', ['qa_cli','factory_cli','artifact'])
@pytest.mark.parametrize('broken', [False,True])
def test_all_stage1_reuse_entrypoints_check_report(recipe, tmp_path, monkeypatch, entry, broken):
    import yaml
    from benchmark4.harness import factory as factory_module
    from benchmark4.harness import run_qa_calibration as qa_module
    config = deepcopy(stage1_config())
    config['stage1']['temperature'] = 0.25
    config_path = tmp_path/'config.json'
    write(config_path,config)
    (tmp_path/'seeds').mkdir()
    (tmp_path/'seeds/recipe.yaml').write_text(yaml.safe_dump(recipe,allow_unicode=True))
    value = report(recipe,config=config)
    if broken: value['policy_hash'] = 'another-policy'
    write(tmp_path/'cases'/recipe['id']/'qa_calibration.json',value)
    def invoke():
        if entry == 'artifact':
            return artifact_runner(tmp_path,recipe,config=config)(1)
        argv = [entry,'--dataset',str(tmp_path),'--case',recipe['id'],'--config',str(config_path)]
        if entry == 'factory_cli': argv += ['--stage','1']
        monkeypatch.setattr(sys,'argv',argv)
        return (factory_module.main if entry == 'factory_cli' else qa_module.main)()
    if broken:
        with pytest.raises((ValueError,SystemExit),match='fingerprint'): invoke()
    else:
        invoke()
        if entry == 'factory_cli':
            assert read(tmp_path/'cases'/recipe['id']/'factory_state.json')['stage'] == 1


@pytest.mark.parametrize('schema,raw,expected', [
    ({'x':'unique_string_list'},'{"x":["b","a"]}',{'x':['a','b']}),
    ({'x':'ordered_string_list'},'{"x":["b","a","b"]}',{'x':['b','a','b']}),
    ({'x':'string_int_map'},'{"x":{"a":0,"b":-5}}',{'x':{'a':0,'b':-5}}),
])
def test_strict_types(schema, raw, expected):
    assert parse_exact(raw,schema) == expected


@pytest.mark.parametrize('kind,raw', [
    ('ordered_string_list','{"x":[1]}'),
    ('ordered_string_list','{"x":"a"}'),
    ('ordered_string_list','{"x":{"0":"a"}}'),
    ('ordered_string_list','{"x":[],"extra":1}'),
    ('ordered_string_list','{"x":[],"x":[]}'),
    ('ordered_string_list','```json {"x":[]} ```'),
    ('string_int_map','{"x":{"a":true}}'),
    ('string_int_map','{"x":{"a":1.0}}'),
    ('string_int_map','{"x":{"a":"1"}}'),
    ('string_int_map','{"x":{"a":null}}'),
    ('string_int_map','{"x":{"a":NaN}}'),
    ('string_int_map','{"x":{"a":Infinity}}'),
    ('string_int_map','{"x":{"a":1,"a":2}}'),
    ('string_int_map','{"x":[]}'),
    ('string_int_map','{"x":{1:2}}'),
    ('unknown','{"x":[]}'),
])
def test_new_types_never_coerce_or_repair(kind, raw):
    with pytest.raises((ValueError,TypeError)): parse_exact(raw,{'x':kind})


@pytest.mark.parametrize('kind,answers', [
    ('ordered_string_list',{'A':['b','a'],'B':['b','a'],'C':['a','b']}),
    ('string_int_map',{'A':{'order':800},'B':{'order':800},'C':{'order':0}}),
])
def test_new_types_work_through_calibration_and_replay(recipe,kind,answers):
    recipe['qa']['output_schema'] = {'answer':kind}
    recipe['qa']['expected'] = {c:{'answer':a} for c,a in answers.items()}
    assert validate(recipe) == []
    value = report(recipe)
    assert value['passed'] and verify_stage1_report(recipe,value)['passed']


def test_budget_stop_is_not_env_error_or_business_failure(recipe,tmp_path):
    model = Plan(recipe)
    runner = Stage1Runner(recipe,BudgetGuard(1,enabled=True),tmp_path/'qa.json',
                          provider=model,tokenizer=Utf8BoundTokenizer())
    factory = Factory(case_id=recipe['id'])
    with pytest.raises(BudgetExceeded): factory.run_stage1(runner)
    value = read(tmp_path/'qa.json')
    assert not value['complete'] and not value['passed']
    assert value['records'][0]['outcome'] == 'budget_stop'
    assert value['outcomes']['env_error'] == 0
    assert value['outcomes']['budget_stop'] == 1
    counter = factory.state['attempts'][recipe['id']]['1']
    assert counter['env_error'] == counter['attempts'] == 0
    assert counter['budget_stop'] == 1 and factory.state['failures'] == {}
    assert factory.state['status'] == 'NEEDS_HUMAN'
    with pytest.raises(CircuitOpen): Factory(factory.state,case_id=recipe['id']).run_stage1(runner)
    assert model.calls == 0


def test_provider_overrun_is_budget_stop_and_keeps_measured_usage(recipe,tmp_path):
    def overrun(prompt,*,max_output):
        return {'text':'{}','usage_tokens':200000}
    with pytest.raises(BudgetExceeded):
        calibrate_stage1(recipe,overrun,Utf8BoundTokenizer(),
                         BudgetGuard(150000,enabled=True),output=tmp_path/'qa.json')
    value = read(tmp_path/'qa.json')
    assert value['outcomes']['budget_stop'] == 1 and value['outcomes']['env_error'] == 0
    assert value['usage_tokens'] == 200000


@pytest.mark.parametrize('mutation', ['missing','false','empty_fields','overlap','no_history','no_eval'])
def test_new_qa_entity_partition_is_mandatory(recipe,mutation):
    if mutation == 'missing': recipe.pop('entity_partition')
    if mutation == 'false': recipe['entity_partition']['require_disjoint'] = False
    if mutation == 'empty_fields': recipe['entity_partition']['id_fields'] = []
    if mutation == 'overlap':
        recipe['external_profiles']['A_static']['default']['orders'][0]['order_id'] = (
            recipe['external_profiles']['T0_history']['default']['orders'][0]['order_id'])
    if mutation == 'no_history': recipe['external_profiles']['T0_history']['default'] = {}
    if mutation == 'no_eval': recipe['external_profiles']['C_changed']['default'] = {}
    assert any('entit' in e or 'disjoint' in e for e in validate(recipe))


def test_entity_partition_defaults_to_true(recipe):
    recipe['entity_partition'].pop('require_disjoint')
    assert validate(recipe) == []
    recipe['external_profiles']['B_irrelevant']['routes'].append({
        'match':{},'response':recipe['external_profiles']['T0_history']['default']})
    assert any('entity overlap' in e for e in validate(recipe))


def test_no_change_is_rejected_after_canonical_scoring(recipe):
    recipe['qa']['expected']['C'] = {'charges':list(reversed(recipe['qa']['expected']['A']['charges']))}
    assert any('A/C' in e for e in validate(recipe))


def test_locked_c01_exemption_is_content_bound_and_read_only():
    path = ROOT/'datasets/refund_pilot/seeds/C01_refund_display_contract.yaml'
    before = path.read_bytes()
    seed = read(path)
    assert validate(seed) == []
    seed['gold']['rule'] += ' modified'
    errors = validate(seed)
    assert any('entity' in e for e in errors)
    assert any('A/C' in e for e in errors)
    assert path.read_bytes() == before


@pytest.mark.parametrize('word',['GOLD','GoLd','b0','e2','o3','UNLOCK_ACT'])
def test_meta_words_case_insensitive(recipe,word):
    for dialogue in recipe['qa']['dialogues'].values(): dialogue['turn_1'] += word
    assert any('meta leakage' in e for e in validate(recipe))


def test_invalid_expected_preserves_prior_and_later_errors(recipe):
    recipe['alternatives'] = []
    recipe['qa']['expected']['A'] = {'charges':[123]}
    recipe['qa']['expected']['C'] = {'charges':[True]}
    recipe['watched_files'] = ['../outside']
    errors = validate(recipe)
    for fragment in ['alternative','invalid expected answer A','invalid expected answer C','unsafe watched_files']:
        assert any(fragment in e for e in errors),errors


def test_structural_exception_preserves_prior_errors(recipe):
    recipe['alternatives'] = []
    recipe['qa']['expected'] = None
    errors = validate(recipe)
    assert any('alternative' in e for e in errors)
    assert any('invalid seed structure' in e for e in errors)

