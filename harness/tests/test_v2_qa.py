import json
from copy import deepcopy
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
        assert r['_reasoning_char_limit']==800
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
            return {'text':'reason<FINAL>'+json.dumps({'result':expected[text]})+'</FINAL>','usage_tokens':1}
    provider=Provider()
    report=v2_qa.calibrate(project,'clawback_01',provider,Utf8BoundTokenizer(),BudgetGuard(1000000,enabled=True))
    assert provider.temperature==123
    assert report['complete'] and not report['passed']
    assert report['single_role_max']==1
    assert v2_qa.replay(project,'clawback_01',report)['accuracy']==report['accuracy']
    persisted = json.loads(json.dumps(report))
    assert set(persisted['prior_probe']['counts']['fee']) == {'800', '600', '500', 'n/a', 'masked', 'ambiguous', 'no_match'}
    assert v2_qa.replay(project,'clawback_01',persisted)['prior_probe'] == report['prior_probe']
    report['records'][0]['raw_answer']='{}'
    with pytest.raises(ValueError,match='outcome'):v2_qa.replay(project,'clawback_01',report)


def test_recompute_replays_raw_without_mutating_source(project):
    expected={v2_qa.prompt(i):i['expected'] for i in v2_qa.items(project,'clawback_01')}
    class Provider:
        model='mock'
        def __call__(self,text,*,max_output):
            return {'text':'<FINAL>'+json.dumps({'result':expected[text]})+'</FINAL>',
                    'usage_tokens':1}
    report=v2_qa.calibrate(project,'clawback_01',Provider(),Utf8BoundTokenizer(),BudgetGuard(1000000,enabled=True))
    source=deepcopy(report)
    source['negative_control']={'legacy':'stale'}
    recomputed=v2_qa.recompute(project,'clawback_01',source)
    assert source['negative_control']=={'legacy':'stale'}
    assert recomputed['records']==source['records']
    assert recomputed['negative_control']==report['negative_control']
    with pytest.raises(ValueError,match='negative_control'):
        v2_qa.replay(project,'clawback_01',source)


def test_candidate_per_attribute(project):
    item=next(v2_qa.items(project,'clawback_01'))
    choice=v2_qa.classify(project,'clawback_01',item,item['expected'])
    assert len(v2_qa.classify(project,'clawback_01',item,item['expected'],evidence=True)['matching_combos'])==len(project.inputs['clawback_01']['slot']['attributes']['on_stop']['values'])
    team=project.compiled['clawback_01']['contexts'][item['context']]['rule_state']
    assert choice=={a:('n/a' if a=='on_stop' else value) for a,value in team.items()}
    assert v2_qa.classify(project,'clawback_01',item,None)=={a:('n/a' if a=='on_stop' else 'no_match') for a in team}
    item['snapshot']['items']=[]
    assert v2_qa.classify(project,'clawback_01',item,{})=={a:('n/a' if a=='on_stop' else 'ambiguous') for a in team}


def test_explicit_output_contract(project):
    item = next(v2_qa.items(project, 'clawback_01'))
    instruction = json.loads(v2_qa.prompt(item))['instruction']
    for text in ('先逐步推理', '推理最多 800 个中文字符', '即使不确定', '给出最佳答案',
                 '<FINAL>{"result":{"示例ID":0}}</FINAL>', '{"result": {...}}', '全部实例 id', 'JSON 整数', '代码围栏'):
        assert text in instruction
    assert v2_qa.parse('reason<FINAL>{"result":{"x":1}}</FINAL>', {'x'}) == {'x':1}


def test_reasoning_char_limit_configurable_with_default(project):
    project.config['qa'].pop('reasoning_char_limit')
    default_item = next(v2_qa.items(project, 'clawback_01'))
    assert default_item['_reasoning_char_limit'] == 800
    assert '推理最多 800 个中文字符' in json.loads(v2_qa.prompt(default_item))['instruction']
    project.config['qa']['reasoning_char_limit'] = 321
    configured_item = next(v2_qa.items(project, 'clawback_01'))
    assert configured_item['_reasoning_char_limit'] == 321
    assert '推理最多 321 个中文字符' in json.loads(v2_qa.prompt(configured_item))['instruction']


@pytest.mark.parametrize('value', [0, -1, True, 1.5, '800'])
def test_reasoning_char_limit_must_be_positive_integer(project, value):
    project.config['qa']['reasoning_char_limit'] = value
    with pytest.raises(ValueError, match='positive qa.reasoning_char_limit required'):
        next(v2_qa.items(project, 'clawback_01'))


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


@pytest.mark.parametrize('raw', [
    '<FINAL>{"result":{"x":1}}</FINAL> trailing',
    '<FINAL>{"result":{"x":1}}</FINAL><FINAL>{"result":{"x":1}}</FINAL>',
    '<FINAL>```json\n{"result":{"x":1}}\n```</FINAL>',
    '<FINAL>{"result":{"x":1},"extra":0}</FINAL>',
    '<FINAL>{"result":{}}</FINAL>',
    '<FINAL>{"result":{"x":true}}</FINAL>',
    '{"result":{"x":1}}',
])
def test_final_block_rejects_invalid_contract(raw):
    with pytest.raises(ValueError): v2_qa.parse(raw, {'x'})


