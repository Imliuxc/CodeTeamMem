import json

import pytest

from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.tests.test_v2_project import make_project
from benchmark4.harness import v2_history as history


class Renderer:
    model='generator'
    def __init__(self): self.calls=[]
    def __call__(self,text,*,max_output):
        item=json.loads(text); self.calls.append(item)
        return dict(text=item['must_express'],usage_tokens=1)


class Verifier:
    model='verifier'
    def __init__(self, reject=0): self.calls=[]; self.reject=reject
    def __call__(self,text,*,max_output):
        self.calls.append(json.loads(text))
        reject=self.reject>0
        self.reject-=1
        return dict(text=json.dumps(dict(expressed=not reject,premature_leak=False)),usage_tokens=1)


def run(project, gen=None, ver=None):
    project.config['render']['max_gold_similarity']=1
    return history.generate(project,gen or Renderer(),ver or Verifier(),Utf8BoundTokenizer(),BudgetGuard(10000000,enabled=True))


def test_render_retry_only_event_and_compiler_diffs(tmp_path):
    p=make_project(tmp_path); gen=Renderer(); ver=Verifier(1)
    public,sources=run(p,gen,ver)
    events=p.compiled['clawback_01']['skeleton']
    assert len(public)==len(events)
    assert len(gen.calls)==sum(e['kind']!='git_diff' for e in events)+1
    assert set(public[0])=={'seq','week','role','kind','text'}
    assert [r['week'] for r in public]==sorted(r['week'] for r in public)
    assert all(set(s)=={'case','event_id','purpose','memory_points'} for s in sources.values())
    for r in public:
        if r['kind']=='git_diff':
            event=next(e for e in events if e['event_id']==sources[str(r['seq'])]['event_id'])
            assert r['text']==event['diff']


def test_render_rejects_null_same_model_and_exhaustion(tmp_path):
    p=make_project(tmp_path)
    p.config['render']['max_gold_similarity']=None
    with pytest.raises(ValueError,match='max_gold_similarity'):
        history.generate(p,Renderer(),Verifier(),Utf8BoundTokenizer(),BudgetGuard(100000,enabled=True))
    p.config['render']['max_gold_similarity']=1
    p.config['models']['same_model_limitation']=False
    v=Verifier();v.model='generator'
    with pytest.raises(ValueError,match='distinct'):
        run(p,ver=v)
    rejector=Verifier(999)
    with pytest.raises(ValueError,match='render event failed'):
        run(p,ver=rejector)
    assert len(rejector.calls)==p.config['render']['max_regenerations']+1
    assert not (p.out/'public_stream.jsonl').exists()


def test_render_blocks_evaluation_entities_and_gold(tmp_path):
    p=make_project(tmp_path)
    class Leaker(Renderer):
        def __call__(self,text,*,max_output):
            return dict(text=next(r['id'] for r in p.compiled['clawback_01']['instances'] if r['set']=='qa'),usage_tokens=1)
    with pytest.raises(ValueError,match='render event failed'): run(p,gen=Leaker())
    p.config['render']['max_gold_similarity']=0
    with pytest.raises(ValueError,match='render event failed'):
        history.generate(p,Renderer(),Verifier(),Utf8BoundTokenizer(),BudgetGuard(1000000,enabled=True))


def test_fixed_validation_ablation_replay(tmp_path):
    p=make_project(tmp_path); public,sources=run(p)
    items=list(history.verification_items(p,'clawback_01',public,sources))
    names={i['name'] for i in items}
    assert {'full_history','oracle_evidence','no_memory','drop_source:e2','drop_source:e5'}<=names
    assert all(i['payload']['_reasoning_char_limit']==800 for i in items)
    assert '推理最多 800 个中文字符' in json.loads(history.qa_prompt(items[0]['payload']))['instruction']
    assert all(i['payload']['reasoning_char_limit']==800 for i in items)
    assert '<FINAL>' in json.loads(history.qa_prompt(items[0]['payload']))['instruction']
    records=[]
    for item in items:
        negative=item['name']=='no_memory' or item['name'].startswith(('single_role:','drop_events:'))
        answer={k:v+1 for k,v in item['expected'].items()} if negative else item['expected']
        records.append(dict(item=item,raw_answer='reason<FINAL>'+json.dumps({'result':answer})+'</FINAL>',outcome='model_wrong' if negative else 'pass'))
    report=history.summarize(p,'clawback_01',public,sources,records)
    assert report['passed']
    assert all(r['denominator']>0 for r in report['ablations'])
    oracle=next(r for r in report['ablations'] if r['name']=='oracle_evidence')
    assert oracle['threshold']==p.config['render']['oracle_evidence_min']==0.4
    # A score between the two thresholds must pass only the oracle gate.
    p.config['verify']['full_history_min']=1
    seen=0
    for record in records:
        item=record['item']
        if item['name']=='oracle_evidence':
            seen+=1
        if item['name'].startswith('drop_source:') or (item['name']=='oracle_evidence' and seen%2==0):
            answer={k:v+1 for k,v in item['expected'].items()}
            record.update(raw_answer='<FINAL>'+json.dumps({'result':answer})+'</FINAL>',outcome='model_wrong')
    report=history.summarize(p,'clawback_01',public,sources,records)
    oracle=next(r for r in report['ablations'] if r['name']=='oracle_evidence')
    assert oracle['passed'] and 0.4<=oracle['accuracy']<1
    assert report['passed']
    drops=[r for r in report['ablations'] if r['name'].startswith('drop_source:')]
    assert drops and all(r['diagnostic_only'] and r['passed'] and r['accuracy']==r['match_rate']==0 for r in drops)
    records[0]['outcome']='model_wrong'
    with pytest.raises(ValueError,match='outcome changed'): history.summarize(p,'clawback_01',public,sources,records)
    with pytest.raises(ValueError,match='valid reviewed'): history.validate_lock(p)


def test_render_allows_explicit_same_model(tmp_path):
    p=make_project(tmp_path)
    p.config['render']['max_gold_similarity']=1
    p.config['models']['same_model_limitation']=True
    v=Verifier(); v.model='generator'
    run(p,ver=v)
