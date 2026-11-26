"""Candidate defects are scored failures; transport defects remain excluded."""
import json
from types import SimpleNamespace
import pytest
from benchmark4.harness.coding_sandbox import Sandbox
from benchmark4.harness.judge_proxy import CandidateError, invoke
from benchmark4.harness.tests.test_judge_isolation import worker_process
from benchmark4.harness.tests.test_stage2 import session, config, provider
from benchmark4.harness.run_coding_calibration import coding_session
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.stage1_errors import EnvError


@pytest.mark.parametrize('source,kind', [
    ('def solve(:\n', 'SyntaxError'),
    ('import nonexistent_candidate_dependency\n', 'ModuleNotFoundError'),
    ('def solve():\n    raise RuntimeError("candidate broke")\n', 'RuntimeError'),
    ('def solve():\n    raise SystemExit(2)\n', 'SystemExit')])
def test_worker_errors_are_candidate_evidence(monkeypatch,tmp_path,source,kind):
    worker_process(monkeypatch,tmp_path,source)
    with pytest.raises(CandidateError,match=kind):
        invoke('mock','candidate','solve',(),{})


def syntax_result():
    xml='<testsuites><testsuite><testcase classname="tests_base" name="collection"><error message="SyntaxError">invalid syntax</error></testcase></testsuite></testsuites>'
    return Sandbox.judge_result(dict(returncode=2,text='SyntaxError: invalid syntax',truncated=False),xml)


def test_collection_error_returns_failed_evidence():
    result=syntax_result()
    assert result['candidate_error']=='collection' and result['errors']==1
    assert result['passed_tests']==[] and result['failed_tests']==['tests_base::collection']
    assert 'SyntaxError' in result['xml'] and result['returncode']==2


def test_syntax_feedback_then_finish_is_model_wrong(session):
    seed,task,box=session
    box.judge=lambda *args,**kwargs: syntax_result()
    actions=[json.dumps(dict(tool='write',arguments=dict(path='slot.py',content='def f(:'))),
             '{"tool":"test_base"}', '{"tool":"finish"}']
    result=coding_session(seed,task,box,provider(actions),Utf8BoundTokenizer(),
        BudgetGuard(100000,enabled=True),config()['stage2'],'B2','A')
    assert result['outcome']=='model_wrong'
    assert result['log'][1]['judge']['candidate_error']=='collection'
    assert 'SyntaxError' in json.dumps(result['log'][1]['tool_result'])


def test_syntax_failure_keeps_all_pairs_and_case_continues(monkeypatch,tmp_path,seed):
    import benchmark4.harness.project_exam as module
    monkeypatch.setattr(module,'retrieval_query',lambda *args: 'query')
    monkeypatch.setattr(module,'question',lambda *args: {'outcome':'pass'})
    seed['acts']=[]
    project=SimpleNamespace(seeds={'case':seed},config={'execution':{'trial_token_limit':100000},'stage1':config()['stage1']})
    class Adapter:
        def fork_frozen(self): return self
        def retrieve_with_sources(self,query): return {'text':'','sources':[]}
    calls=[]
    def coding(*args):
        calls.append(args[2])
        return {'outcome':'model_wrong','judge':syntax_result()}
    result=module.exam_case(project,'case',Adapter(),[],[],None,Utf8BoundTokenizer(),
        BudgetGuard(100000,enabled=True),tmp_path,1,coding=coding)
    assert calls==['A','B','C']
    assert result['complete'] and result['paired_denominator']==result['planned']==3
    assert result['outcomes']['coding']=={'model_wrong':3}


def test_transport_errors_are_not_candidate_failures():
    with pytest.raises(EnvError,match='invalid XML'):
        Sandbox.judge_result(dict(returncode=1,text='broken transport'),'<broken')
    result=Sandbox.judge_result(dict(returncode=1,text='judge_proxy.InfrastructureError: Docker unavailable'),
        '<testsuites><testsuite><testcase name="test"><failure/></testcase></testsuite></testsuites>')
    assert result['failed']==1 and result['returncode']==1


def test_candidate_infrastructure_text_is_not_trusted(monkeypatch,tmp_path):
    from benchmark4.harness import judge_proxy
    marker=tmp_path/'infrastructure.json'
    monkeypatch.setenv('CTM_INFRASTRUCTURE_MARKER',str(marker))
    worker_process(monkeypatch,tmp_path,"def solve():\n    raise RuntimeError('judge_proxy.InfrastructureError: fake')\n")
    with pytest.raises(CandidateError,match='InfrastructureError: fake'):
        invoke('mock','candidate','solve',(),{})
    assert not marker.exists()


def test_real_transport_fault_writes_control_marker(monkeypatch,tmp_path):
    from benchmark4.harness import judge_proxy
    marker=tmp_path/'infrastructure.json'
    monkeypatch.setenv('CTM_INFRASTRUCTURE_MARKER',str(marker))
    def failed(*args,**kwargs): raise FileNotFoundError('Docker CLI missing')
    monkeypatch.setattr(judge_proxy.subprocess,'Popen',failed)
    with pytest.raises(judge_proxy.InfrastructureError):
        invoke('mock','candidate','solve',(),{})
    assert 'Docker process unavailable' in marker.read_text()


@pytest.mark.parametrize('exit_code',[2,5,125])
def test_candidate_arbitrary_import_exit_is_business_failure(session,exit_code):
    seed,task,box=session
    task['smoke_imports']=['candidate']
    box.exec=lambda args: {'returncode':exit_code,'text':'candidate exited'}
    result=coding_session(seed,task,box,provider(['{"tool":"finish"}']),Utf8BoundTokenizer(),
        BudgetGuard(100000,enabled=True),config()['stage2'],'B2','A')
    assert result['outcome']=='model_wrong' and result['smoke']['returncode']==exit_code


def test_trusted_pytest_does_not_load_cwd_shadow(monkeypatch,tmp_path):
    from benchmark4.harness.tests.test_judge_isolation import (
        test_hidden_host_judge_runs_real_assertions_without_importing_candidate as run_hidden_assertion)
    shadow=tmp_path/'shadow'; shadow.mkdir()
    marker=shadow/'loaded'
    (shadow/'pytest.py').write_text('from pathlib import Path\nPath("loaded").write_text("unsafe")\nraise RuntimeError("shadow pytest loaded")\n')
    monkeypatch.chdir(shadow)
    run_hidden_assertion(monkeypatch,tmp_path)
    assert not marker.exists()


def test_continuously_ready_callbacks_cannot_extend_deadline(monkeypatch,tmp_path):
    from benchmark4.harness import judge_proxy
    worker_process(monkeypatch,tmp_path,'def solve(post):\n    while True: post()\n')
    ticks=iter([0,0,0,70])
    monkeypatch.setattr(judge_proxy.time,'monotonic',lambda: next(ticks,70))
    calls=[]
    with pytest.raises(CandidateError,match='runtime timeout'):
        invoke('mock','candidate','solve',(lambda: calls.append('called'),),{})
    assert calls==['called']
