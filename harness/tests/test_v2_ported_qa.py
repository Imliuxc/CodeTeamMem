"""Ported raw-evidence, fixed-denominator and budget contracts on compiled V2 inputs."""
from copy import deepcopy
import json
import pytest
from benchmark4.harness.tests.test_v2_qa import project
from benchmark4.harness import v2_qa
from benchmark4.harness.budget_guard import BudgetGuard, BudgetExceeded
from benchmark4.harness.stage1_errors import EnvError
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.common import read


class Provider:
    model='mock'
    def __init__(self,project,malformed=False,usage=1):
        self.items={v2_qa.prompt(i):i for i in v2_qa.items(project,'clawback_01')}
        self.calls=[];self.malformed=malformed;self.usage=usage
    def __call__(self,text,*,max_output):
        self.calls.append(text);i=self.items[text]
        values={k:v if i['regime'] in ('oracle_rule','full_facts') else v+123 for k,v in i['expected'].items()}
        return dict(text='broken' if self.malformed else 'reason<FINAL>'+json.dumps({'result':values})+'</FINAL>',usage_tokens=self.usage)


def report(project,provider=None,guard=None):
    return v2_qa.calibrate(project,'clawback_01',provider or Provider(project),Utf8BoundTokenizer(),guard or BudgetGuard(1000000,enabled=True))


@pytest.mark.parametrize('mutation',['case','stage','inputs','complete','missing_record','duplicate_record','repeat_bool','missing_raw','bad_prompt','bad_expected','bad_outcome','env_error','budget_stop','summary'])
def test_raw_replay_rejects_inconsistent_evidence(project,mutation):
    r=report(project)
    if mutation in ('case','stage','inputs'):r[mutation]='wrong'
    elif mutation=='complete':r['complete']=False
    elif mutation=='missing_record':r['records'].pop()
    elif mutation=='duplicate_record':r['records'][1]=deepcopy(r['records'][0])
    elif mutation=='repeat_bool':r['records'][1]['item']['repeat']=True
    elif mutation=='missing_raw':r['records'][0].pop('raw_answer')
    elif mutation=='bad_prompt':r['records'][0]['prompt']+='changed'
    elif mutation=='bad_expected':r['records'][0]['item']['expected']={}
    elif mutation=='summary':r['accuracy']={}
    else:r['records'][0]['outcome']='pass' if mutation=='bad_outcome' else mutation
    with pytest.raises((ValueError,KeyError)):v2_qa.replay(project,'clawback_01',r)


@pytest.mark.parametrize('mutation',['compiled','config'])
def test_current_inputs_invalidate_prior_report(project,mutation):
    r=report(project)
    if mutation=='compiled':project.compiled['clawback_01']['timeline']['gold']['changed']='fixture'
    else:project.config['qa']['temperature']=.5
    with pytest.raises(ValueError,match='inputs'):v2_qa.replay(project,'clawback_01',r)


def test_parse_errors_keep_denominator_and_raw(project):
    r=report(project,Provider(project,malformed=True));items=list(v2_qa.items(project,'clawback_01'))
    assert r['complete'] and not r['qa_gate']['passed']
    assert len(r['records'])==len(items)
    assert all(x['raw_answer']=='broken' and x['outcome']=='parse_error' for x in r['records'])
    assert sum(r['denominators'].values())==len(items)
    assert set(r['accuracy'].values())=={0}
    assert 'negative_control_evidence' in r['qa_gate']['failed_checks']


@pytest.mark.parametrize('kind',['total','input','disabled'])
def test_budget_blocks_before_network_and_never_truncates(project,kind):
    provider=Provider(project);guard=BudgetGuard(10 if kind=='total' else 1000000,enabled=kind!='disabled')
    if kind=='input':guard.input_cap=10
    with pytest.raises(RuntimeError if kind=='disabled' else BudgetExceeded):report(project,provider,guard)
    assert provider.calls==[]


def test_provider_overrun_preserves_accounting(project):
    guard=BudgetGuard(1000000,enabled=True)
    with pytest.raises(BudgetExceeded):report(project,Provider(project,usage=2000000),guard)
    saved=read(project.case_dir('clawback_01')/'stage2_qa.json')
    assert not saved['complete'] and saved['records'][0]['outcome']=='budget_stop'
    assert saved['budget_accounted_tokens']==guard.spent==2000000
    assert saved['records'][0]['usage_tokens']==2000000
    assert v2_qa.parse(saved['records'][0]['raw_answer'],saved['records'][0]['item']['expected'])


def test_environment_abort_preserves_raw_partial_evidence(project):
    class Broken(Provider):
        def __call__(self,text,*,max_output):
            if self.calls:raise EnvError('fixture')
            return super().__call__(text,max_output=max_output)
    with pytest.raises(EnvError):report(project,Broken(project))
    saved=read(project.case_dir('clawback_01')/'stage2_qa.json')
    assert not saved['complete'] and len(saved['records'])==2
    assert saved['records'][0]['outcome']=='model_wrong'
    assert saved['records'][1]['outcome']=='env_error'


