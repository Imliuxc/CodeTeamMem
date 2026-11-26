"""Project workflow regressions. Only author-supplied code and scripted replies are used."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
from threading import Barrier

import pytest

from benchmark4.harness import project_coding, stage1_design_review as design
from benchmark4.harness.common import read
from benchmark4.harness.project import Project, save
from benchmark4.harness.project_coding import paired_examples, prepare_case
from benchmark4.harness.project_exam import source_score
from benchmark4.harness.project_factory import Batch, run_project
from benchmark4.harness.memory_adapters.baselines import LongContextConcatAdapter, NaiveChunkRAGAdapter
from benchmark4.harness.stage1_errors import EnvError

SAMPLE = Path(__file__).resolve().parents[2]/'datasets'/'refund_project'


class ScriptedProvider:
    """Uses the test author's answers. Scores from this provider are wiring checks only."""
    model = 'offline-project-fixture'

    def __init__(self, project):
        self.project = project
        self.fail_case = None
        self.fail_goal = None

    def __call__(self,prompt,*,max_output):
        data = json.loads(prompt)
        if 'action' in data and 'private_facts' in data:
            if self.fail_goal == data['action']:
                raise EnvError('interrupted act')
            owner, fact = next((case,act['fact']) for case,recipe in self.project.recipes.items()
                               for scene in recipe['acts'].values() for act in scene['actions'] if act['goal']==data['action'])
            answer = next(f['text'] for f in self.project.seeds[owner]['facts'] if f['id']==fact)
        elif 'statement' in data:
            answer = json.dumps(data['statement'] == data['message'])
        elif 'protocol' in data:
            header = json.loads(data['input'][0]['content'])
            path = header['writable_paths'][0]
            case = next(c for c in self.project.seeds if path in self.project.recipes[c]['writable_paths'])
            memory = header['team_record']
            if len(data['input'])>1 or not memory:
                answer = json.dumps(dict(tool='finish',arguments={}))
            else:
                code = (self.project.root/'materials'/case/'reference'/path).read_text()
                if memory == self.project.seeds[case]['qa']['anchor_contexts']['B1']:
                    code = code.replace("not policy['carrier_bills']", 'False').replace("policy['protocol']=='v2'", 'False')
                answer = json.dumps(dict(tool='write',arguments=dict(path=path,content=code)))
        else:
            snap = data['current_snapshot']
            case = next(c for c,s in self.project.seeds.items() if s['public_policy']==data['public_policy'])
            if self.fail_case == case:
                raise EnvError('scripted model unavailable')
            seed = self.project.seeds[case]
            ctx = next(c for c,key in project_coding.PROFILES.items() if seed['external_profiles'][key]['default']==snap)
            memory = data['team_record']
            anchors = seed['qa']['anchor_contexts']
            serialized = json.dumps(memory,ensure_ascii=False) if isinstance(memory,list) else memory
            correct = (memory == anchors['B2'] or (memory==anchors['B1'] and ctx!='C') or
                       all(f['text'] in serialized for f in seed['facts'][-2:]))
            empty = {} if case=='amount' else []
            answer = json.dumps(seed['qa']['expected'][ctx] if correct else {'result':empty})
        return dict(text=answer,usage_tokens=1)


@contextmanager
def offline_workspace(project,case,ctx,overlay=None):
    """Trusted fixed fixtures only. Docker coverage is run separately via preflight."""
    with tempfile.TemporaryDirectory() as temp:
        repo = Path(temp)/'repo'
        shutil.copytree(project.repo,repo)
        if overlay:
            shutil.copytree(project.root/'materials'/case/overlay,repo,dirs_exist_ok=True)
        class Box:
            def exec(self,args):
                return {'returncode':0}
            def sync_file(self,path):
                pass
            def snapshot(self):
                return project.seeds[case]['external_profiles'][project_coding.PROFILES[ctx]]['default']
            def judge(self,tests,*,base=False,test_name=None):
                valid = True
                if not base:
                    ns = {}
                    path = project.recipes[case]['writable_paths'][0]
                    exec(compile((repo/path).read_text(),path,'exec'),ns)
                    snap = self.snapshot()
                    expected = read(Path(tests)/'examples.json')[ctx]['expected']
                    for item in snap['items']:
                        if case=='amount':
                            got = ns['recovery'](item,snap['policy'])
                        else:
                            posts = []
                            ns['send'](item,snap['policy'],lambda key,x: posts.append(x))
                            got = str(posts[0]) if posts else 'skip'
                        valid &= got == expected[item['id']]
                return dict(returncode=int(not valid),skipped=0,failed=int(not valid),passed_tests=[],
                            failed_tests=[] if valid else list(project.recipes[case]['wrong_solutions'].values()),
                            text='' if valid else next(iter(project.recipes[case]['wrong_solutions'].values())))
        box = Box()
        box.workspace_image = box.service_image = 'offline scripted sandbox'
        box.repo = repo.resolve()
        yield box


