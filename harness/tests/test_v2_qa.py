import json
from types import SimpleNamespace
from pathlib import Path
import pytest

from benchmark4.harness.compiler import ROOT, load_inputs, compile_design
from benchmark4.harness import v2_qa
from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer


@pytest.fixture
def project(tmp_path):
    inputs=load_inputs(ROOT/'datasets/refund_v2/project.yaml','clawback_01')
    inputs['config']['prior_probe']['runs']=2
    inputs['config']['qa']['repeats']=1
    data=compile_design(**inputs)
    return SimpleNamespace(compiled={'clawback_01':data},inputs={'clawback_01':inputs},config=inputs['config'],
                           execution={'stage1':{'max_output_tokens':4096,'prompt_overhead_tokens':0}},case_dir=lambda c:tmp_path/c)


def test_validation_uses_all_contexts_and_role_facts(project):
    rows=list(v2_qa.items(project,'clawback_01'))
    assert {r['context'] for r in rows}==set(project.compiled['clawback_01']['contexts'])
    history={r['id'] for r in project.compiled['clawback_01']['instances'] if r['set']=='history'}
    for r in rows:
        assert not history & r['expected'].keys()
        payload=json.loads(v2_qa.prompt(r))
        assert set(payload)=={'context','regime','memory_text','public_policy','snapshot','question','output_schema','instruction','entity_fields'}
        assert payload['entity_fields']==project.inputs['clawback_01']['domain']['entity_fields']
        assert not {'expected','gold','hidden_tests','wrong_paths','item_id','repeat','temperature'} & payload.keys()
        hidden_ids={x['id'] for x in project.compiled['clawback_01']['instances'] if x['set'] in ('qa','hidden')}
        assert all(x not in v2_qa.prompt(r) for x in hidden_ids)
        if r['regime'].startswith('single_role:'):
            assert {e['role'] for e in r['memory_text']}=={r['regime'].split(':')[1]}
    assert all(r['temperature']==project.config['prior_probe']['temperature'] for r in rows if r['regime']=='prior_probe')


@pytest.mark.parametrize('raw',['{"x": true}','{"x": 1.0}','{"x": 1,"x": 2}','```json\n{"x": 1}\n```','{"x": 1,"y": 2}'])
def test_strict_json(raw):
    with pytest.raises(ValueError):v2_qa.parse('{"result":'+raw+'}',{'x'})


def test_raw_replay_and_budget(project):
    expected={v2_qa.prompt(i):i['expected'] for i in v2_qa.items(project,'clawback_01')}
    class Provider:
        model='mock'
        temperature=123
        def __call__(self,text,*,max_output):
            return {'text':json.dumps({'result':expected[text]}),'usage_tokens':1}
    provider=Provider()
    report=v2_qa.calibrate(project,'clawback_01',provider,Utf8BoundTokenizer(),BudgetGuard(1000000,enabled=True))
    assert provider.temperature==123
    assert report['complete'] and not report['passed']
    assert report['single_role_max']==1
    assert v2_qa.replay(project,'clawback_01',report)['accuracy']==report['accuracy']
    report['records'][0]['raw_answer']='{}'
    with pytest.raises(ValueError,match='outcome'):v2_qa.replay(project,'clawback_01',report)


def test_candidate_per_attribute(project):
    item=next(v2_qa.items(project,'clawback_01'))
    choice=v2_qa.classify(project,'clawback_01',item,item['expected'])
    assert len(v2_qa.classify(project,'clawback_01',item,item['expected'],evidence=True)['matching_combos'])==2
    assert choice==dict(basis='store_list',boundary='le',on_stop='n/a')
    assert v2_qa.classify(project,'clawback_01',item,None)==dict(basis='no_match',boundary='no_match',on_stop='n/a')
    item['snapshot']['items']=[]
    assert v2_qa.classify(project,'clawback_01',item,{})==dict(basis='ambiguous',boundary='ambiguous',on_stop='n/a')


def test_explicit_output_contract(project):
    item = next(v2_qa.items(project, 'clawback_01'))
    instruction = json.loads(v2_qa.prompt(item))['instruction']
    for text in ('仅输出指定 JSON，不要解释', '{"result": {...}}', '全部实例 id', 'JSON 整数', '代码围栏'):
        assert text in instruction
    assert v2_qa.parse('{"result":{"x":1}}', {'x'}) == {'x':1}


@pytest.mark.parametrize('raw', ['{"x":1}', '{"result":{"x":1},"extra":0}',
    '```json\n{"result":{"x":1}}\n```', '{"wrapper":{"result":{"x":1}}}',
    '{"result":{"x":true}}', '{"result":{"x":1.0}}', '{"result":{"x":"1"}}',
    '{"result":{"x":1,"x":1}}', '{"result":{}}'])
def test_contract_still_strict(raw):
    with pytest.raises(ValueError):
        v2_qa.parse(raw, {'x'})


def test_micro_parse_errors_and_mp():
    records=[dict(item={'expected':{'a':1,'b':2}},answer={'a':1,'b':0},outcome='model_wrong',points={'a':['MP1'],'b':['MP2']}),
             dict(item={'expected':{'a':1,'b':2}},answer={'a':1},outcome='parse_error',points={'a':['MP1'],'b':['MP2']})]
    result=v2_qa.diagnostics(records)
    assert result['per_instance']==.25 and result['batch_exact']==0
    assert result['per_memory_point']['MP1']['accuracy']==.5
    assert result['instance_denominator']==4