def test_cases_do_not_share_failure_counts():
    from benchmark4.harness.factory import Factory
    from benchmark4.harness.stage1_errors import CalibrationFailed
    a=Factory(case_id='a');a.advance(1,lambda _:True)
    with pytest.raises(CalibrationFailed):a.advance(2,lambda _:(_ for _ in ()).throw(CalibrationFailed('mock')),approve=True)
    b=Factory(case_id='b');b.advance(1,lambda _:True);b.advance(2,lambda _:True,approve=True)
    assert a.state['attempts']['a']['2']['attempts']==1 and b.state['failures']=={}
    with pytest.raises(ValueError):Factory(a.state,case_id='b')


@pytest.mark.parametrize('error',[BudgetExceeded,EnvError])
def test_stage2_interruptions_do_not_charge_business_failure(error):
    from benchmark4.harness.factory import Factory
    f=Factory();f.advance(1,lambda _:True);calls=[]
    def failed(_):calls.append(1);raise error('fixture')
    with pytest.raises(error):f.advance(2,failed,approve=True)
    assert calls==[1] and f.state['failures']=={}
    assert f.state['attempts']['unbound']['2']['attempts']==0


def test_evidence_pause_does_not_retry_or_charge_failure():
    from benchmark4.harness.factory import Factory
    from benchmark4.harness.stage1_errors import EvidenceInsufficient
    f=Factory();f.advance(1,lambda _:True);calls=[]
    def failed(_):calls.append(1);raise EvidenceInsufficient('fixture')
    for _ in range(2):
        with pytest.raises(EvidenceInsufficient):f.advance(2,failed,approve=True)
    assert calls==[1] and f.state['failures']=={} and f.state['status']=='EVIDENCE_INSUFFICIENT'


@pytest.mark.parametrize('criterion', ['necessity', 'roles', 'rule_sources'])
def test_review_requires_each_axis_and_real_citation(criterion):
    from benchmark4.harness.stage1_design_review import CHECKS,validate_opinions
    opinion=dict(checks={k:dict(status='pass', findings=[dict(finding='mock', source='compiled/c/skeleton.json', locator='k01', severity='advisory')]) for k in CHECKS},confirmed='mock',hypothesis='mock',next_change='mock',later='mock')
    opinion['checks'][criterion]['status']='fail'
    opinion['checks'][criterion]['findings'][0]['severity']='blocking'
    paths={'compiled/c/skeleton.json':'hash'}
    assert validate_opinions(['c'],{'c':opinion},paths)['c']=='fail'
    opinion['checks'][criterion]['findings'][0]['source']='missing.json'
    with pytest.raises(ValueError):validate_opinions(['c'],{'c':opinion},paths)


def test_project_negative_control_pause_keeps_raw_and_never_retries(tmp_path):
    from benchmark4.harness.tests.test_v2_project import make_project
    from benchmark4.harness.v2_factory import run_project
    from benchmark4.harness.stage1_errors import EvidenceInsufficient
    p=make_project(tmp_path/'project')
    run_project(p,'check')
    class NegativeMalformed(Provider):
        def __call__(self,text,*,max_output):
            if self.items[text]['regime'] not in ('oracle_rule','full_facts'):
                self.calls.append(text);return dict(text='broken',usage_tokens=1)
            return super().__call__(text,max_output=max_output)
    provider=NegativeMalformed(p)
    def reviewer(bundle, *args):
        assert not list(bundle.glob('current/*/qa.json'))
        from benchmark4.harness.stage1_design_review import CHECKS
        return {'clawback_01': dict(checks={key: dict(status='pass', findings=[dict(
            finding='mock early evidence', source='compiled/clawback_01/skeleton.json', locator='k01', severity='advisory')])
            for key in CHECKS}, confirmed='mock', hypothesis='none', next_change='none', later='QA')}

    for _ in range(2):
        with pytest.raises(EvidenceInsufficient):run_project(p,'run',stage=2,provider=provider,reviewer=reviewer,budget=10000000,workers=1,approval=p.version)
    saved=read(p.case_dir('clawback_01')/'stage2_qa.json')
    assert saved['qa_gate']['failed_checks']==['prior_probe','negative_control_evidence']
    assert len(provider.calls)==len(list(v2_qa.items(p,'clawback_01')))
    assert any(r['outcome']=='parse_error' and r['raw_answer']=='broken' for r in saved['records'])
    state=read(p.out/'state.json')
    assert state['status']=='EVIDENCE_INSUFFICIENT' and state['failures']=={}


pytestmark = pytest.mark.slow
