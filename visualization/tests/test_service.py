"""Preserved durable-store invariants; dashboard serving never constructs this store."""
import json
import pytest
from benchmark4.visualization.store import Store, DEFAULT_ROOT


def test_store_recovery_and_project_isolation(tmp_path):
    store = Store(tmp_path / 'runtime')
    running = {'status': 'RUNNING', 'revision': 2, '_private': 'hidden'}
    completed = {'status': 'COMPLETE', 'revision': 4}
    first = store.create('fixture', {'private': 'secret'}, {'one': running, 'two': completed})
    second = store.create('fixture', {}, {'one': completed})
    store = Store(tmp_path / 'runtime')
    store.recover()
    assert store.state(first, 'one')['status'] == 'INTERRUPTED'
    assert store.state(first, 'one')['revision'] == 3
    assert store.state(first, 'two') == completed
    assert store.state(second, 'one') == completed
    assert '_private' not in json.dumps(store.view(first))
    assert 'secret' not in json.dumps(store.view(first))
    before = store.events(first)
    store.recover()
    assert store.events(first) == before
    assert before[-1]['kind'] == 'interrupted'


def test_event_cursor_and_missing_run(tmp_path):
    store = Store(tmp_path / 'runtime')
    state = {'status': 'COMPLETE', 'revision': 0}
    run = store.create('fixture', {}, {'one': state})
    for n in range(105):
        store.save(run, 'one', state, 'sample', {'n': n})
    first = store.events(run)
    second = store.events(run, first[-1]['seq'])
    assert len(first) == 100 and len(second) == 6
    assert len({e['seq'] for e in first + second}) == 106
    with pytest.raises(ValueError):
        store.events(run, -1)
    with pytest.raises(KeyError):
        store.view('missing')


def test_sqlite_guard_rejects_persistent_runtime_before_open():
    import sqlite3
    with pytest.raises(AssertionError, match='test SQLite database must use tmp_path'):
        sqlite3.connect(DEFAULT_ROOT / 'review.sqlite3')
