import json
from types import SimpleNamespace
import pytest
from benchmark4.harness.reset_circuit import reset


def test_reset_logs_decision_without_rewriting_source(tmp_path):
    source=tmp_path/'old'/'state.json';source.parent.mkdir()
    source.write_text(json.dumps(dict(case_id='fixture',stage=2,status='CIRCUIT_OPEN',failures={'3':2},gate=True)))
    original=source.read_bytes()
    out=tmp_path/'new';out.mkdir()
    project=SimpleNamespace(out=out,spec={'id':'fixture'})
    with pytest.raises(ValueError): reset(project,source,'')
    record=reset(project,source,'用户批准：修复协议并简化前提后重跑')
    state=json.loads((out/'state.json').read_text())
    assert state['stage']==0 and state['failures']['3']==0
    assert record['source_state']['failures']['3']==2
    assert source.read_bytes()==original
    assert len(list((out/'circuit_resets').glob('*.json')))==1
    with pytest.raises(ValueError): reset(project,source,'再次重置')
