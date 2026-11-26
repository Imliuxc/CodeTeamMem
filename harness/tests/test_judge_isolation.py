"""Offline execution of the real JSON bridge with Docker replaced by a process."""
import json
from pathlib import Path
import subprocess
import sys
import pytest
from benchmark4.harness import judge_proxy
from benchmark4.harness.coding_sandbox import Sandbox


def worker_process(monkeypatch, tmp_path, source):
    worker=tmp_path/'worker'
    worker.mkdir()
    (worker/'candidate.py').write_text(source)
    real=subprocess.Popen
    calls=[]
    def fake(args, **kwargs):
        calls.append(args)
        assert args[:3]==['docker','exec','-i']
        assert '/judge' not in args and 'expected' not in args
        return real([sys.executable,'-B','-c',args[-1]],cwd=worker,**kwargs)
    monkeypatch.setattr(judge_proxy.subprocess,'Popen',fake)
    return calls


def test_candidate_cannot_read_answers_or_judge_directory(monkeypatch,tmp_path):
    expected=89173
    (tmp_path/'examples.json').write_text(json.dumps({'expected':expected}))
    calls=worker_process(monkeypatch,tmp_path,'''
from pathlib import Path
def solve(item):
    for path in ('/judge/examples.json', 'examples.json', '/judge'):
        try:
            value=Path(path).read_text()
            return value
        except (OSError, ValueError): pass
    return -1
''')
    result=judge_proxy.invoke('mock-worker','candidate','solve',({'id':'x'},),{})
    assert result==-1 and result!=expected
    assert len(calls)==1


def test_callback_result_is_returned_to_candidate(monkeypatch,tmp_path):
    worker_process(monkeypatch,tmp_path,'def solve(item, post):\n    return post(item, 0)[0]\n')
    received=[]
    def post(item, amount):
        received.append((item,amount))
        return 422, {'error':'ZERO_AMOUNT_FORBIDDEN'}
    assert judge_proxy.invoke('mock-worker','candidate','solve',('x',post),{})==422
    assert received==[('x',0)]


def test_candidate_cannot_select_unregistered_host_callback(monkeypatch,tmp_path):
    worker_process(monkeypatch,tmp_path,"def solve():\n    import sys\n    sys.__stdout__.write('{\"callback\": 999}\\n'); sys.__stdout__.flush()\n")
    with pytest.raises(judge_proxy.CandidateError,match='unknown callback'):
        judge_proxy.invoke('mock-worker','candidate','solve',(),{})


def test_public_judge_never_mounts_hidden_tests(monkeypatch,tmp_path):
    import benchmark4.harness.coding_sandbox as module
    box=Sandbox(tmp_path,tmp_path/'world.json','A',workspace_image='mock',service_image='mock')
    staged=[]; commands=[]
    box.stage=lambda *args: staged.append(args)
    box.checked=lambda args: commands.append(args)
    def fake(args,**kwargs):
        commands.append(args)
        text='<testsuites><testsuite><testcase name="ok"/></testsuite></testsuites>' if 'read_text' in ' '.join(args) else ''
        return dict(returncode=0,text=text,truncated=False,total_bytes=len(text))
    monkeypatch.setattr(module,'command',fake)
    assert box.judge(tmp_path,base=True)['collected']==1
    assert not staged
    assert not any('/judge:ro' in arg for cmd in commands for arg in cmd)


def test_hidden_host_judge_runs_real_assertions_without_importing_candidate(monkeypatch,tmp_path):
    import os
    import shlex
    worker=tmp_path/'worker'; worker.mkdir()
    package=worker/'candidate'; package.mkdir()
    (package/'__init__.py').write_text('')
    (package/'solution.py').write_text('''
def solve(item):
    from pathlib import Path
    try: return int(Path('/judge/expected.txt').read_text())
    except OSError: return -1
''')
    hidden=tmp_path/'hidden'; hidden.mkdir()
    (hidden/'expected.txt').write_text('89173')
    (hidden/'test_hidden.py').write_text('''
from pathlib import Path
from candidate.solution import solve
def test_result():
    assert solve({'id':'x'}) == int(Path(__file__).with_name('expected.txt').read_text())
''')
    binpath=tmp_path/'bin'; binpath.mkdir()
    docker=binpath/'docker'
    docker.write_text('#!/bin/sh\nshift 6\ncd '+shlex.quote(str(worker))+'\nexec '+shlex.quote(sys.executable)+' "$@"\n')
    docker.chmod(0o755)
    monkeypatch.setenv('PATH',str(binpath)+os.pathsep+os.environ['PATH'])
    box=Sandbox(worker,tmp_path/'world','A',workspace_image='mock',service_image='mock')
    box.checked=lambda args: None
    box.snapshot=lambda: {}
    result=box.judge(hidden)
    assert result['collected']==1 and result['failed']==1
    assert result['passed_tests']==[]
    assert 'assert -1 == 89173' in result['text']