def test_reasoning_json_does_not_override_final():
    assert v2_qa.parse('Draft {"result":{"x":9}}\n<FINAL>{"result":{"x":1}}</FINAL>', {'x'}) == {'x':1}


def test_bound_recovery_is_lenient_but_never_changes_accuracy():
    raw = ('draft <FINAL>{"result":{"a":9}}</FINAL> '
           'do not repeat <FINAL> then '
           '<FINAL>```json\n{"result":{"a":1,"b":0}}\n```</FINAL>')
    with pytest.raises(ValueError):
        v2_qa.parse(raw, {'a','b','c'})
    recovered = v2_qa.bound_recovery(raw, {'a':1,'b':2,'c':3})
    assert recovered == {
        'recoverable': True,
        'missing_ids': ['c'],
        'wrong_values': {'b': {'expected':2, 'recovered':[0]}},
        'possibly_correct_ids': ['a'],
        'possibly_exact': False,
    }
    metrics = v2_qa.diagnostics([dict(
        item={'expected':{'a':1,'b':2,'c':3}}, answer={}, outcome='parse_error')])
    assert metrics['instance_correct'] == 0 and metrics['per_instance'] == 0


def test_bound_recovery_keeps_unrecoverable_content_conservative():
    assert v2_qa.bound_recovery('no final block', {'a':1,'b':2}) == {
        'recoverable': False,
        'missing_ids': None,
        'wrong_values': None,
        'possibly_correct_ids': ['a','b'],
        'possibly_exact': True,
    }


def test_recovered_duplicate_wrong_value_blocks_possible_exact():
    recovered = v2_qa.bound_recovery(
        '<FINAL>{"result":{"a":1,"a":2}}</FINAL>', {'a':1})
    assert recovered['wrong_values'] == {'a': {'expected':1, 'recovered':[1,2]}}
    assert not recovered['possibly_exact'] and recovered['possibly_correct_ids'] == []


def test_uniform_output_chance_correction():
    r=v2_qa.diagnostics([dict(item={'expected':{'a':1,'b':2}},answer={'a':1,'b':0},outcome='model_wrong',answer_spaces={'a':4,'b':6})])
    assert r['chance_accuracy']==pytest.approx((1/4+1/6)/2)
    assert r['chance_corrected_accuracy']==pytest.approx((.5-r['chance_accuracy'])/(1-r['chance_accuracy']))


def test_single_role_gate_uses_worst_context_not_pooled_rate(monkeypatch):
    contexts={c:{'world':{}} for c in ('A','B','C')}
    plan=[dict(item_id=c+'/'+r,context=c,regime=r,expected={'x':1},snapshot={'world':{},'items':[{'id':'x'}]})
          for r in ('prior_probe','single_role:qa','full_facts','oracle_rule') for c in contexts]
    cfg={'qa':{},'prior_probe':{'runs':1,'temperature':0,'max_correct_share_margin':.1},
         'verify':{'single_role_max':1/3,'full_history_min':2/3,'oracle_rule_min':.9},
         'discrimination':{'min_headroom':.5}}
    slot={'_kernel_path':'unused','constants':{},'attributes':{'fee':{'values':[0,1,2]}}}
    p=SimpleNamespace(config=cfg,inputs={'case':{'slot':slot}},compiled={'case':{'contexts':contexts,'instances':[],
                       'timeline':{'versions':[{'state':{'fee':1}}]}}})
    monkeypatch.setattr(v2_qa,'items',lambda *args:iter(plan))
    monkeypatch.setattr(v2_qa,'load_kernel',lambda _:lambda o,w,params,constants:params['fee'])
    monkeypatch.setattr(v2_qa,'classify',lambda *args,**kwargs:dict(attributes={'fee':0},matching_combos=[]) if kwargs.get('evidence') else {'fee':0})
    records=[]
    for i in plan:
        correct=i['regime'] in ('full_facts','oracle_rule') or (i['regime'].startswith('single_role:') and i['context']=='A')
        records.append(dict(item=i,prompt=v2_qa.prompt(i),raw_answer='<FINAL>'+json.dumps({'result':{'x':int(correct)}})+'</FINAL>',outcome='pass' if correct else 'model_wrong'))
    report=v2_qa.summarize(p,'case',records)
    assert report['metrics']['single_role:qa']['batch_exact']==1/3
    assert report['single_role_max']==1
    assert 'single_role' in report['qa_gate']['failed_checks']
    assert 'negative_control_evidence' in report['qa_gate']['failed_checks']
    assert report['accuracy']['oracle_rule']==1 and report['headroom']==1


