"""Deterministic scheduler and artifact-index regression tests, with no external services."""
from contextlib import closing
import json
from pathlib import Path
import threading

import pytest

from benchmark4.visualization.scan_index import ScanIndex, scan_interval


@pytest.fixture
def fixture(tmp_path):
    root=tmp_path/'dataset'
    folder=root/'demo/artifacts/v/cases/c'
    folder.mkdir(parents=True)
    qa=folder/'stage2_qa.json'
    qa.write_text(json.dumps({'records':[{'prompt':'original','outcome':'pass'}]}))
    (root/'demo/artifacts/v/stage1_compile').mkdir(parents=True)
    index=ScanIndex(tmp_path,root)
    index.scan()
    assert index.error is None
    run=index.document('runs')[0]['id']
    return index,run,qa


@pytest.mark.parametrize('invalid',[0,-1,'nan','inf','abc'])
def test_invalid_intervals(invalid):
    with pytest.raises(ValueError): scan_interval(invalid)


@pytest.mark.parametrize('configured',[None,60])
def test_period_starts_after_each_completed_scan(tmp_path,configured):
    kwargs={} if configured is None else {'interval':configured}
    index=ScanIndex(tmp_path,tmp_path/'datasets',**kwargs)
    events=[]
    class Clock:
        def wait(self,delay):
            events.append(('wait',delay))
            return events.count(('scan',0))==3
    index.stop_event=Clock()
    index.scan=lambda:events.append(('scan',0))
    index.start()
    index.thread.join(2)
    assert events==[('scan',0),('wait',configured or 10)]*3


def test_concurrent_scan_does_not_queue(fixture,monkeypatch):
    index,_,_=fixture
    entered,release=threading.Event(),threading.Event()
    calls=[]
    def slow(c):
        calls.append(1);entered.set()
        assert release.wait(2)
    monkeypatch.setattr(index,'_collect',slow)
    worker=threading.Thread(target=index.scan)
    worker.start()
    try:
        assert entered.wait(2)
        index.scan()
        assert calls==[1]
    finally:
        release.set();worker.join(2)
    assert calls==[1]


def test_multiple_tabs_and_idle_scan_never_read_artifact_bodies(fixture,monkeypatch):
    index,run,_=fixture
    cursor=index.status(0)['cursor']
    gid=index.document('overview/'+run)['groups'][0]['id']
    def forbidden(*args,**kwargs): pytest.fail('artifact read during idle poll')
    for name in ('read','glob','entries','catalog','runs'):
        monkeypatch.setattr(index.discovery,name,forbidden)
    monkeypatch.setattr(index.recordings,'report',forbidden)
    for _ in range(5):
        assert index.document('runs')[0]['id']==run
        index.document('overview/'+run)
        assert index.query(run,gid)[0]['outcome']=='pass'
        rec=index.document('recordings')[0]['id']
        assert index.recording(rec)['call_count']==1
        assert index.recording(rec,'calls')[0]['outcome']=='pass'
        assert index.status(cursor)['changed']==[]
    index.scan()
    assert index.error is None and index.status(cursor)['changed']==[]


def test_partial_json_last_good_restart_and_catch_up(fixture,tmp_path):
    index,run,qa=fixture
    cursor=index.status(0)['cursor']
    gid=index.document('overview/'+run)['groups'][0]['id']
    qa.write_text('{"records":[')
    index.scan()
    assert index.error is None and index.status(cursor)['pending']
    assert len(index.query(run,gid))==1
    rec=index.document('recordings')[0]['id']
    assert index.recording(rec)['call_count']==1
    with pytest.raises(ValueError): index.query(run,gid,'0')
    qa.write_text(json.dumps({'records':[{'prompt':str(i)} for i in range(3)]}))
    assert len(index.query(run,gid))==1
    index.scan()
    index=ScanIndex(tmp_path,index.reviews.root,60)
    index.scan()
    status=index.status(cursor)
    assert run in status['changed'] and rec in status['changed'] and not status['pending']
    assert [x['id'] for x in index.query(run,gid)]==['0','1','2']
    assert index.query(run,gid,'2')['fields']['prompt']=='2'
    assert index.status(status['cursor'])['changed']==[]


def test_jsonl_tail_partial_append_and_replacement(fixture,monkeypatch,tmp_path):
    index,run,qa=fixture
    stream=qa.parents[2]/'public_stream.jsonl'
    stream.parent.mkdir(parents=True,exist_ok=True)
    def line(text):
        return json.dumps(dict(kind='dialogue',role='r',text=text)).encode()+b'\n'
    stream.write_bytes(line('a')+line('b')[:-2])
    index.scan()
    gid=next(g['id'] for g in index.document('overview/'+run)['groups'] if g['stage']==4)
    def count(): return len(index.query(run,gid))
    assert count()==1
    with stream.open('ab') as f: f.write(line('b')[-2:]+line('c'))
    original=index.discovery.describe
    visited=[]
    def traced(g,row,i):
        visited.append(i)
        return original(g,row,i)
    monkeypatch.setattr(index.discovery,'describe',traced)
    index.scan()
    assert visited==[1,2] and count()==3
    assert index.query(run,gid,'2')['history'][0]['text']=='a'
    replacement=stream.with_suffix('.tmp')
    replacement.write_bytes(line('replacement'));replacement.replace(stream)
    with pytest.raises(ValueError): index.query(run,gid,'0')
    index.scan()
    assert count()==1 and index.query(run,gid,'0')['fields']['text']=='replacement'
    with closing(index.connect()) as c:
        assert c.execute('SELECT count(*) FROM lines').fetchone()[0]==1
