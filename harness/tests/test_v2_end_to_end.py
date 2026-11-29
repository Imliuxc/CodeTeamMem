"""Entire V2 project lifecycle with offline providers and host-side mock judging."""
import json
import shutil

import pytest
import yaml

from benchmark4.harness import v2_qa, v2_history, v2_exam
from benchmark4.harness.compiler import ROOT, load_kernel
from benchmark4.harness.budget_guard import BudgetGuard
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.memory_adapters.baselines import LongContextConcatAdapter, NaiveChunkRAGAdapter
from benchmark4.harness.stage1_design_review import CHECKS
from benchmark4.harness.tests.test_v2_coding import mock_workspace
from benchmark4.harness.v2_factory import run_project
from benchmark4.harness.v2_project import V2Project


class CountingLongContext(LongContextConcatAdapter):
    def __init__(self):
        super().__init__()
        self.calls = []

    def fork_frozen(self):
        fork = super().fork_frozen()
        fork.calls = self.calls
        return fork

    def retrieve_with_sources(self, query, *args, **kwargs):
        self.calls.append(query)
        return super().retrieve_with_sources(query, *args, **kwargs)


class CountingRAG(NaiveChunkRAGAdapter):
    def __init__(self):
        super().__init__()
        self.calls = []

    def fork_frozen(self):
        fork = super().fork_frozen()
        fork.calls = self.calls
        return fork

    def retrieve_with_sources(self, query, *args, **kwargs):
        self.calls.append(query)
        return super().retrieve_with_sources(query, *args, **kwargs)


