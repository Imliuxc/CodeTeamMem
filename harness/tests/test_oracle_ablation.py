import copy
import json
from types import SimpleNamespace

import pytest
from benchmark4.harness.diagnostics import oracle_ablation as d


def project():
    rows=[dict(id=str(i),set='validation',context='A',expected=i,order={'id':str(i)}) for i in range(2)]
    return SimpleNamespace(compiled={'case':dict(instances=rows,contexts={'A':{'world':{}}},skeleton=[],timeline={'gold':['rule']})},inputs={'case':{'domain':{'entity_fields':{},'public_policy':'public'}}},config={'qa':{'repeats':3,'temperature':0},'prior_probe':{'runs':10,'temperature':0.7}})


def response(text):
    return {'output':[{'type':'message','content':[{'type':'output_text','text':text}]}], 'usage':{'input_tokens':100,'output_tokens':20,'total_tokens':120}}


def test_prompt_builder_and_final_strictness():
    item=next(d.v2_qa.items(project(),'case'))
    base=d.configurations()[0]
    assert '<FINAL>' not in json.loads(d.make_prompt(item,base))['instruction']
    assert 'expected' not in json.loads(d.make_prompt(item,base))
    raw='reason\n<FINAL>{"result":{"0":0,"1":1}}</FINAL>'
    text,excerpt=d.final_text(raw,True)
    assert excerpt=='reason'
    assert d.v2_qa.parse_json(text,['0','1'])=={'0':0,'1':1}
    for invalid in [raw+' trailing',raw+raw,'{"result":{}}']:
        with pytest.raises(ValueError): d.final_text(invalid,True)
    for invalid in ['{"result":{"0":0,"0":0,"1":1}}','{"result":{"0":false,"1":1}}','{"result":{"0":0,"1":1.0}}','{"result":{"0":0}}','{"result":{"0":0,"1":1},"extra":1}','{"result":{"0":0,"1":1,"2":2}}','```json\n{"result":{"0":0,"1":1}}\n```']:
        with pytest.raises(ValueError): d.v2_qa.parse_json(invalid,['0','1'])


def test_mock_single_regroup_and_parse_failure(tmp_path):
    calls=[]
    def provider(request):
        item=json.loads(request['input'][0]['content']); calls.append(request)
        key=item['snapshot']['items'][0]['id']
        return response(json.dumps({'result':{key:int(key)}}) if len(calls)!=1 else 'bad')
    ex=d.Experiment(project(),'case',tmp_path,provider,100000)
    m=ex.run(d.configurations()[3],'oracle_rule')
    assert m['instance_correct']==5 and m['instance_denominator']==6
    assert m['batch_correct']==2 and m['batch_denominator']==3
    assert m['parse_error']==1 and m['total_tokens']==720 and m['complete']
    assert len(list(tmp_path.glob('*_request.json')))==6
    assert all(c['temperature']==0 and c['max_output_tokens']==512 for c in calls)
    with pytest.raises(FileExistsError): d.write_new(tmp_path/'00000_request.json',{})


def test_diagnostic_reference_plan_is_independent_of_admission_config(tmp_path):
    fixture = project()
    fixture.config['stage2'] = {'reference_repeats': 9}
    def provider(request):
        payload=json.loads(request['input'][0]['content'])
        return response(json.dumps({'result':{o['id']:int(o['id']) for o in payload['snapshot']['items']}}))
    result=d.Experiment(fixture,'case',tmp_path,provider,100000).run(d.configurations()[0],'oracle_rule')
    assert result['calls']==3 and result['batch_denominator']==3


def test_reasoning_native_and_prior_temperature(tmp_path):
    def provider(request):
        assert request['extra_body']=={'thinking':{'type':'enabled'}}
        assert request['temperature']==0.7
        return response('reason\n<FINAL>{"result":{"0":0,"1":1}}</FINAL>')
    ex=d.Experiment(project(),'case',tmp_path,provider,100000)
    m=ex.run(d.configurations()[2],'prior_probe')
    assert m['calls']==10 and m['per_instance']==1
    assert ex.records[0]['reasoning_excerpt']=='reason'


def test_budget_stops_before_call_and_missing_usage_stops(tmp_path):
    def prohibited(_): raise AssertionError('must not call')
    ex=d.Experiment(project(),'case',tmp_path,prohibited,1)
    m=ex.run(d.configurations()[0],'oracle_rule')
    assert not m['complete'] and m['per_instance'] is None and ex.stopped and ex.spent==0
    out=tmp_path/'missing'; out.mkdir()
    ex=d.Experiment(project(),'case',out,lambda _: {'output':[]},100000)
    m=ex.run(d.configurations()[0],'oracle_rule')
    assert not m['complete'] and ex.stopped and ex.records[0]['billing_unknown']


@pytest.mark.parametrize('case',['clawback_01','other_case'])
def test_replay_complete_and_reject_missing_trial(tmp_path,case):
    version=tmp_path/'version'
    compiled=version/'stage1_compile'/case; compiled.mkdir(parents=True)
    source=version/'stage2_inputs'/case; source.mkdir(parents=True)
    fixture=project()
    for name,value in fixture.compiled['case'].items(): d.write_new(compiled/(name+'.json'),value)
    d.write_new(source/'domain.json',fixture.inputs['case']['domain'])
    d.write_new(source/'config.json',fixture.config)
    loaded,hashes=d.load_project(version,case)
    out=version/'diagnostics'/'oracle_ablation'/'fixture'; out.mkdir(parents=True)
    configs=d.configurations()
    d.write_new(out/'manifest.json',dict(configs=configs,source_hashes=hashes,budget=1000000,**({'case':case} if case!='clawback_01' else {})))
    def provider(request):
        payload=json.loads(request['input'][0]['content'])
        text=json.dumps({'result':{o['id']:int(o['id']) for o in payload['snapshot']['items']}})
        if '<FINAL>' in payload['instruction']: text='reason<FINAL>'+text+'</FINAL>'
        return response(text)
    ex=d.Experiment(loaded,case,out,provider,1000000)
    for config in configs: ex.run(config,'oracle_rule')
    for regime in ('full_facts','prior_probe'): ex.run(configs[0],regime)
    audit=d.summarize_existing(out)
    assert audit['complete'] and audit['best_flash']=='1_baseline'
    assert audit['metrics']['3_flash_single/oracle_rule']['batch_denominator']==3
    path=out/'00000_response.json'
    changed=json.loads(path.read_text())
    changed['item']['repeat']=False
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError,match='request/response mismatch'): d.summarize_existing(out)
    path=out/'00000_request.json'
    changed=json.loads(path.read_text())
    changed['item']['repeat']=False
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError,match='out-of-plan'): d.summarize_existing(out)
    (out/'00000_response.json').unlink()
    with pytest.raises(ValueError,match='unpaired'): d.summarize_existing(out)


def test_canonical_digest_is_type_sensitive():
    assert d.canonical_digest({'repeat':0}) != d.canonical_digest({'repeat':False})
    assert d.canonical_digest({'temperature':0}) != d.canonical_digest({'temperature':0.0})
    assert d.canonical_digest({'a':1,'b':2}) == d.canonical_digest({'b':2,'a':1})
