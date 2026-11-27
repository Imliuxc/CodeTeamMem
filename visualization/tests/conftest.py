from pathlib import Path
import socket
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import pytest


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    original = socket.socket.connect
    def local_only(sock, address):
        if not isinstance(address,tuple) or address[0] not in {'127.0.0.1','::1','localhost'}:
            raise AssertionError('external network forbidden')
        return original(sock,address)
    monkeypatch.setattr(socket.socket,'connect',local_only)
    def no_process(*args, **kwargs): raise AssertionError('Docker/model subprocess forbidden')
    monkeypatch.setattr(subprocess,'run',no_process)
    monkeypatch.setattr(subprocess,'Popen',no_process)


@pytest.fixture(autouse=True)
def isolated_sqlite(monkeypatch, tmp_path):
    """Reject accidental connections to persistent run databases, including reads.

    SQLite readers can update WAL shared memory, so every test database must
    live below that test's temporary root. Never silently redirect a bad path.
    """
    import sqlite3
    original = sqlite3.connect

    def connect(database, *args, **kwargs):
        if str(database) != ':memory:':
            path = Path(database).resolve()
            assert tmp_path.resolve() in path.parents, (
                'test SQLite database must use tmp_path: ' + str(path))
        return original(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, 'connect', connect)