def test_masked_conditioned_on_answer(project):
    item=next(i for i in v2_qa.items(project,'clawback_01') if i['context']=='C2')
    zero={k:0 for k in item['expected']}
    choice=v2_qa.classify(project,'clawback_01',item,zero)
    assert choice=={a:('all_zero' if a=='on_stop' else 'masked') for a in choice}
    assert set(v2_qa.classify(project,'clawback_01',item,None).values())=={'no_match'}
    counts={}
    for i in v2_qa.items(project,'clawback_01'):
        key=(i['regime'],i['context']);counts[key]=counts.get(key,0)+1
    assert all(n==(6 if r.startswith('single_role:') or r in ('full_facts','oracle_rule') else 2)
               for (r,c),n in counts.items())
    project.config['stage2']['single_role_repeats']=4
    assert sum(i['regime']=='single_role:dev_backend' and i['context']=='A' for i in v2_qa.items(project,'clawback_01'))==4


def test_reference_repeats_configurable_with_default(project):
    project.config['stage2'].pop('reference_repeats', None)
    default = list(v2_qa.items(project, 'clawback_01'))
    assert sum(i['regime']=='oracle_rule' and i['context']=='A' for i in default) == 6
    assert sum(i['regime']=='full_facts' and i['context']=='A' for i in default) == 6
    project.config['stage2']['reference_repeats'] = 4
    configured = list(v2_qa.items(project, 'clawback_01'))
    assert sum(i['regime']=='oracle_rule' and i['context']=='A' for i in configured) == 4
    assert sum(i['regime']=='full_facts' and i['context']=='A' for i in configured) == 4
    assert sum(i['regime']=='single_role:dev_backend' and i['context']=='A' for i in configured) == 6
    assert sum(i['regime']=='prior_probe' and i['context']=='A' for i in configured) == 2


@pytest.mark.parametrize('value', [0, -1, True, 1.5, '6'])
def test_reference_repeats_must_be_positive_integer(project, value):
    project.config['stage2']['reference_repeats'] = value
    with pytest.raises(ValueError, match='positive QA run count required'):
        list(v2_qa.items(project, 'clawback_01'))


def test_unmasked_ambiguity(project):
    # An observed zero above threshold fits several bases, yet changing basis
    # under at least one compatible assignment changes this order's output.
    item=next(i for i in v2_qa.items(project,'clawback_01') if i['context']=='A')
    item['snapshot']['items']=[dict(id='x',paid_cents=11000,store_list_cents=12000,settled_cents=9000,created_week=9,frozen=False)]
    assert v2_qa.classify(project,'clawback_01',item,{'x':0})['basis']=='ambiguous'


def test_parse_reason_persisted(project):
    class Provider:
        model='mock'
        def __call__(self,text,*,max_output):return dict(text='{}',usage_tokens=1)
    report=v2_qa.calibrate(project,'clawback_01',Provider(),Utf8BoundTokenizer(),BudgetGuard(1000000,enabled=True))
    assert all(r['parse_error_reason']=='exactly one FINAL block required: open=0, close=0' for r in report['records'])
    assert report['negative_control']['single_role_worst_case']==1


def test_negative_control_bound_uses_recovered_values(project):
    expected={v2_qa.prompt(i):i for i in v2_qa.items(project,'clawback_01')}
    class Provider:
        model='mock'
        def __call__(self,text,*,max_output):
            item=expected[text]
            answer=dict(item['expected'])
            if item['regime'] not in ('full_facts','oracle_rule'):
                answer.pop(next(reversed(answer)))
            return {'text':'<FINAL>'+json.dumps({'result':answer})+'</FINAL>',
                    'usage_tokens':1}
    report=v2_qa.calibrate(project,'clawback_01',Provider(),Utf8BoundTokenizer(),BudgetGuard(1000000,enabled=True))
    assert report['metrics']['prior_probe']['instance_correct']==0
    assert report['negative_control']['single_role_worst_case']==0
    prior_calls=report['denominators']['prior_probe']
    prior_instances=report['metrics']['prior_probe']['instance_denominator']
    assert report['negative_control']['prior_per_instance_upper']==pytest.approx(
        (prior_instances-prior_calls)/prior_instances)
    assert all(row['recoverable'] and not row['possibly_exact']
               for row in report['negative_control']['parse_error_recovery'])


def test_review_source_enum_is_single_manifest_path():
    from benchmark4.harness.stage1_design_review import schema
    paths={'compiled/a.json':'hash', 'current/qa.json':'hash'}
    result=schema(['case'], paths)
    properties=result['properties']['case']['properties']['checks']['properties']['roles']['properties']['findings']['items']['properties']
    source=properties['source']
    assert source=={'type':'string','enum':sorted(paths)}
    assert properties['severity']=={'type':'string','enum':['blocking','advisory']}


def test_single_role_includes_own_code_events(project):
    item=next(i for i in v2_qa.items(project,'clawback_01') if i['regime']=='single_role:dev_infra_ops')
    code=[e for e in item['memory_text'] if e['purpose']=='implement']
    assert {e['source'] for e in code}=={'e1','e8','e9'}
    assert all(e['diff'] for e in code)
    assert all(e['role']=='dev_infra_ops' for e in item['memory_text'])
