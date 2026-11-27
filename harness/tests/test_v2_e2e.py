"""Offline Stage 1→2→3 construction flow; mock outcomes are not model measurements."""
import json
import shutil

import pytest
import yaml

from benchmark4.harness.compiler import ROOT, load_kernel
from benchmark4.harness import v2_qa
from benchmark4.harness.stage1_design_review import CHECKS
from benchmark4.harness.v2_project import V2Project
from benchmark4.harness.v2_factory import run_project
from benchmark4.harness.tests.test_v2_coding import mock_workspace


def test_compiled_project_stages_one_to_three(tmp_path):
    target=tmp_path/'refund_v2'
    shutil.copytree(ROOT/'datasets/refund_v2',target,ignore=shutil.ignore_patterns('cases','artifacts','__pycache__'))
    config=yaml.safe_load((ROOT/'harness/construction.yaml').read_text())
    config['stage2']['gate_scoring']='per_instance'
    config['prior_probe']['runs']=2
    config['code_probe']['runs']=1
    config['qa']['repeats']=1
    config_path=tmp_path/'construction.yaml'
    config_path.write_text(yaml.safe_dump(config))
    project=V2Project(target/'project.yaml',construction=config_path)
    case='clawback_01'
    check=run_project(project,'check')
    assert check['stage']==1 and check['state']['stage']==1
    assert (project.compiled_dir(case)/'static_check.json').is_file()
    assert check['cases'][case]['neutrality']['passed']
    prior_calls={}
    answers={v2_qa.prompt(item):item for item in v2_qa.items(project,case)}
    def provider(text, *, max_output):
        if text in answers:
            item=answers[text]
            correct=item['regime'] in ('full_facts','oracle_rule')
            answer={'result':{k:v if correct else v+123 for k,v in item['expected'].items()}}
            if item['regime']=='prior_probe':
                prior_calls[text]=prior_calls.get(text,0)+1
                slot=project.inputs[case]['slot']
                kernel=load_kernel(slot['_kernel_path'])
                answer={'result':{o['id']:kernel(o,item['snapshot']['world'],{**slot['public_default'], 'on_stop':'keep_all' if prior_calls[text]%2 else 'all_zero'},slot['constants']) for o in item['snapshot']['items']}}
        else:
            envelope=json.loads(text)
            header=json.loads(envelope['input'][0]['content'])
            source=project.compiled[case]['impls']['reference' if header['team_record'] else 'public_default']
            answer=(dict(tool='finish',arguments={}) if len(envelope['input'])>1 else
                    dict(tool='write',arguments=dict(path='refunds/returns.py',content=source)))
        return dict(text=('<FINAL>'+json.dumps(answer)+'</FINAL>' if 'result' in answer else json.dumps(answer)),usage_tokens=1)
    def reviewer(bundle, attempt, prompt, schema):
        paths=json.loads((bundle/'manifest.json').read_text())
        assert f'compiled/{case}/skeleton.json' in paths
        assert f'inputs/{case}/slot.json' in paths
        return {case:dict(checks={key:dict(status='pass',finding='mock evidence review',source=f'compiled/{case}/skeleton.json',locator='k01') for key in CHECKS},confirmed='mock only',hypothesis='no model claim',next_change='none',later='real validation')}
    qa=run_project(project,'run',stage=2,provider=provider,reviewer=reviewer,budget=1000000,workers=1,approval=project.version)
    assert qa['state']['stage']==2
    report=json.loads((project.case_dir(case)/'stage2_report.json').read_text())
    assert report['gate']['passed'] and report['codex_design_review']=='pass'
    # The deliberately non-team prior still matches 10 of 62 order answers.
    assert report['metrics']['prior_probe']['instance_correct'] == 10
    assert report['metrics']['prior_probe']['instance_denominator'] == 62
    assert report['headroom']==pytest.approx(26/31) and report['single_role_max']==0
    assert v2_qa.review(project,reviewer=lambda *args:pytest.fail('cached review called model'))['cases'][case]['passed']
    decision=next((project.out/'stage2_reviews').glob('*/decision.json'))
    original=decision.read_text()
    corrupted=json.loads(original)
    corrupted['cases'][case]['passed']=False
    decision.write_text(json.dumps(corrupted))
    with pytest.raises(ValueError,match='cached review changed'):
        v2_qa.review(project,reviewer=lambda *args:pytest.fail('cached review called model'))
    decision.write_text(original)
    coding=run_project(project,'run',stage=3,provider=provider,budget=1000000,workers=1,
                       approval=project.version,sandbox_factory=mock_workspace)
    assert coding['state']['stage']==3
    report=json.loads((project.case_dir(case)/'stage3_report.json').read_text())
    assert report['gate']['passed']
    for name in ('coding_task.json','hidden_tests.json'):
        assert (project.case_dir(case)/name).is_file()
    compiled=project.compiled_dir(case)/'contexts.json'
    compiled.write_text('{}')
    with pytest.raises(ValueError,match='evidence changed'):
        run_project(project,'check')
