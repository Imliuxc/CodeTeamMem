import json
import pytest
from benchmark4.harness import coding_sandbox as mod
from benchmark4.harness.stage1_errors import EnvError


def test_failure_diagnostics_before_cleanup(tmp_path, monkeypatch, capsys):
    profile = tmp_path / 'world.json'
    profile.write_text('{}')
    box = mod.Sandbox(tmp_path, profile, 'C2', workspace_image='worker', service_image='world')
    calls = []
    def command(args, **kwargs):
        calls.append(args)
        if args[:2] == ['docker', 'logs']:
            return {'returncode': 0, 'text': 'unknown world profile: C2'}
        if '--format' in args:
            return {'returncode': 0, 'text': '{"Status":"exited","ExitCode":2}'}
        return {'returncode': 0, 'text': ''}
    monkeypatch.setattr(mod, 'command', command)
    monkeypatch.setattr(mod.time, 'sleep', lambda _: None)
    monkeypatch.setattr(box, 'stage', lambda *args: None)
    monkeypatch.setattr(box, 'exec', lambda *args: {'returncode': 1, 'text': 'Name or service not known'})
    with pytest.raises(EnvError, match='did not become ready'):
        box.__enter__()
    output = capsys.readouterr().err
    evidence = json.loads(output.split('SANDBOX_STARTUP_DIAGNOSTICS ', 1)[1])
    assert 'unknown world profile' in evidence['world_logs']['text']
    assert {'world_state', 'world_networks', 'worker_networks', 'network_endpoints'} <= evidence.keys()
    last_probe = max(i for i, args in enumerate(calls) if 'inspect' in args or 'logs' in args)
    first_cleanup = min(i for i, args in enumerate(calls) if args[:2] == ['docker', 'rm'])
    assert last_probe < first_cleanup
    assert all(box.network in args or box.service in args or box.worker in args or box.volume in args or box.config_volume in args for args in calls)


def test_capture_failure_preserves_cleanup(tmp_path, monkeypatch, capsys):
    box = mod.Sandbox(tmp_path, tmp_path/'world', 'A', workspace_image='worker', service_image='world')
    monkeypatch.setattr(mod, 'command', lambda *a, **kw: (_ for _ in ()).throw(EnvError('timeout')))
    box.capture_startup_diagnostics()
    assert box.startup_diagnostics['world_state'] == {'capture_error': 'EnvError'}
    assert 'capture_error' in capsys.readouterr().err
