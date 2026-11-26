import json
from types import SimpleNamespace as NS
import pytest
from benchmark4.harness.budget_guard import BudgetGuard, BudgetExceeded
from benchmark4.harness.factory import Factory, CircuitOpen
from benchmark4.harness.stage1_errors import EnvError, CalibrationFailed
from benchmark4.harness.stage1_provider import OpenAIChatProvider, Utf8BoundTokenizer
from benchmark4.harness.run_qa_calibration import stage1_config, parse_exact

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


@pytest.mark.parametrize('category',['model_wrong','parse_error'])
def test_business_two_failure_circuit_persists(category):
    calls=[]
    def fail(stage):
        calls.append(stage)
        raise CalibrationFailed('fixture',category=category)
    f=Factory(case_id='project-case');f.advance(1,lambda _:True)
    with pytest.raises(CalibrationFailed): f.advance(2,fail,approve=True)
    f=Factory(json.loads(json.dumps(f.state)),case_id='project-case')
    with pytest.raises(CircuitOpen): f.advance(2,fail,approve=True)
    assert f.state['attempts']['project-case']['2']=={
        'attempts':2,'model_wrong':2 if category=='model_wrong' else 0,
        'parse_error':2 if category=='parse_error' else 0,'env_error':0}
    assert f.state['stage']==1 and f.state['status']=='CIRCUIT_OPEN'
    with pytest.raises(CircuitOpen): f.advance(2,fail,approve=True)
    assert calls==[2,2]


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
    f=Factory(case_id='project-case');f.advance(1,lambda _:True)
    with pytest.raises(EnvError):f.advance(2,run,approve=True)
    f.advance(2,run,approve=True)
    counter=f.state['attempts']['project-case']['2']
    assert counter['env_error']==1 and counter['attempts']==0
    assert len(calls)==2 and budget.spent>20 and f.state['stage']==2


def test_factory_stage1_gate_only():
    factory=Factory(case_id='project-case');calls=[]
    def run(stage): calls.append(stage);return True
    factory.advance(1,run)
    assert factory.state['stage']==1 and factory.state['gate'] and factory.state['status']=='GATE'
    assert calls==[1]
    with pytest.raises(ValueError,match='approve'): factory.advance(2,run)
    assert calls==[1]