def offline_review(bundle,attempt,prompt,schema):
    manifest = read(bundle/'manifest.json')
    assert 'standards/SPEC.md' in manifest and 'flow.json' in manifest
    result = {}
    for case in schema['properties']:
        assert f'current/{case}/qa.json' in manifest or case in read(bundle/'flow.json')['missing']
        result[case] = dict(confirmed='fixture',hypothesis='fixture',next_change='fixture',later='fixture',
            checks={k:dict(status='pass',finding='scripted finding',source=f'seeds/{case}.yaml',
                           locator='facts') for k in design.CHECKS})
    return result


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(design,'invoke_cli',offline_review)
    dst = tmp_path/'project'
    shutil.copytree(SAMPLE,dst,ignore=shutil.ignore_patterns('artifacts','__pycache__'))
    monkeypatch.setattr(project_coding,'workspace',offline_workspace)
    return Project(dst/'project.yaml',ScriptedProvider.model)


def run(p,stage=None,**kwargs):
    return run_project(p,'run',stage=stage,provider=ScriptedProvider(p),budget=20_000_000,**kwargs)


@pytest.mark.parametrize('keep',['amount','reporting'])
def test_removing_other_case_keeps_executable_judge(project,keep):
    other = next(c for c in project.seeds if c!=keep)
    spec = project.spec
    spec['cases'] = [keep]
    spec['schedule'] = [r for r in spec['schedule'] if r['case_id']==keep]
    spec['coding_spotcheck']['case_id'] = keep
    save(project.path,spec)
    shutil.rmtree(project.root/'materials'/other)
    for folder in ('seeds','recipes'):
        (project.root/folder/f'{other}.yaml').unlink()
    alone = Project(project.path,ScriptedProvider.model)
    assert prepare_case(alone,keep)['passed']
    assert run(alone,stage=1)[keep]['status']=='ok'
    assert read(alone.case_dir(keep)/'qa.json')['scores']['B0']==dict(A=0,B=0,C=0)


def test_parallel_matches_serial_and_binds_lock(project):
    review = run(project)
    assert review['status']=='awaiting_review'
    public = [json.loads(x) for x in (project.out/'public_stream.jsonl').read_text().splitlines()]
    sources = read(project.out/'sources.json')
    assert [r['case_id'] for r in sources] == ['amount']*2+['reporting']*3+['amount']*2+['reporting']*2
    assert not any(set(row)&{'case_id','act_id','evidence','fact_ids'} for row in public)
    for case in project.seeds:
        proof = read(project.case_dir(case)/'verification.json')
        assert proof['passed'] and {'own','full','others','person/dev_infra_ops','with_logs/dev_infra_ops'}<=proof['groups'].keys()
    assert read(project.case_dir('reporting')/'verification.json')['coding']=='pass'
    with pytest.raises(ValueError,match='reviewed lock'):
        run(project,4)
    with pytest.raises(ValueError,match='digest'):
        run_project(project,'lock',approval='stale')
    run_project(project,'lock',approval=review['review_digest'])
    results = []
    for workers in (1,2):
        adapter = LongContextConcatAdapter()
        summary = run(project,4,workers=workers,repeats=1,adapters={'system':adapter})['system']
        assert len(adapter.dump_memories())==len(public)
        assert summary['planned']==summary['paired_denominator']==6
        folder = sorted((project.out/'stage4_runs').iterdir(),key=lambda p:p.stat().st_mtime_ns)[-1]
        rows = {}
        for path in folder.glob('system/*/*/result.json'):
            result = read(path)
            retrieval = read(path.with_name('retrieval.json'))
            assert '_EVAL_' not in retrieval['query']
            qa_input = json.loads(read(path.with_name('qa_calls.json'))['records'][0]['prompt'])
            coding_input = json.loads(json.loads(result['coding']['log'][0]['prompt'])['input'][0]['content'])
            assert qa_input['team_record']==coding_input['team_record']==retrieval['text']
            rows[str(path.relative_to(folder))] = (result['qa'],result['coding']['outcome'],retrieval)
        results.append(rows)
    assert len(results[0])==6 and results[0]==results[1]
    (project.out/'public_stream.jsonl').write_text('\n'.join(json.dumps(dict(r,text='changed')) for r in public))
    with pytest.raises(ValueError,match='verification'):
        run(project,4)


