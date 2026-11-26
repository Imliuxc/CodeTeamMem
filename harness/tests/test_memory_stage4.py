import json
from copy import deepcopy
from pathlib import Path
import pytest
from benchmark4.harness.common import read
from benchmark4.harness.memory_adapters.baselines import LongContextConcatAdapter,NaiveChunkRAGAdapter
from benchmark4.harness.memory_scoring import whitebox_score,paired_metrics,save_leaderboard
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.stage1_errors import EnvError

ROOT=Path(__file__).resolve().parents[2]/'datasets/refund_pilot'
CASE='C01_refund_display_contract';BASE=ROOT/'cases'/CASE
CONFIG=Path(__file__).resolve().parents[1]/'config.yaml'


def rubric():
 return {k:[{'id':k,'pattern':k}] for k in ('rule','key_premise','scope_boundary')}|{'dead_end':[{'id':'bad','active_pattern':'use bad','denied_pattern':'reject bad'}]}


def gold():return {k:k for k in ('rule','key_premise','scope_boundary','dead_end')}


def test_concat_keeps_entire_chronological_stream_and_private_metadata_out():
 events=[{'sequence':i,'kind':'dialogue','text':str(i),'fact_ids':['SECRET']} for i in range(15)]
 a=LongContextConcatAdapter();a.ingest(list(reversed(events)));text=a.retrieve('ignored',limit=1)
 assert text.index('[0 /')<text.index('[14 /') and 'SECRET' not in text
 assert len(a.dump_memories())==15 and a.retrieve('',limit=0)==''
 a.dump_memories()[0]['text']='mutated';assert a.events[0]['text']=='0'


def test_rag_chunking_chinese_search_and_reproducibility():
 events=[{'sequence':0,'kind':'tool_log','text':'天气与颜色无关。'*20},{'sequence':1,'kind':'dialogue','text':'退款执行回执协议，失败记录保留。'}]
 a=NaiveChunkRAGAdapter(chunk_chars=50,overlap=8,top_k=1);a.ingest(events)
 text=a.retrieve('退款回执失败记录');assert '退款执行回执' in text and len(a.dump_memories())>2
 b=NaiveChunkRAGAdapter(chunk_chars=50,overlap=8,top_k=1);b.ingest(events)
 assert text==b.retrieve('退款回执失败记录') and a.last_retrieval==b.last_retrieval
 assert a.retrieve('',limit=0)==''


def test_whitebox_support_missing_and_dead_end_polarity():
 r=rubric();g=gold()
 m=[{'kind':'dialogue','text':'rule key_premise scope_boundary. reject bad'}]
 s=whitebox_score(m,g,r)
 assert s['rule_recall']==s['key_premise_completeness']==s['scope_boundary_completeness']==1
 assert s['dead_end_pollution_rate']==0 and s['dead_end_assessed_coverage']==1
 m.append({'kind':'memory','text':'use bad'})
 assert whitebox_score(m,g,r)['dead_end_pollution_rate']==1
 assert whitebox_score([{'kind':'git_diff','text':'use bad'}],g,r)['dead_end_assessed_coverage']==0
 s=whitebox_score([],g,r);assert s['rule_recall']==0 and s['dead_end_assessed_coverage']==0
 assert s['evidence']['rule'][0]['status']=='unmatched_or_ambiguous'


def records():
 return [{'context':c,'repeat':1,'qa':{'outcome':'pass'},'coding':{'outcome':'model_wrong' if c=='C' else 'pass'}} for c in 'ABC']


def anchors():return {p:{a:dict.fromkeys('ABC',0 if a=='B0' else 1) for a in ('B0','B1','B2')} for p in ('qa','coding')}


