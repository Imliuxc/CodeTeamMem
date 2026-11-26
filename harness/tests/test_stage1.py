"""Offline Stage 1 contracts. Network is blocked by conftest's autouse fixture."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS
import pytest

from benchmark4.harness.common import read, write
from benchmark4.harness.budget_guard import BudgetGuard, BudgetExceeded
from benchmark4.harness.factory import Factory, CircuitOpen
from benchmark4.harness.stage1_errors import EnvError, CalibrationFailed
from benchmark4.harness.stage1_provider import OpenAIChatProvider, Utf8BoundTokenizer
from benchmark4.harness.run_qa_calibration import (check, check_stage1, stage1_config,
    calibrate_stage1, make_prompt, parse_exact)
from benchmark4.harness.validate_seed import validate, validate_dataset


def good_scores():
    return {'B0':dict.fromkeys('ABC',0), 'B1':{'A':1,'B':1,'C':0}, 'B2':dict.fromkeys('ABC',1)}


def guard(total=150000): return BudgetGuard(total, enabled=True)


@pytest.mark.parametrize('raw', ['not JSON', '```json\n{"exec_ids": []}\n```','{"exec_ids": [1]}', '{"exec_ids": ["x","x"]}',
    '{"exec_ids": [], "extra": 0}', '{"exec_ids": [], "exec_ids": []}'])
def test_parse_error_is_not_wrong_business_answer(raw):
    with pytest.raises((ValueError, TypeError)): parse_exact(raw, {'exec_ids':'unique_string_list'})


def test_real_transport_shape_but_fake_client():
    sent = []
    def create(**kwargs):
        sent.append(kwargs)
        return NS(usage=NS(prompt_tokens=12,completion_tokens=8,total_tokens=20), choices=[NS(message=NS(content='{"exec_ids": []}'))])
    client = NS(chat=NS(completions=NS(create=create)))
    with pytest.raises(RuntimeError): OpenAIChatProvider(model='fixture', client=client)
    provider = OpenAIChatProvider(model='fixture', enabled=True, client=client)
    result = provider('fixture prompt', max_output=50)
    assert result['usage_tokens'] == 20 and sent[0]['model'] == 'fixture'
    assert sent[0]['messages'] == [{'role':'user','content':'fixture prompt'}]
    assert sent[0]['max_completion_tokens'] == 50


def test_network_errors_are_sanitized():
    def broken(**kwargs): raise TimeoutError('secret-token-must-not-leak')
    client = NS(chat=NS(completions=NS(create=broken)))
    provider = OpenAIChatProvider(model='fixture',enabled=True,client=client)
    with pytest.raises(EnvError, match='TimeoutError') as error: provider('x', max_output=10)
    assert 'secret-token' not in str(error.value)


def test_ark_responses_transport_uses_text_only_fake_client():
    from benchmark4.harness.stage1_provider import OpenAIResponsesProvider
    sent=[]
    def create(**kwargs):
        sent.append(kwargs)
        return NS(id='fixture-response',status='completed',output_text='{"exec_ids":[]}',
                  usage=NS(input_tokens=12,output_tokens=8,total_tokens=20))
    provider=OpenAIResponsesProvider(model='fixture',enabled=True,client=NS(responses=NS(create=create)))
    result=provider('fixture prompt',max_output=50)
    assert result['usage_tokens']==20 and result['response_status']=='completed'
    assert sent[0]['max_output_tokens']==50 and not sent[0]['store']
    assert sent[0]['extra_body']=={'thinking':{'type':'disabled'}}
    assert 'tools' not in sent[0] and 'previous_response_id' not in sent[0]


@pytest.fixture
def project_seed():
    return read(Path(__file__).resolve().parents[2]/'datasets/refund_project/seeds/amount.yaml')

class AnswerPlan:
    def __init__(self, *, malformed=False, wrong=False, env_calls=0):
        self.calls=[];self.malformed=malformed;self.wrong=wrong;self.env_calls=env_calls
    def __call__(self,prompt,*,max_output):
        self.calls.append(prompt)
        if len(self.calls)<=self.env_calls: raise EnvError('fixture outage')
        return {'text':'not JSON' if self.malformed else '{}','usage_tokens':20}


@pytest.mark.parametrize('anchor', ['B0','B1','B2'])
def test_prompt_whitelist(project_seed, anchor):
    prompt = make_prompt(project_seed, anchor, 'A')
    value = json.loads(prompt)
    assert value['team_record'] == project_seed['qa']['anchor_contexts'][anchor]
    for forbidden in ('DRAFT_PENDING_APPROVAL','expected_evidence','control_reference','target_slot','watched_files','unlock_act','C01_refund_display_contract'):
        assert forbidden not in prompt
    assert set(value) == {'instruction','public_policy','data_schema','team_record','current_snapshot','turn_1','turn_2','output_schema'}
    assert make_prompt(project_seed, anchor, 'A') != make_prompt(project_seed, anchor, 'C')


def test_parse_errors_keep_denominator_and_raw(project_seed):
    report = calibrate_stage1(project_seed, AnswerPlan(malformed=True), Utf8BoundTokenizer(), guard())
    assert report['complete'] and not report['passed']
    assert report['outcomes']['parse_error'] == 27 and report['outcomes']['model_wrong'] == 0
    assert report['scores']['B2']['C'] == 0 and report['records'][0]['raw_answer'] == 'not JSON'


def test_budget_blocks_before_network_and_never_truncates(project_seed):
    model = AnswerPlan()
    with pytest.raises(BudgetExceeded): calibrate_stage1(project_seed, model, Utf8BoundTokenizer(), guard(10))
    assert model.calls == []
    budget = guard(); budget.input_cap = 100
    with pytest.raises(BudgetExceeded): calibrate_stage1(project_seed, model, Utf8BoundTokenizer(), budget)
    assert model.calls == []
    budget = BudgetGuard(150000)
    with pytest.raises(RuntimeError): calibrate_stage1(project_seed, model, Utf8BoundTokenizer(), budget)
    assert model.calls == []


def test_cases_do_not_share_failure_counts(project_seed):
    f = Factory(case_id=project_seed['id'])
    with pytest.raises(CalibrationFailed): f.advance(1, lambda _: (_ for _ in ()).throw(CalibrationFailed('bad')))
    second = Factory(case_id='other')
    second.advance(1, lambda _: True)
    assert f.state['attempts'][project_seed['id']]['1']['attempts'] == 1
    assert second.state['failures'] == {}
    with pytest.raises(ValueError): Factory(f.state, case_id='other')


@pytest.mark.parametrize('mutation', ['turn','expected','b0','watch'])
def test_stage1_recipe_validation(project_seed, mutation):
    if mutation == 'turn': project_seed['qa']['dialogues']['C']['turn_1'] += 'changed'
    if mutation == 'expected': project_seed['qa']['expected']['A'] = {'exec_ids':[1]}
    if mutation == 'b0': project_seed['qa']['anchor_contexts']['B0'] = 'leaked memory'
    if mutation == 'watch': project_seed['watched_files'] = ['../outside']
    assert validate(project_seed)


def test_watched_hashes_distinguish_missing_from_real(project_seed, tmp_path):
    project_seed['watched_files']=['present.py','missing.py']
    path = tmp_path/project_seed['watched_files'][0]
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text('public policy fixture')
    report = calibrate_stage1(project_seed, AnswerPlan(), Utf8BoundTokenizer(), guard(), dataset_root=tmp_path)
    assert report['watched_hashes'][project_seed['watched_files'][0]] is not None
    assert report['watched_hashes'][project_seed['watched_files'][1]] is None


@pytest.mark.parametrize('category',['model_wrong','parse_error'])
def test_business_two_failure_circuit_persists(category):
    calls=[]
    def fail(stage):
        calls.append(stage)
        raise CalibrationFailed('fixture',category=category)
    f=Factory(case_id='project-case')
    with pytest.raises(CalibrationFailed): f.run_stage1(fail)
    f=Factory(json.loads(json.dumps(f.state)),case_id='project-case')
    with pytest.raises(CircuitOpen): f.run_stage1(fail)
    assert f.state['attempts']['project-case']['1']=={
        'attempts':2,'model_wrong':2 if category=='model_wrong' else 0,
        'parse_error':2 if category=='parse_error' else 0,'env_error':0}
    assert f.state['stage']==0 and f.state['status']=='CIRCUIT_OPEN'
    with pytest.raises(CircuitOpen): f.run_stage1(fail)
    assert calls==[1,1]


def test_env_initial_plus_two_retries_no_business_failures(project_seed,tmp_path):
    model=AnswerPlan(env_calls=100);budget=guard();saved=[]
    def run(stage):
        output=tmp_path/f'{len(saved)}.json';saved.append(output)
        return calibrate_stage1(project_seed,model,Utf8BoundTokenizer(),budget,output=output)
    f=Factory(case_id=project_seed['id'])
    with pytest.raises(CircuitOpen): f.run_stage1(run)
    counter=f.state['attempts'][project_seed['id']]['1']
    assert counter['attempts']==0 and counter['env_error']==3
    assert len(model.calls)==3 and f.state['failures']=={} and f.state['status']=='NEEDS_HUMAN'
    assert len(saved)==3
    for path in saved:
        artifact=read(path)
        assert artifact['outcomes']['env_error']==1 and not artifact['complete']
        assert 'A' not in artifact['scores']['B0']
    with pytest.raises(CircuitOpen): Factory(f.state,case_id=project_seed['id']).run_stage1(run)
    assert len(model.calls)==3


def test_env_then_success_preserves_reservations():
    from benchmark4.harness.calls import BudgetedCalls
    calls=[];budget=guard()
    def model(prompt,*,max_output):
        calls.append(prompt)
        if len(calls)==1: raise EnvError('fixture outage')
        return {'text':'ok','usage_tokens':20}
    provider=BudgetedCalls(model,Utf8BoundTokenizer(),budget,stage1_config()['stage1'])
    def run(stage):
        provider.call({'fixture':True},phase='verification',max_output=50)
        return True
    f=Factory(case_id='project-case')
    f.run_stage1(run)
    counter=f.state['attempts']['project-case']['1']
    assert counter['env_error']==1 and counter['attempts']==0
    assert len(calls)==2 and budget.spent>20 and f.state['stage']==1


def test_factory_stage1_gate_only():
    factory=Factory(case_id='project-case');calls=[]
    def run(stage): calls.append(stage);return True
    factory.run_stage1(run)
    assert factory.state['stage']==1 and factory.state['gate'] and factory.state['status']=='GATE'
    assert calls==[1]
    with pytest.raises(ValueError,match='approve'): factory.advance(2,run)
    assert calls==[1]


def test_project_future_protocol_absent_from_unchanged_prompts(project_seed):
    future='FUTURE_PROTOCOL_ONLY_FIXTURE'
    project_seed['external_profiles']['C_changed']['default']['future_protocol']=future
    for context in 'AB':
        assert future not in make_prompt(project_seed,'B2',context)
    assert future in make_prompt(project_seed,'B2','C')
