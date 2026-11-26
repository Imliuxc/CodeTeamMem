from copy import deepcopy
import json
import pytest
from benchmark4.harness.factory import Factory, CircuitOpen
from benchmark4.harness.common import write, read
from benchmark4.harness.act_stream_builder import build


def test_transitions_and_gates():
    f = Factory()
    called = []
    def success(stage): called.append(stage); return True
    assert f.advance(1, success)['status'] == 'GATE'
    with pytest.raises(ValueError, match='approve'): f.advance(2, success)
    assert called == [1]
    f.advance(2, success, approve=True)
    assert f.advance(3, success, approve=True)['status'] == 'GATE'
    assert f.advance(4, success, approve=True)['status'] == 'LOCKED'
    assert f.advance(5, success, approve=True)['status'] == 'COMPLETE'
    with pytest.raises(ValueError): f.advance(4, success, approve=True)
    assert called == [1,2,3,4,5]


def test_two_failures_persist():
    f = Factory()
    with pytest.raises(ValueError): f.advance(2, lambda _: True)
    assert f.state['failures'] == {}
    with pytest.raises(ValueError): f.advance(1, lambda _: False, mode='auto')
    assert f.state['status'] == 'FAILED'
    f = Factory(json.loads(json.dumps(f.state)))
    with pytest.raises(CircuitOpen): f.advance(1, lambda _: False, mode='auto')
    assert f.state['stage'] == 0 and f.state['status'] == 'CIRCUIT_OPEN'
    calls = []
    with pytest.raises(CircuitOpen): f.advance(1, lambda s: calls.append(s))
    assert calls == []


def test_auto():
    f = Factory()
    for stage in range(1,6): f.advance(stage, lambda _: True, mode='auto')
    assert f.state['status'] == 'COMPLETE' and not f.state['gate']














def test_kept_factory_missing_evidence_fails_closed(tmp_path):
    f=Factory()
    def runner(stage):return read(tmp_path/'missing-evidence.json')
    with pytest.raises(FileNotFoundError): f.advance(1,runner,mode='auto')
    assert f.state['stage']==0 and f.state['status']=='FAILED'
    assert f.state['failures']=={'1':1}