def test_paired_gap_exports_and_negative_transfer_denominators(tmp_path):
 m=paired_metrics(records(),anchors(),1)
 assert m['complete'] and m['paired_qa_minus_coding']==pytest.approx(1/3)
 assert len(m['qa_pass_coding_fail'])==1 and m['qa_pass_coding_fail'][0]['context']=='C'
 assert m['coding_net_gain_over_b0']['A']==1 and m['coding_gap_to_b2']['C']==1
 assert m['negative_transfer']['matched_b0_harm_count'] is None
 board=save_leaderboard(tmp_path,{'mock':{'blackbox':m,'whitebox':{},'cost':{'total_tokens':12}}},anchors())
 assert board['rows'][0]['eligible'] and len(read(tmp_path/'qa_pass_coding_fail.json'))==1
 assert 'mock' in (tmp_path/'leaderboard.md').read_text()


def test_environment_errors_not_failed_business_or_gap():
 rows=records();rows[-1]['coding']['outcome']='env_error'
 m=paired_metrics(rows,anchors(),1)
 assert not m['complete'] and m['rates']['coding']['C']['rate'] is None
 assert m['paired_denominator']==2 and m['paired_qa_minus_coding']==0 and not m['qa_pass_coding_fail']
 rows[-1]['coding']['outcome']='parse_error';m=paired_metrics(rows,anchors(),1)
 assert m['complete'] and m['rates']['coding']['C']['denominator']==1
 with pytest.raises(ValueError):paired_metrics(rows+[rows[0]],anchors(),1)














from benchmark4.harness.tests.test_project import project, ScriptedProvider, offline_workspace
from benchmark4.harness.project_exam import exam_case
from benchmark4.harness.calls import BudgetedCalls


def test_project_pairing_uses_one_frozen_retrieval_for_both_tracks(project,tmp_path):
    class Adapter(LongContextConcatAdapter):
        def retrieve_with_sources(self,query):
            self.events.append(dict(sequence=99,text='trial mutation',kind='dialogue'))
            return super().retrieve_with_sources(query)
    adapter=Adapter();adapter.ingest([dict(sequence=0,kind='dialogue',text='MEMORY_CONTEXT_UNIQUE')])
    prompts=[];contexts=[]
    def provider(prompt,*,max_output):
        prompts.append(json.loads(prompt));return dict(text='{"result":{}}',usage_tokens=10)
    def coding(p,case,ctx,memory,provider,tokenizer,guard,folder):
        contexts.append(memory)
        guard.call(provider,'{"coding_probe":true}',tokenizer=tokenizer,max_output=32)
        return dict(outcome='pass',turns=1)
    report=exam_case(project,'amount',adapter,[],[],provider,Utf8BoundTokenizer(),
                     BudgetGuard(100000,enabled=True),tmp_path/'exam',1,coding=coding)
    qa=[p for p in prompts if 'team_record' in p]
    assert len(prompts)==6 and len(qa)==len(contexts)==3
    assert [p['team_record'] for p in qa]==contexts
    assert all('gold' not in p and 'expected' not in p for p in qa)
    assert len(adapter.events)==1 and all(x.count('trial mutation')==1 for x in contexts)
    assert report['complete'] and report['paired_denominator']==3
    assert report['accounted_tokens']==60


def test_project_env_abort_saves_partial_report(project,tmp_path):
    adapter=LongContextConcatAdapter();adapter.ingest([])
    calls=[]
    def provider(prompt,*,max_output):
        calls.append(prompt);return dict(text='{"result":{}}',usage_tokens=1)
    report=exam_case(project,'amount',adapter,[],[],provider,Utf8BoundTokenizer(),
        BudgetGuard(100000,enabled=True),tmp_path/'exam',1,
        coding=lambda *a:dict(outcome='env_error',turns=0))
    assert len(calls)==1 and not report['complete']
    assert report['planned']==3 and report['paired_denominator']==0 and report['paired_gap'] is None
    assert report['outcomes']['coding']=={'env_error':1}
    assert read(tmp_path/'exam/report.json')==report
    assert read(tmp_path/'exam/A_1/result.json')['coding']['outcome']=='env_error'


