import json
from threading import Barrier
import pytest
from benchmark4.harness.project_factory import Batch
from benchmark4.harness.memory_adapters.baselines import LongContextConcatAdapter, NaiveChunkRAGAdapter
from benchmark4.harness.stage1_errors import EnvError

def test_parallel_failure_is_local_and_budget_is_reserved(tmp_path):
    barrier = Barrier(2)
    def task(case,guard):
        barrier.wait(timeout=3)
        if case=='amount':
            raise EnvError('private failure')
        guard.spent = 3
        return 'passed'
    batch = Batch(10)
    result = batch.run(["amount","reporting"],5,task,tmp_path/'report.json')
    assert result['amount']['status']=='env_error'
    assert result['reporting']['status']=='ok' and batch.remaining==7
    short = batch.run(['amount'],8,task,tmp_path/'short.json')
    assert short['amount']['status']=='budget_stop'


@pytest.mark.parametrize('adapter',[LongContextConcatAdapter,NaiveChunkRAGAdapter])
def test_atomic_sources(adapter):
    memory = adapter()
    memory.ingest([dict(seq=0,kind='dialogue',role='pm',text='税率三点。')])
    copy = memory.fork_frozen()
    retrieval = copy.retrieve_with_sources('税率')
    assert retrieval['sources'][0]['seq']==0
    assert '税率三点。' in retrieval['text']
    assert not getattr(memory,'last_retrieval',[])


def test_wire_requests_preserve_native_type_and_order():
    from benchmark4.harness.run_qa_calibration import parse_exact
    schema={'requests':'ordered_id_amount_list'}
    def parsed(*amounts):
        return parse_exact(json.dumps({'requests':[{'id':str(i),'amount':a}
                                                   for i,a in enumerate(amounts)]}),schema)
    assert parsed(800)!=parsed('800')
    assert parsed('8.00')!=parsed('8.0') and parsed(800,335)!=parsed(335,800)
    assert parsed()=={'requests':[]}
    for invalid in (True,800.0,None):
        with pytest.raises(ValueError):
            parsed(invalid)
