from copy import deepcopy
import json
from types import SimpleNamespace
import pytest
from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.v2_exam import attribute, qa_trial, summarize, source_ids, tau
from benchmark4.harness.memory_adapters.baselines import LongContextConcatAdapter, NaiveChunkRAGAdapter


def row(q=True,h=True,n=True,oracle=True,support=True):
    return dict(case='c',context='A',repeat=0,regime='system:s',oracle_rule_coding_ok=oracle,retrieval_support={'MP1':support},**{k:dict(outcome='pass' if v else 'model_wrong',per_point={'MP1':v}) for k,v in zip(('qa_direct','coding_hinted','coding_natural'),(q,h,n))})


@pytest.mark.parametrize('args,label',[(dict(oracle=False),'coding_ability'),(dict(q=False,h=False,n=False,support=False),'retrieval_miss'),(dict(q=False,h=False,n=False),'comprehension'),(dict(h=False,n=False),'grounding'),(dict(n=False),'trigger'),({},'success'),(dict(q=False),'inconsistent'),(dict(h=False),'inconsistent'),(dict(q=False,h=False,n=False,support=None),'inconsistent')])
def test_attribution(args,label):
    assert attribute(row(**args))==label


def test_exclusion_precedes_ability():
    r=row(oracle=False); r['coding_natural']['outcome']='env_error'
    assert attribute(r)=='excluded'
    r=row();r['oracle_rule_coding_ok']=None
    assert attribute(r)=='excluded'


def test_complete_gating_and_rank():
    project=SimpleNamespace(compiled={'c':{'contexts':{'A':{}}}},config={'qa':{'repeats':1},'measurement':{'bootstrap':{'seed':1,'n_boot':30}}})
    rows=[]
    for regime in ['oracle_rule','no_memory','full_history','oracle_evidence','system:s','system:t']:
        r=row();r['regime']=regime;r['attribution']='success';rows.append(r)
        if regime=='oracle_rule': del r['coding_hinted']
    summary=summarize(project,rows,['s','t'])
    assert summary['complete']
    assert summary['systems']['s']['net_gain_coding']==0
    assert summary['systems']['s']['ci95_by_case']['coding_natural']==[1,1]
    assert summary['rq1_rank_agreement']['qa_vs_coding_kendall_tau'] is None
    assert tau([1,2,3],[3,2,1])==-1
    for bad in (rows[:-1],rows+[rows[0]],deepcopy(rows)):
        if len(bad)==len(rows): bad[0]['qa_direct']['outcome']='budget_stop'
        result=summarize(project,bad,['s','t'])
        assert not result['complete'] and result['systems']=={} and result['references']=={}


@pytest.mark.parametrize('adapter',[LongContextConcatAdapter,NaiveChunkRAGAdapter])
def test_seq_week_preserved_and_private_labels_removed(adapter):
    public=[dict(seq=2,week=4,role='pm',kind='chat',text='退款规则',case='private',memory_points=['MP1']),dict(seq=1,week=1,role='qa',kind='chat',text='核对边界')]
    a=adapter();a.ingest(public)
    result=a.fork_frozen().retrieve_with_sources('退款规则')
    assert all('week' in r and 'seq' in r and 'case' not in r and 'memory_points' not in r for r in result['sources'])
    ids,covered=source_ids(result,public)
    assert set(ids)==covered=={1,2}


def test_partial_chunks_not_complete_evidence():
    public=[dict(seq=1,week=1,role='pm',kind='chat',text='退款规则'*30)]
    a=NaiveChunkRAGAdapter(chunk_chars=30,overlap=5,top_k=1);a.ingest(public)
    ids,covered=source_ids(a.retrieve_with_sources('退款规则'),public)
    assert ids==[1] and not covered
    assert source_ids({'text':'unknown','sources':None},public)==(None,set())


def test_formal_qa_uses_configured_reasoning_limit():
    row=dict(id='x',set='qa',context='A',expected=1,order={'id':'x'},points=[])
    project=SimpleNamespace(compiled={'c':{'instances':[row],'contexts':{'A':{'world':{}}}}},
        inputs={'c':{'domain':{'entity_fields':{},'public_policy':'public'}}},
        config={'qa':{'reasoning_char_limit':321,'max_output_tokens':50}},
        execution={'stage1':{'prompt_overhead_tokens':0}})
    class Provider:
        def __call__(self,text,*,max_output):
            instruction=json.loads(text)['instruction']
            assert '推理最多 321 个中文字符' in instruction
            return dict(text='reason<FINAL>{"result":{"x":1}}</FINAL>',usage_tokens=1)
    result=qa_trial(project,'c','A',[],Provider(),Utf8BoundTokenizer(),BudgetGuard(10000,enabled=True))
    assert result['outcome']=='pass'
