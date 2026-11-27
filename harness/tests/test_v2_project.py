from pathlib import Path
import shutil

import pytest
import yaml

from benchmark4.harness.compiler import ROOT
from benchmark4.harness.factory import Factory, CircuitOpen
from benchmark4.harness.v2_project import V2Project


def make_project(tmp_path):
    source = ROOT/'datasets/refund_v2'
    shutil.copytree(source/'recipes', tmp_path/'recipes')
    shutil.copyfile(source/'project.yaml', tmp_path/'project.yaml')
    return V2Project(tmp_path/'project.yaml')


def test_loader_compiles_and_binds_inputs(tmp_path):
    project = make_project(tmp_path)
    assert project.compiled['clawback_01']['static_check']['passed']
    assert set(project.compiled['clawback_01']['contexts']) == {'A','B','C1','C2'}
    project.freeze_base()
    project.assert_inputs()
    path = project.compiled_dir('clawback_01')/'contexts.json'
    path.write_text('{}')
    with pytest.raises(ValueError, match='compiled evidence'):
        project.assert_inputs()


def test_models_fail_closed(tmp_path):
    project = make_project(tmp_path)
    project.config['models'].update(generator=None, verifier=None, same_model_limitation=False)
    with pytest.raises(ValueError, match='models.generator'):
        project.require_models()
    project.config['models'].update(generator='same',verifier='same')
    with pytest.raises(ValueError, match='must differ'):
        project.require_models()
    project.config['models']['verifier']='different'
    assert project.require_models()['verifier']=='different'


def test_v2_five_gates_and_circuit():
    factory = Factory(stages=5)
    for stage in range(1,6):
        if stage > 1:
            with pytest.raises(ValueError, match='Gate'):
                factory.advance(stage, lambda _: True)
        state = factory.advance(stage, lambda _: True, approve=True)
        assert state['stage']==stage
    assert state['status']=='COMPLETE'
    factory = Factory(stages=5)
    factory.advance(1, lambda _: True)
    with pytest.raises(ValueError, match='explicitly pass'):
        factory.advance(2, lambda _: False, approve=True)
    with pytest.raises(CircuitOpen):
        factory.advance(2, lambda _: False, approve=True)
    assert factory.state['failures']=={'2':2}


def test_v2_stage3_budget_is_not_business_failure():
    from benchmark4.harness.budget_guard import BudgetExceeded
    factory = Factory(stages=5)
    for stage in (1,2): factory.advance(stage,lambda _:True,approve=True)
    def stop(_): raise BudgetExceeded('test')
    with pytest.raises(BudgetExceeded): factory.advance(3,stop,approve=True)
    assert factory.state['status']=='NEEDS_HUMAN'
    assert factory.state['failures']=={}


def test_construction_stage_budgets():
    from benchmark4.harness.v2_project import stage_budget, case_guards
    from benchmark4.harness.common import read
    from benchmark4.harness.budget_guard import BudgetGuard, BudgetExceeded
    from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
    from types import SimpleNamespace
    cfg = read(ROOT/'harness/construction.yaml')
    for stage, limit in [(2,3000000),(3,20000000),(4,5000000),(5,30000000)]:
        assert stage_budget(cfg, stage) == (limit,limit)
        assert stage_budget(cfg, stage, 100) == (100,100)
        cfg['budgets']['per_case']['stage'+str(stage)] = 50
        parent = BudgetGuard(100, enabled=True)
        guards = case_guards(SimpleNamespace(config=cfg,spec={'cases':['a','b']}),stage,parent)
        provider = lambda *a,**kw: {'text':'ok','usage_tokens':30}
        guards['a'].call(provider,'',tokenizer=Utf8BoundTokenizer(),max_output=30)
        with pytest.raises(BudgetExceeded):
            guards['a'].call(provider,'',tokenizer=Utf8BoundTokenizer(),max_output=30)
        guards['b'].call(provider,'',tokenizer=Utf8BoundTokenizer(),max_output=30)
        assert parent.spent == 60
    for value in (0,-1,True,1.5,'100',None):
        cfg['budgets']['stage2']=value
        with pytest.raises(ValueError): stage_budget(cfg,2)


@pytest.mark.parametrize('flag',[False,None,1,'true',True])
def test_same_model_explicit_opt_in(flag):
    project = object.__new__(V2Project)
    project.config = {'models':{'generator':'same','verifier':'same','same_model_limitation':flag}}
    if flag is True:
        assert project.require_models()['generator'] == 'same'
    else:
        with pytest.raises(ValueError, match='must differ'): project.require_models()


@pytest.mark.parametrize('pool',['10.254.240.1/24','10.254.240.0/29','::/64','invalid'])
def test_invalid_subnet_pool_rejected(tmp_path,pool):
    path=tmp_path/'project.yaml'
    path.write_text(yaml.safe_dump({'fallback_subnet_pool':pool}))
    with pytest.raises(ValueError): V2Project(path)


pytestmark = pytest.mark.slow