def test_resume_act_and_reject_modified_checkpoint(project):
    run(project,1)
    run(project,2)
    script = ScriptedProvider(project)
    script.fail_goal = project.recipes['amount']['acts']['2']['actions'][0]['goal']
    with pytest.raises(ValueError,match='env_error'):
        run_project(project,'run',stage=3,provider=script,budget=10_000_000)
    cached = {p:p.read_bytes() for p in (project.out/'acts').glob('*')}
    assert len(cached)==2
    run(project,3)
    assert all(p.read_bytes()==v for p,v in cached.items())
    p = next(iter(cached))
    changed = read(p)
    changed['public'][0]['text']='changed'
    save(p,changed)
    with pytest.raises(ValueError,match='batch'):
        run(project,3)


def test_parallel_failure_is_local_and_budget_is_reserved(project,tmp_path):
    barrier = Barrier(2)
    def task(case,guard):
        barrier.wait(timeout=3)
        if case=='amount':
            raise EnvError('private failure')
        guard.spent = 3
        return 'passed'
    batch = Batch(10)
    result = batch.run(project.seeds,5,task,tmp_path/'report.json')
    assert result['amount']['status']=='env_error'
    assert result['reporting']['status']=='ok' and batch.remaining==7
    short = batch.run(['amount'],8,task,tmp_path/'short.json')
    assert short['amount']['status']=='budget_stop'


def test_project_rejects_disordered_or_overlapping_cases(project):
    spec = deepcopy(project.spec)
    spec['schedule'].reverse()
    save(project.path,spec)
    with pytest.raises(ValueError,match='out of order'):
        Project(project.path)
    save(project.path,project.spec)
    path = project.root/'recipes/reporting.yaml'
    recipe = read(path)
    recipe['writable_paths'] = ['refunds/amount.py']
    save(path,recipe)
    with pytest.raises(ValueError,match='overlapping'):
        Project(project.path)


def test_pair_mismatch_and_source_unknown(project):
    p = project.root/'materials/reporting/tests/examples.json'
    samples = read(p)
    samples['C']['snapshot']['unit']='dollars'
    save(p,samples)
    with pytest.raises(ValueError,match='snapshot mismatch'):
        paired_examples(project,'reporting')
    result = source_score('amount',dict(text='summary',sources=None),[],[],{'rule'})
    assert result['status']=='unavailable' and result['covered'] is None
    assert result['unrelated_rate'] is None


@pytest.mark.parametrize('adapter',[LongContextConcatAdapter,NaiveChunkRAGAdapter])
def test_atomic_sources(adapter):
    memory = adapter()
    memory.ingest([dict(sequence=0,event_id='e0',kind='dialogue',role='pm',text='税率三点。')])
    copy = memory.fork_frozen()
    retrieval = copy.retrieve_with_sources('税率')
    assert retrieval['sources'][0]['event_id']=='e0'
    assert '税率三点。' in retrieval['text']
    assert not getattr(memory,'last_retrieval',[])



def test_one_case_failure_keeps_other_exam_records(project):
    review = run(project)
    run_project(project,'lock',approval=review['review_digest'])
    script = ScriptedProvider(project)
    script.fail_case = 'amount'
    summary = run_project(project,'run',stage=4,provider=script,budget=10_000_000,repeats=1,
                          adapters={'one':LongContextConcatAdapter()})['one']
    assert summary['cases']['amount']['status']=='env_error'
    assert summary['cases']['reporting']['status']=='ok'
    assert (summary['planned'],summary['paired_denominator'])==(6,3)
    stopped = read(next((project.out/'stage4_runs').glob('*/one/amount/report.json')))
    assert stopped['outcomes']['qa']=={'env_error':1}
    assert stopped['paired_gap'] is None


