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