def test_project_stage_one_to_five_offline(tmp_path):
    target = tmp_path/'refund_v2'
    shutil.copytree(ROOT/'datasets/refund_v2', target,
                    ignore=shutil.ignore_patterns('cases', 'artifacts', '__pycache__'))
    config = yaml.safe_load((ROOT/'harness/construction.yaml').read_text())
    config['stage2']['gate_scoring']='per_instance'
    config['prior_probe']['runs'] = 2
    config['code_probe']['runs'] = 1
    config['qa']['repeats'] = 1
    config['verify']['ablation_runs'] = 1
    config['render']['max_gold_similarity'] = 1.0
    config['measurement']['bootstrap']['n_boot'] = 20
    config_path = tmp_path/'construction.yaml'
    config_path.write_text(yaml.safe_dump(config))
    project = V2Project(target/'project.yaml', construction=config_path)
    case = 'clawback_01'
    data = project.compiled[case]
    prior_calls={}
    answers = {v2_qa.prompt(item): item for item in v2_qa.items(project, case)}

    class Provider:
        model = 'mock-verifier'
        def __call__(self, text, *, max_output):
            if text in answers:
                item = answers[text]
                correct = item['regime'] in ('full_facts', 'oracle_rule')
                answer = {'result': {k: v if correct else v + 123 for k, v in item['expected'].items()}}
                if item['regime']=='prior_probe':
                    prior_calls[text]=prior_calls.get(text,0)+1
                    slot=project.inputs[case]['slot']
                    kernel=load_kernel(slot['_kernel_path'])
                    answer={'result':{o['id']:kernel(o,item['snapshot']['world'],{**slot['public_default'], 'on_stop':'keep_all' if prior_calls[text]%2 else 'all_zero'},slot['constants']) for o in item['snapshot']['items']}}
            else:
                envelope = json.loads(text)
                if 'event' in envelope:
                    return dict(text=json.dumps(dict(expressed=True, premature_leak=False)), usage_tokens=1)
                if 'snapshot' in envelope:
                    if 'regime' in envelope:
                        public = [json.loads(line) for line in (project.out/'public_stream.jsonl').read_text().splitlines()]
                        sources = json.loads((project.out/'sources.json').read_text())
                        item = next(i for i in v2_history.verification_items(project, case, public, sources)
                                    if json.loads(v2_qa.prompt(i['payload'])) == envelope)
                        correct = not item['name'].startswith(('single_role:', 'drop_events:', 'no_memory'))
                        answer = {k: v if correct else v + 123 for k, v in item['expected'].items()}
                    else:
                        expected = {r['id']: r['expected'] for r in data['instances'] if r['set'] == 'qa'}
                        answer = {o['id']: expected[o['id']] for o in envelope['snapshot']['items']}
                    return dict(text='reason<FINAL>'+json.dumps({'result': answer})+'</FINAL>', usage_tokens=1)
                header = json.loads(envelope['input'][0]['content'])
                source = data['impls']['reference' if header['team_record'] else 'public_default']
                answer = (dict(tool='finish', arguments={}) if len(envelope['input']) > 1 else
                          dict(tool='write', arguments=dict(path='refunds/returns.py', content=source)))
            if 'tool' in answer:
                answer.setdefault('arguments', {})['plan'] = '检查接口并执行当前步骤。'
            return dict(text=('<FINAL>'+json.dumps(answer)+'</FINAL>' if 'result' in answer else json.dumps(answer)), usage_tokens=1)

    def reviewer(bundle, attempt, prompt, schema):
        return {case: dict(checks={key: dict(status='pass', findings=[dict(finding='offline mock review', source=f'compiled/{case}/skeleton.json', locator='k01', severity='advisory')]) for key in CHECKS},
                      confirmed='mock only', hypothesis='no measurement', next_change='none', later='real validation')}

    provider = Provider()
    assert run_project(project, 'check')['state']['stage'] == 1
    common = dict(provider=provider, budget=10000000, workers=1, approval=project.version)
    assert run_project(project, 'run', stage=2, reviewer=reviewer, **common)['state']['stage'] == 2
    assert run_project(project, 'run', stage=3, sandbox_factory=mock_workspace, **common)['state']['stage'] == 3

    class Generator:
        model = 'mock-generator'
        def __call__(self, text, *, max_output):
            payload = json.loads(text)
            return dict(text=payload['must_express'] + '。', usage_tokens=1)

    with pytest.raises(ValueError, match='lock'):
        run_project(project, 'run', stage=5, sandbox_factory=mock_workspace, **common)
    history = run_project(project, 'run', stage=4, generator_provider=Generator(), **common)
    assert history['status'] == 'awaiting_review'
    assert not (project.out/'PROJECT_LOCKED.json').exists()
    public = [json.loads(line) for line in (project.out/'public_stream.jsonl').read_text().splitlines()]
    sources = json.loads((project.out/'sources.json').read_text())
    assert all(set(row) == {'seq', 'week', 'role', 'kind', 'text'} for row in public)
    assert set(sources) == {str(row['seq']) for row in public}
    assert any(s['purpose'] == 'noise' for s in sources.values())
    assert json.loads((project.case_dir(case)/'verification.json').read_text())['passed']
    with pytest.raises(ValueError, match='digest'):
        run_project(project, 'lock', approval='wrong')
    locked = run_project(project, 'lock', approval=history['review_digest'])
    assert locked['status'] == 'LOCKED'
    interrupted = v2_exam.run(project, provider, Utf8BoundTokenizer(), BudgetGuard(1, enabled=True),
                              tmp_path/'interrupted', adapters={'long_context': LongContextConcatAdapter()},
                              sandbox_factory=mock_workspace)
    assert not interrupted['complete'] and interrupted['systems'] == {} and interrupted['references'] == {}
    stopped = json.loads((tmp_path/'interrupted'/'records.json').read_text())
    assert stopped[0]['qa_direct']['outcome'] == 'budget_stop'
    assert json.loads((tmp_path/'interrupted'/'summary.json').read_text())['complete'] is False
    adapters = {'long_context': CountingLongContext(), 'naive_rag': CountingRAG()}
    result = run_project(project, 'run', stage=5, adapters=adapters,
                         sandbox_factory=mock_workspace, **common)
    assert result['complete'] and result['state']['stage'] == 5
    assert set(result['systems']) == set(adapters)
    expected_calls = len(data['contexts']) * config['qa']['repeats']
    assert all(len(adapter.calls) == expected_calls for adapter in adapters.values())
    output = next((project.out/'stage5_runs').iterdir())
    records = json.loads((output/'records.json').read_text())
    assert len(records) == len(v2_exam.plan(project, adapters))
    assert all('coding_hinted' not in r for r in records if r['regime'] == 'oracle_rule')
    assert len(list(output.rglob('retrieval.json'))) == 2 * expected_calls
    assert all('retrieval_support' in r and 'attribution' in r for r in records)
    incomplete = v2_exam.summarize(project, records[:-1], adapters)
    assert not incomplete['complete'] and incomplete['systems'] == {} and incomplete['references'] == {}
    # Provenance tampering is detected before any further measurement call.
    (project.out/'sources.json').write_text('{}')
    with pytest.raises(ValueError, match='provenance|evidence|sequence'):
        run_project(project, 'run', stage=5, adapters=adapters, sandbox_factory=mock_workspace, **common)


pytestmark = pytest.mark.slow
