import json
import os
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import pytest
from benchmark4.visualization.v2board.store import Store, status, parse_answer
from benchmark4.visualization.v2board.server import make_server


def put(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data))
    return p


@pytest.fixture
def evidence(tmp_path):
    v = tmp_path / 'datasets/p/artifacts/v1'
    put(v / 'stage1_compile/c/static_check.json', {'passed': True, 'checks': []})
    put(v / 'state.json', {'stage': 2, 'status': 'RUNNING'})
    item = {'item_id': 'val/c/A/prior_probe/0', 'regime': 'prior_probe', 'context': 'A', 'repeat': 0,
            'snapshot': {'items': [{'id': 'x', 'paid': 99}, {'id': 'y', 'paid': 20}]}, 'expected': {'x': 600, 'y': 0}}
    put(v / 'cases/c/stage2_qa.json', {'records': [{'item': item, 'prompt': 'full prompt',
        'raw_answer': 'reason<FINAL>{"result":{"x":600,"y":800}}</FINAL>', 'outcome': 'model_wrong'}]})
    put(v / 'stage1_compile/c/instances.json', [{'id': 'x', 'points': ['MP1'], 'set': 'validation', 'context': 'A'}])
    return tmp_path, v


def test_discovery_and_summary(evidence):
    root, v = evidence
    put(root / 'datasets/old/artifacts/v0/state.json', {'stage': 1})
    other = root / 'datasets/p/artifacts/v2/stage1_compile/c/static_check.json'
    put(other, {'passed': False})
    os.utime(other, (2000000000, 2000000000))
    s = Store(root)
    data = s.overview()
    assert [x['version'] for x in data['versions']] == ['v2', 'v1']
    assert data['versions'][1]['cases'][0]['stages'][1]['status'] == 'running'
    assert not any(p.name == 'stage2_qa.json' for p in s.cache)
    assert 'records' not in json.dumps(data)


@pytest.mark.parametrize('report,state,expected', [
    ({}, {}, 'pending'), ({'passed': True}, {}, 'passed'),
    ({'passed': False}, {}, 'failed'), ({'complete': False}, {}, 'evidence_insufficient'),
    ({'passed': True}, {'stage': 2, 'gate': True}, 'gate'),
    ({'passed': True}, {'stage': 2, 'status': 'FAILED'}, 'failed'),
    ({}, {'stage': 2, 'status': 'NEEDS_HUMAN'}, 'evidence_insufficient'),
    ({}, {'stage': 2, 'status': 'RUNNING'}, 'running')])
def test_status(report, state, expected):
    assert status(report, state, 2) == expected


def test_cache_and_partial(evidence):
    root, v = evidence
    s = Store(root)
    p = v / 'cases/c/stage2_qa.json'
    a = s.read(p)
    assert s.read(p) is a and s.reads == 1
    s.stage2(v, 'c')
    n = s.reads
    s.call(v, 'c', '0')
    s.call(v, 'c', '0')
    assert s.reads == n + 1  # only instances loaded lazily
    put(p, {'records': []})
    assert s.read(p) == {'records': []}
    p.write_text('{')
    assert s.read(p)['availability'] == 'missing'
    n = s.reads
    s.read(p)
    assert s.reads == n


def test_call_diff(evidence):
    root, v = evidence
    d = Store(root).call(v, 'c', '0')
    assert d['orders'][0]['correct'] is True
    assert d['orders'][0]['memory_points'] == ['MP1']
    assert d['orders'][1]['correct'] is False
    assert d['orders'][1]['answer'] == 800
    assert d['orders'][1]['memory_points'] == 'missing'
    assert d['record']['prompt'] == 'full prompt'


@pytest.mark.parametrize('raw', ['{"result":{"x":1}}', '<FINAL>{"result":{"x":true}}</FINAL>',
    '<FINAL>{"result":{"x":1,"x":1}}</FINAL>', '<FINAL>{"result":{"x":1}}</FINAL>tail',
    '```<FINAL>{"result":{"x":1}}</FINAL>```', '<FINAL>{"result":{"z":1}}</FINAL>'])
def test_strict_parser(raw):
    parsed, reason = parse_answer(raw, {'x': 1})
    assert parsed is None and reason


def test_jobs(tmp_path):
    p = tmp_path / 'reports/codex_jobs/job.log'
    p.parent.mkdir(parents=True)
    p.write_text('codex exec -m test-model\nworking\n')
    os.utime(p, (100, 100))
    s = Store(tmp_path)
    assert s.jobs(now=2000)['jobs'][0]['stalled'] is True
    with p.open('a') as f:
        f.write('Reconnecting\nwaiting for network\nrequest timed out\n')
    j = s.jobs(now=2001)['jobs'][0]
    assert j['stalled'] is True and j['model'] == 'test-model'
    assert j['lines'][-1] == 'working'
    with p.open('a') as f:
        f.write('exit=7\n')
    j = s.jobs(now=2002)['jobs'][0]
    assert j['status'] == 'finished' and j['exit'] == 7 and j['stalled'] is False


def test_server_and_never_env(evidence, monkeypatch):
    root, v = evidence
    original = Path.open
    def guarded(self, *a, **kw):
        assert self.name != '.env', 'must never open .env'
        return original(self, *a, **kw)
    monkeypatch.setattr(Path, 'open', guarded)
    (v / 'escape.json').symlink_to(root / '.env')
    srv = make_server(root, 0)
    assert srv.server_address[0] == '127.0.0.1'
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = 'http://127.0.0.1:' + str(srv.server_port)
    try:
        for path in ['/', '/app.js', '/api/overview', '/api/jobs', '/api/files?project=p&version=v1',
                     '/api/stage2?project=p&version=v1&case=c', '/api/call?project=p&version=v1&case=c&id=0']:
            with urlopen(base + path) as response:
                assert response.status == 200
        for method in ['POST', 'PUT', 'DELETE', 'PATCH']:
            with pytest.raises(HTTPError) as exc:
                urlopen(Request(base + '/api/overview', method=method))
            assert exc.value.code == 501
        for name in ['.env', 'escape.json', '../state.json']:
            with pytest.raises(HTTPError):
                urlopen(base + '/api/file?project=p&version=v1&name=' + name)
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join()


def test_missing_planned_cells(evidence):
    root, v = evidence
    put(v / 'stage2_inputs/c/config.json', {'prior_probe': {'runs': 2}, 'qa': {'repeats': 1}, 'stage2': {'single_role_repeats': 1}})
    put(v / 'stage1_compile/c/contexts.json', {'A': {}, 'B': {}})
    put(v / 'stage1_compile/c/skeleton.json', [{'role': 'backend'}])
    d = Store(root).stage2(v, 'c')
    assert len(d['cells']) == 10
    missing = [x for x in d['cells'] if x['id'] is None]
    assert len(missing) == 9 and all(x['outcome'] == 'missing' for x in missing)


def test_tail_noise_does_not_reset_progress(tmp_path):
    p = tmp_path / 'reports/codex_jobs/noisy.log'
    p.parent.mkdir(parents=True)
    p.write_text('model: test\nreal progress\n')
    os.utime(p, (100, 100))
    s = Store(tmp_path)
    s.jobs(now=101)
    with p.open('a') as f:
        f.write('Reconnecting\n' * 4000)
    j = s.jobs(now=2000)['jobs'][0]
    assert j['stalled'] is True and j['last_meaningful'] == 100