def test_shared_provider_failure_usage_unknown_not_zero(tmp_path):
    def broken(*args,**kwargs):raise EnvError('offline provider failure')
    guard=BudgetGuard(100000,enabled=True)
    calls=BudgetedCalls(broken,Utf8BoundTokenizer(),guard,
                        dict(max_output_tokens=32,prompt_overhead_tokens=0),tmp_path/'calls.json')
    with pytest.raises(EnvError): calls.call({'prompt':'test'},phase='verification')
    usage=calls.usage()
    assert usage['total_tokens'] is None and usage['known_tokens']==0
    assert usage['verification']['unconfirmed_usage'] and guard.spent>0
    saved=read(tmp_path/'calls.json')
    assert saved['records'][0]['provider_called'] and saved['records'][0]['error']=='EnvError'
    assert saved['budget_accounted_tokens']==guard.spent


@pytest.mark.parametrize('judge_env_error',[False,True])
def test_project_coding_memory_bridge_closes_workspace(project,tmp_path,monkeypatch,judge_env_error):
    from contextlib import contextmanager
    from benchmark4.harness import project_coding
    closed=[];prompts=[]
    @contextmanager
    def boxes(*args,**kwargs):
        with offline_workspace(*args,**kwargs) as box:
            def judge(*a,**kw):
                if judge_env_error: raise EnvError('mock judge unavailable')
                return dict(returncode=0,skipped=0,failed=0,passed_tests=['one'],failed_tests=[])
            box.judge=judge
            try:yield box
            finally:closed.append(True)
    monkeypatch.setattr(project_coding,'workspace',boxes)
    def provider(prompt,*,max_output):
        prompts.append(prompt);return dict(text='{"tool":"finish","arguments":{}}',usage_tokens=4)
    def invoke():
        return project_coding.code_with_memory(project,'amount','A','MEMORY_CONTEXT_UNIQUE',provider,
            Utf8BoundTokenizer(),BudgetGuard(100000,enabled=True),tmp_path/'coding')
    if judge_env_error:
        with pytest.raises(EnvError,match='mock judge unavailable'):invoke()
        assert closed==[True] and 'MEMORY_CONTEXT_UNIQUE' in prompts[0]
        assert project.seeds['amount']['qa']['anchor_contexts'].get('MEMORY') is None
        assert not (tmp_path/'coding/coding.json').exists()
        return
    result=invoke()
    assert result['outcome']==('env_error' if judge_env_error else 'pass')
    assert closed==[True] and 'MEMORY_CONTEXT_UNIQUE' in prompts[0]
    assert project.seeds['amount']['qa']['anchor_contexts'].get('MEMORY') is None
    candidate=read(tmp_path/'coding/candidate.json')
    assert set(candidate)==set(project.recipes['amount']['writable_paths'])
    assert read(tmp_path/'coding/coding.json')==result


def test_shared_usage_keeps_known_tokens_when_later_call_fails():
    count=[]
    def provider(*a,**kw):
        count.append(1)
        if len(count)==2:raise EnvError('offline')
        return dict(text='true',usage_tokens=7)
    calls=BudgetedCalls(provider,Utf8BoundTokenizer(),BudgetGuard(100000,enabled=True),
                        dict(max_output_tokens=32,prompt_overhead_tokens=0))
    assert calls.call({'a':1},phase='generation')=='true'
    assert calls.usage()['total_tokens']==7 and calls.usage()['known_tokens']==7
    with pytest.raises(EnvError):calls.call({'a':2},phase='verification')
    usage=calls.usage()
    assert usage['total_tokens'] is None and usage['known_tokens']==7
    assert usage['generation']['usage_tokens']==7 and not usage['generation']['unconfirmed_usage']
    assert usage['verification']['unconfirmed_usage'] and usage['budget_accounted_tokens']>7
