import pytest
from benchmark4.harness.common import read
from benchmark4.harness.memory_adapters.baselines import LongContextConcatAdapter,NaiveChunkRAGAdapter
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.stage1_errors import EnvError
from benchmark4.harness.calls import BudgetedCalls





def test_concat_keeps_entire_chronological_stream_and_private_metadata_out():
 events=[{'seq':i,'kind':'dialogue','text':str(i),'fact_ids':['SECRET']} for i in range(15)]
 a=LongContextConcatAdapter();a.ingest(list(reversed(events)));text=a.retrieve('ignored',limit=1)
 assert text.index('[0 /')<text.index('[14 /') and 'SECRET' not in text
 assert len(a.dump_memories())==15 and a.retrieve('',limit=0)==''
 a.dump_memories()[0]['text']='mutated';assert a.events[0]['text']=='0'


def test_rag_chunking_chinese_search_and_reproducibility():
 events=[{'seq':0,'kind':'tool_log','text':'天气与颜色无关。'*20},{'seq':1,'kind':'dialogue','text':'退款执行回执协议，失败记录保留。'}]
 a=NaiveChunkRAGAdapter(chunk_chars=50,overlap=8,top_k=1);a.ingest(events)
 text=a.retrieve('退款回执失败记录');assert '退款执行回执' in text and len(a.dump_memories())>2
 b=NaiveChunkRAGAdapter(chunk_chars=50,overlap=8,top_k=1);b.ingest(events)
 assert text==b.retrieve('退款回执失败记录') and a.last_retrieval==b.last_retrieval
 assert a.retrieve('',limit=0)==''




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
