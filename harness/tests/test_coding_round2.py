import json
from types import SimpleNamespace as NS
import pytest
from benchmark4.harness.coding_protocol import for_coding, request, tool_schemas, submission_metrics
from benchmark4.harness.stage1_provider import OpenAIResponsesProvider
from benchmark4.harness.tests.test_v2_coding import project, mock_workspace
from test_stage2 import session
from benchmark4.harness.run_coding_calibration import coding_session
from benchmark4.harness.run_qa_calibration import stage1_config
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.budget_guard import BudgetGuard


def test_native_reasoning_temperature_and_replay():
    seen=[]
    response=NS(output_text='先检查边界，再实现。',id='r',status='completed',usage=NS(input_tokens=2,output_tokens=3,total_tokens=5),output=[NS(type='function_call',name='snapshot',arguments='{}',call_id='c')])
    original=OpenAIResponsesProvider(model='fixture',enabled=True,client=NS(responses=NS(create=lambda **kw: seen.append(kw) or response)),temperature=0)
    result=for_coding(original)(json.dumps(request({},[])),max_output=100)
    assert result['reasoning_text']==response.output_text
    assert seen[0]['temperature']==.7 and original.temperature==0
    replay=request({},[dict(action=json.loads(result['text']),result={},call_id='c',reasoning_text=result['reasoning_text'])])
    assert replay['input'][1]==dict(role='assistant',content=response.output_text)
    assert replay['input'][2]['type']=='function_call'
    assert replay['input'][3]['type']=='function_call_output'


def test_snapshot_fixed_description_and_first_repeat(session):
    desc=next(t['description'] for t in tool_schemas() if t['name']=='snapshot')
    assert all(x in desc for x in ('fixed for this trial','world','same data'))
    s,t,b=session
    def model(*a,**k): return dict(text='{"tool":"snapshot","arguments":{"plan":"执行并检查本步操作。"}}',reasoning_text='检查世界。',usage_tokens=1)
    r=coding_session(s,t,b,model,Utf8BoundTokenizer(),BudgetGuard(100000,enabled=True),stage1_config()['stage2'],'B2','A')
    assert r['turns']==7
    assert r['log'][0]['tool_result']['content']==r['log'][1]['tool_result']['content']
    assert r['log'][1]['tool_result']['notice']=='世界状态未变化；请开始实现、运行公开测试或提交'
    assert r['log'][0]['reasoning_text']=='检查世界。'
    assert '检查世界。' in r['log'][1]['prompt']


@pytest.mark.parametrize('condition',['coding_hinted','coding_natural'])
def test_saved_hint_in_actual_header(project,tmp_path,condition):
    from benchmark4.harness import v2_coding as coding
    from benchmark4.harness.v2_exam import coding_trial
    task,_=coding.build_task(project,'clawback_01'); prompts=[]
    def model(prompt,**kw):
        prompts.append(json.loads(json.loads(prompt)['input'][0]['content']))
        return dict(text='{"tool":"finish","arguments":{"plan":"执行并检查本步操作。"}}',usage_tokens=1)
    coding_trial(project,'clawback_01','A','memory',condition,model,Utf8BoundTokenizer(),BudgetGuard(100000,enabled=True),tmp_path/'trial',mock_workspace)
    if condition=='coding_hinted': assert prompts[0]['instruction']['hint']==task['hint']
    else: assert 'hint' not in prompts[0]['instruction']


def test_submission_denominators():
    assert submission_metrics([dict(outcome='model_wrong')])['resolved_given_submitted'] is None
    m=submission_metrics([dict(outcome='pass',judge={}),dict(outcome='model_wrong',judge={}),dict(outcome='parse_error')])
    assert m['submission_rate']==2/3 and m['resolved_given_submitted']==1/2


@pytest.mark.parametrize('early',[True,False])
def test_decisions_excluded_from_all_bindings_and_review_bundles(project,monkeypatch,early):
    from benchmark4.harness import v2_qa as qa
    from benchmark4.harness.stage_binding import chain
    from benchmark4.harness.project import save
    assert all(not any('DECISIONS.md' in p for p in b['files']) for b in chain(project).values())
    save(project.case_dir('clawback_01')/'stage2_qa.json',{})
    monkeypatch.setattr(qa,'replay',lambda *a:dict(qa_gate=dict(passed=True)))
    class Captured(Exception): pass
    def reviewer(bundle,*args):
        paths=json.loads((bundle/'manifest.json').read_text())
        assert not any('DECISIONS.md' in p for p in paths)
        raise Captured
    with pytest.raises(Captured): qa.review(project,reviewer=reviewer,early=early)


@pytest.mark.parametrize('arguments', [{}, {'plan': 'x'*401}, {'plan': 7}])
def test_plan_protocol_feedback_and_recovery(session, arguments):
    s,t,b=session
    actions=iter([dict(tool='write',arguments={**arguments,'path':'slot.py','content':'bad'}),
                  dict(tool='finish',arguments={'plan':'检查后提交。'})])
    def model(*a,**k):
        return dict(text=json.dumps(next(actions,dict(tool='finish',arguments={'plan':'确认提交。'}))),usage_tokens=1)
    r=coding_session(s,t,b,model,Utf8BoundTokenizer(),BudgetGuard(100000,enabled=True),stage1_config()['stage2'],'B2','A')
    assert r['outcome']=='pass'
    assert 'protocol_error' in r['log'][0]['tool_result']
    assert (b.repo/'slot.py').read_text() == 'def f():\n    return 1\n'
    assert r['log'][1]['plan']=='检查后提交。'
    assert 'plan' in r['log'][2]['prompt']


def test_all_tool_schemas_require_bounded_plan():
    for tool in tool_schemas(17):
        assert 'plan' in tool['parameters']['required']
        assert tool['parameters']['properties']['plan']['maxLength']==17