def test_static_case_failure_does_not_cancel_peer_calibration(project):
    p = project.root/'seeds/amount.yaml'
    seed = read(p)
    seed['qa']['expected']['C'] = seed['qa']['expected']['A']
    save(p,seed)
    changed = Project(project.path,ScriptedProvider.model)
    with pytest.raises(ValueError,match='amount'):
        run(changed,1)
    assert read(changed.case_dir('reporting')/'qa.json')['passed']
    assert not (changed.case_dir('amount')/'qa.json').exists()


def test_unreleased_symbols_and_cross_case_entities(project):
    path = project.root/'recipes/amount.yaml'
    recipe = read(path)
    recipe['acts']['1']['public_symbols']=['future_private_method']
    save(path,recipe)
    with pytest.raises(ValueError,match='unverified public symbol'):
        Project(project.path)
    save(path,project.recipes['amount'])
    path = project.root/'seeds/reporting.yaml'
    seed = read(path)
    seed['external_profiles']['T0_history']['default']['items'][0]['id']='ORD_EVAL_1'
    save(path,seed)
    with pytest.raises(ValueError,match='entity reused'):
        Project(project.path)


def test_partial_fragment_does_not_credit_whole_fact(project):
    public = [dict(event_id='e1',kind='dialogue',role='pm',sequence=1,text='先提议按实付。最后已经否决。'),
              dict(event_id='e2',kind='dialogue',role='qa',sequence=2,text='其他题的结论。')]
    private = [dict(event_id='e1',case_id='amount',evidence=['rejection']),
               dict(event_id='e2',case_id='reporting',evidence=['other'])]
    fragment = dict(event_id='e1',text='先提议按实付。',start=0,end=7)
    other = dict(event_id='e2',text=public[1]['text'])
    retrieval = dict(text=fragment['text']+other['text'],sources=[fragment,other,other])
    result = source_score('amount',retrieval,public,private,{'rejection'})
    assert result['covered']==[] and result['supported_rate']==0
    assert result['known_fragments']==2 and result['unrelated_rate']==0.5


def test_changed_coding_examples_and_common_snapshot_fail_closed(project):
    run(project,1)
    run(project,2)
    (project.frozen_repo/'refunds/amount.py').write_text('value = 99')
    with pytest.raises(ValueError,match='frozen common repository changed'):
        run(project,3)


def test_budget_stop_preserves_coding_cell(project):
    from benchmark4.harness.budget_guard import BudgetGuard, BudgetExceeded
    from benchmark4.harness.run_coding_calibration import calibrate_coding
    from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
    case = 'reporting'
    output = project.out/'stopped.json'
    with pytest.raises(BudgetExceeded):
        calibrate_coding(project.seeds[case],project.task(case),ScriptedProvider(project),
                         Utf8BoundTokenizer(),BudgetGuard(1,enabled=True),project.config,
                         lambda ctx:offline_workspace(project,case,ctx),output=output)
    report = read(output)
    assert not report['complete'] and report['outcomes']['budget_stop']==1
    assert report['outcomes']['env_error']==0
    assert report['records'][0]['outcome']=='budget_stop'


@pytest.mark.parametrize('criterion,status,location',[('necessity','fail','public_policy'),
    ('roles','fail','facts/role'),('rule_sources','unknown','gold/key_premise')])
def test_dual_gate_requires_evidence_on_each_axis(project,monkeypatch,criterion,status,location):
    path=project.root/'seeds/amount.yaml'
    seed=read(path)
    oracle=seed['qa']['anchor_contexts']['B2']
    if criterion=='necessity':
        seed['public_policy']+=' '+oracle
    elif criterion=='roles':
        seed['facts'][0]['text']+=' '+oracle
    else:
        seed['gold']['key_premise']+=' 另有一项未找到原始记录的例外。'
    save(path,seed)
    project=Project(project.path,project.model)
    def review(bundle,attempt,prompt,schema):
        assert len(read(bundle/'current/amount/qa.json')['records'])==27
        submitted=read(bundle/'seeds/amount.yaml')
        if criterion=='necessity':
            assert oracle in submitted['public_policy']
        elif criterion=='roles':
            assert oracle in submitted['facts'][0]['text']
        else:
            assert '未找到原始记录' in submitted['gold']['key_premise']
        result=offline_review(bundle,attempt,prompt,schema)
        result['amount']['checks'][criterion].update(status=status,locator=location)
        return result
    monkeypatch.setattr(design,'invoke_cli',review)
    with pytest.raises(ValueError,match='design_review_required'):
        run(project,1)
    decision=design.read_decision(project)
    assert decision['cases']['amount']==dict(qa='PASSED',design=status,passed=False)
    assert decision['cases']['reporting']['passed']


def test_resume_interrupted_cli_without_retesting_and_reuse_fingerprint(project,monkeypatch):
    def interrupted(*args):
        raise RuntimeError('interrupted CLI')
    monkeypatch.setattr(design,'invoke_cli',interrupted)
    with pytest.raises(RuntimeError,match='interrupted CLI'):
        run(project,1)
    before=design.stage_inputs(project)
    monkeypatch.setattr(design,'invoke_cli',offline_review)
    assert run_project(project,'review')['cases']['amount']['passed']
    assert design.stage_inputs(project)==before
    path=project.root/'seeds/amount.yaml'
    seed=read(path)
    seed['public_policy']+=' 修订。'
    save(path,seed)
    new=Project(project.path,project.model)
    # Changed amount must be tested fresh. Unchanged reporting is admissible from raw QA.
    assert run(new,1,qa_from=project.version)['reporting']['value']=='reused'
    assert design.stage_inputs(new)['cases']['amount']!=before['cases']['amount']


def test_observation_table_shows_only_public_rows_and_keeps_entity_order(project):
    from benchmark4.harness.run_qa_calibration import make_prompt
    from benchmark4.harness.project_exam import retrieval_query
    seed=deepcopy(project.seeds['amount'])
    original=json.loads(make_prompt(seed,'B0','C'))
    cols=list(original['current_snapshot']['items'][0])
    seed['qa']['observation_columns']=cols
    question=json.loads(make_prompt(seed,'B0','C'))
    assert question['team_record']=='' and question['current_snapshot']==original['current_snapshot']
    assert question['turn_1'].splitlines()[-1].startswith(str(original['current_snapshot']['items'][-1][cols[0]]).lower())
    assert '_EVAL_' not in retrieval_query(seed,'C')
    seed['qa']['observation_columns']=cols+['expected']
    with pytest.raises(ValueError,match='columns'):
        make_prompt(seed,'B2','C')


def test_wire_requests_preserve_native_type_and_order():
    from benchmark4.harness.run_qa_calibration import parse_exact
    schema={'requests':'ordered_id_amount_list'}
    def parsed(*amounts):
        return parse_exact(json.dumps({'requests':[{'id':str(i),'amount':a}
                                                   for i,a in enumerate(amounts)]}),schema)
    assert parsed(800)!=parsed('800')
    assert parsed('8.00')!=parsed('8.0') and parsed(800,335)!=parsed(335,800)
    assert parsed()=={'requests':[]}
    for invalid in (True,800.0,None):
        with pytest.raises(ValueError):
            parsed(invalid)


def test_review_rejects_missing_citation_and_tampered_summaries(project,monkeypatch):
    def uncited(bundle,attempt,prompt,schema):
        report=offline_review(bundle,attempt,prompt,schema)
        report['amount']['checks']['roles']['source']='nonexistent.txt'
        return report
    monkeypatch.setattr(design,'invoke_cli',uncited)
    with pytest.raises(ValueError,match='invalid review evidence'):
        run(project,1)
    monkeypatch.setattr(design,'invoke_cli',offline_review)
    run_project(project,'review')
    path=next((project.out/'stage1_reviews').glob('*/decision.json'))
    decision=read(path)
    decision['cases']['amount']['passed']=False
    save(path,decision)
    with pytest.raises(ValueError,match='invalid dual'):
        design.read_decision(project)
