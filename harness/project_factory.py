"""Project-mode orchestration. Old single-case artifacts use their original entry point."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
from uuid import uuid4

from .budget_guard import BudgetExceeded, BudgetGuard
from .common import read
from .memory_adapters.baselines import LongContextConcatAdapter, NaiveChunkRAGAdapter
from .project import Project, digest, save, tree
from .project_coding import coding_calibration, paired_examples, prepare_case
from .project_exam import exam_case
from .project_history import generate, verify_case
from .run_qa_calibration import calibrate_stage1, make_prompt, verify_stage1_report
from .calls import BudgetedCalls
from .stage1_errors import EnvError, EvidenceInsufficient
from . import stage1_design_review as design
from .stage1_provider import OpenAIChatProvider, Utf8BoundTokenizer


class Batch:
    """Reserve complete independent task allowances before dispatch and settle on return."""
    def __init__(self, limit, workers=2):
        if limit < 1 or workers not in (1,2):
            raise ValueError('positive budget and one or two workers required')
        self.remaining, self.workers = limit, workers
        self.stopped = False

    def run(self, cases, cap, fn, output):
        queue, active, results = list(cases), {}, {}
        limits = {case:(cap(case) if callable(cap) else cap) for case in queue}
        if any(type(limit) is not int or limit < 1 for limit in limits.values()):
            raise ValueError('positive task allowance required')
        def work(case,guard):
            try:
                value = fn(case,guard)
                return dict(status='ok',value=value)
            except Exception as exc:
                reason = ('budget_stop' if isinstance(exc,BudgetExceeded) else 'env_error'
                          if isinstance(exc,(OSError,EnvError)) else 'evidence_insufficient'
                          if isinstance(exc,EvidenceInsufficient) else 'failed')
                return dict(status=reason,error=str(exc))
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            while queue or active:
                while queue and not self.stopped and len(active)<self.workers:
                    position = next((i for i,c in enumerate(queue) if limits[c]<=self.remaining),None)
                    if position is None:
                        break
                    case = queue.pop(position)
                    guard = BudgetGuard(limits[case],enabled=True)
                    self.remaining -= limits[case]
                    active[pool.submit(work,case,guard)] = case,guard
                if not active:
                    results.update({case:dict(status='budget_stop',accounted_tokens=0) for case in queue})
                    break
                done,_ = wait(active,return_when=FIRST_COMPLETED)
                for future in done:
                    case,guard = active.pop(future)
                    row = future.result()
                    row['accounted_tokens'] = guard.spent
                    results[case] = row
                    self.remaining += limits[case]-guard.spent
                    if guard.tripped:
                        self.stopped = True
                save(output,results)
        save(output,results)
        return results


def require_batch(results):
    failed = {k:r['status'] for k,r in results.items() if r['status']!='ok'}
    if failed:
        raise ValueError(f'incomplete project batch: {failed}')


def versions(project):
    if not all(row['passed'] for row in design.read_decision(project)['cases'].values()):
        raise ValueError('Stage 1 dual review incomplete')
    cases = {}
    if tree(project.frozen_repo) != project.files:
        raise ValueError('frozen common repository changed')
    for case in project.seeds:
        base = project.case_dir(case)
        qa, prep, coding = [read(base/file) for file in ('qa.json','preparation.json','coding.json')]
        verify_stage1_report(project.seeds[case],qa,config=project.config)
        if (qa['provider_model'] != project.model or coding['model'] != project.model
                or prep['project_version']!=project.version or not prep['passed']
                or not coding['complete'] or not coding['passed']):
            raise ValueError(f'incomplete project calibration: {case}')
        evidence = dict(qa=digest(qa),prep=digest(prep),coding=digest(coding))
        if read(base/'accepted.json') != evidence:
            raise ValueError(f'case calibration evidence changed: {case}')
        cases[case] = dict(preparation=digest(prep),qa=digest(qa),coding=digest(coding),
                           writable_paths=prep['writable_paths'],materials=project.materials[case],
                           environments=digest(project.seeds[case]['external_profiles']))
    return dict(version=project.version,common_repo=digest(project.files),files=project.files,cases=cases)


def manifest(project):
    project.assert_inputs()
    current = versions(project)
    if current != read(project.out/'repo_versions.json'):
        raise ValueError('repository or calibration evidence changed')
    stream = (project.out/'public_stream.jsonl').read_bytes()
    import hashlib
    sources = read(project.out/'sources.json')
    reports = {}
    public = [json.loads(line) for line in stream.splitlines()]
    if [r['event_id'] for r in public] != [r['event_id'] for r in sources]:
        raise ValueError('public/private event sequence mismatch')
    for case in project.seeds:
        r = read(project.case_dir(case)/'verification.json')
        if (not r['passed'] or r['history_hash'] != digest(public) or r['sources_hash']!=digest(sources)
                or r['repositories_hash']!=digest(current)):
            raise ValueError('mixed history verification incomplete: '+case)
        reports[case] = digest(r)
    spot = project.spec['coding_spotcheck']['case_id']
    spot_files = tree(project.case_dir(spot)/'spotcheck')
    return dict(version=project.version,repositories=digest(current),public_sha256=hashlib.sha256(stream).hexdigest(),
                sources=digest(sources),verification=reports,spotcheck=spot_files,history_end=public[-1]['event_id'])


@contextmanager
def exclusive(project):
    with (project.out/'writer.lock').open('a') as handle:
        try:
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('another process owns this project run') from None
        yield


def run_project(project, action, *, stage=None, provider=None, tokenizer=None, budget=None,
                workers=2, repeats=3, approval=None, adapters=None, qa_from=None):
    tokenizer = tokenizer or Utf8BoundTokenizer()
    batch = Batch(project.config['stage4']['total_tokens'] if budget is None else budget,workers)
    cases = list(project.seeds)
    cfg = project.config
    root = project.out
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8]
    accounting = root/'batches'/run_id
    locked = root/'PROJECT_LOCKED.json'
    project.assert_inputs()
    if action=='check':
        if project.case_errors:
            raise ValueError(str(project.case_errors))
        return {case:len(paired_examples(project,case)) for case in cases}
    with exclusive(project):
        if qa_from is not None:
            import re
            if action not in ('review','run') or stage not in (1,None) or not re.fullmatch(r'[a-f0-9]{64}',qa_from):
                raise ValueError('expected a source QA project version for Stage 1')
            source = project.out.parent/qa_from
            if not source.is_dir():
                raise ValueError('missing QA source version')
            if locked.exists():
                raise ValueError('cannot import into a locked project')
            for case in cases:
                old = source/'cases'/case/'qa.json'
                out = project.case_dir(case)/'qa.json'
                if not old.is_file() or out.exists():
                    continue
                try:
                    design.qa_result(project,case,old)
                except (ValueError,KeyError):
                    continue
                save(out,read(old))
                save(accounting/case/'qa_import.json',dict(source_version=qa_from,sha256=design.file_hash(old)))
        if action=='review':
            return design.review(project)
        if action=='preflight':
            project.freeze_base()
            result = batch.run(cases,1,lambda c,g: _preflight(project,c),accounting/'preflight.json')
            require_batch(result)
            return result
        if action=='lock':
            evidence = manifest(project)
            if approval!=digest(evidence):
                raise ValueError('review digest does not match current evidence')
            if locked.exists():
                if read(locked)['evidence']!=evidence:
                    raise ValueError('sealed evidence changed')
            else:
                save(locked,dict(status='LOCKED',review_digest=approval,evidence=evidence,approved_utc=run_id))
            return {'status':'LOCKED','path':str(locked)}
        if action!='run' or provider is None or getattr(provider,'model',None)!=project.model:
            raise ValueError('configured project model required')
        if stage==4 and not locked.is_file():
            raise ValueError('project requires a reviewed lock before Stage 4')
        if stage!=4 and locked.exists():
            raise ValueError('project version already locked')
        if stage in (None,1):
            def qa(case,guard):
                if case in project.case_errors:
                    raise ValueError('; '.join(project.case_errors[case]))
                out = project.case_dir(case)/'qa.json'
                seed = project.seeds[case]
                if out.exists() and read(out).get('complete'):
                    saved = read(out)
                    if saved['provider_model']!=project.model:
                        raise ValueError('QA model changed')
                    save(accounting/case/'qa.json',saved)
                    verify_stage1_report(seed,saved,config=cfg)
                    return 'reused'
                recorded = accounting/case/'qa.json'
                try:
                    report = calibrate_stage1(seed,provider,tokenizer,guard,config=cfg,output=recorded,dataset_root=project.root)
                finally:
                    if recorded.exists():
                        save(out,read(recorded))
                verify_stage1_report(seed,report,config=cfg)
                return 'passed'
            def qa_allowance(case):
                path = project.case_dir(case)/'qa.json'
                if case in project.case_errors or (path.is_file() and read(path).get('complete')):
                    return 1
                settings = cfg['stage1']
                overhead = settings['max_output_tokens'] + settings['prompt_overhead_tokens']
                full = sum(len(tokenizer.encode(make_prompt(project.seeds[case],a,c))) + overhead
                           for a in ('B0','B1','B2') for c in 'ABC') * settings['repeats']
                return min(full, cfg['stage_token_limits']['1'])
            first = batch.run(cases,qa_allowance,qa,accounting/'stage1.json')
            verdict = design.review(project)
            for case,row in first.items():
                row['design'] = verdict['cases'][case]['design']
                if row['status']=='ok' and not verdict['cases'][case]['passed']:
                    row['status'] = 'design_review_required'
            save(accounting/'stage1.json',first)
            if stage==1:
                require_batch(first)
                return first
        if stage in (None,2):
            project.freeze_base()
            admissions = design.read_decision(project)['cases']
            def calibrate(case,guard):
                if not admissions[case]['passed']:
                    raise ValueError('Stage 1 dual review incomplete: '+case)
                base = project.case_dir(case)
                prior = base/'accepted.json'
                if prior.exists() and read(prior)==dict(qa=digest(read(base/'qa.json')),
                        prep=digest(read(base/'preparation.json')),coding=digest(read(base/'coding.json'))):
                    verify_stage1_report(project.seeds[case],read(base/'qa.json'),config=cfg)
                    for name in ('preparation.json','coding.json'):
                        save(accounting/case/name,read(base/name))
                    return 'reused'
                coding_calibration(project,case,provider,tokenizer,guard,archive=accounting/case)
                save(prior,dict(qa=digest(read(base/'qa.json')),prep=digest(read(base/'preparation.json')),
                                coding=digest(read(base/'coding.json'))))
                return 'passed'
            selected = cases if stage==2 else [c for c in cases if first[c]['status']=='ok']
            result = batch.run(selected,cfg['stage_token_limits']['2'],calibrate,accounting/'stage2.json')
            require_batch(result)
            if stage is None:
                require_batch(first)
            save(root/'repo_versions.json',versions(project))
            if stage==2:
                return result
        if stage in (None,3):
            if versions(project)!=read(root/'repo_versions.json'):
                raise ValueError('preparation changed')
            prep = {c:read(project.case_dir(c)/'preparation.json') for c in cases}
            cap = cfg['stage_token_limits']['3']
            def history(_,guard):
                calls = BudgetedCalls(provider,tokenizer,guard,cfg['stage1'],accounting/'generation.json')
                public, sources = generate(project,calls,prep)
                save(accounting/'public_stream.jsonl',public,lines=True)
                save(accounting/'sources.json',sources)
            require_batch(batch.run(['history'],cap,history,accounting/'history.json'))
            public = [json.loads(line) for line in (root/'public_stream.jsonl').read_text().splitlines()]
            sources = read(root/'sources.json')
            def verify(case,guard):
                calls = BudgetedCalls(provider,tokenizer,guard,cfg['stage1'],accounting/case/'qa_calls.json')
                report = verify_case(project,case,public,sources,calls,provider,tokenizer,guard)
                if not report['passed']:
                    raise ValueError('history verification failed')
            require_batch(batch.run(cases,cfg['stage_token_limits']['2'],verify,accounting/'verify.json'))
            return dict(status='awaiting_review',review_digest=digest(manifest(project)),directory=str(root))
        if stage!=4 or repeats<1:
            raise ValueError('positive repeats and valid stage required')
        seal = read(locked)
        evidence = manifest(project)
        if seal['status']!='LOCKED' or seal['evidence']!=evidence or seal['review_digest']!=digest(evidence):
            raise ValueError('locked evidence changed')
        public = [json.loads(line) for line in (root/'public_stream.jsonl').read_text().splitlines()]
        sources = read(root/'sources.json')
        output = root/'stage4_runs'/run_id
        summary = {}
        systems = adapters if adapters is not None else {'long_context':LongContextConcatAdapter(),'rag':NaiveChunkRAGAdapter()}
        for name,adapter in systems.items():
            from .project import name_id
            name_id(name)
            adapter.ingest(public)
            def assess(case,guard):
                r = exam_case(project,case,adapter,public,sources,provider,tokenizer,guard,output/name/case,repeats)
                if not r['complete']:
                    outcomes = {v for row in r['records'] for v in (row['coding']['outcome'],row['qa']['outcome'])}
                    if 'budget_stop' in outcomes:
                        raise BudgetExceeded('paired run stopped')
                    raise EnvError('paired run incomplete')
                return 'complete'
            result = batch.run(cases,cfg['execution']['trial_token_limit']*3*repeats,assess,output/name/'batch.json')
            reports = [read(p) for p in (output/name).glob('*/report.json')]
            from .project_exam import project_summary
            summary[name] = project_summary(cases, reports, repeats, result)
        save(output/'summary.json',summary)
        return summary


def _preflight(project,case):
    # Separate location: construction checks alone cannot issue a calibration or a lock.
    prepare_case(project,case,output=project.out/'preflight'/case/'preparation.json')
    return 'passed'


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',required=True,type=Path)
    parser.add_argument('--action',choices=['check','preflight','review','run','lock'],default='check')
    parser.add_argument('--stage',type=int,choices=range(1,6))
    parser.add_argument('--model',default=os.getenv('CODETEAMMEM_MODEL'))
    parser.add_argument('--qa-from',help='replay verified QA from this project version')
    parser.add_argument('--budget',type=int)
    parser.add_argument('--workers',type=int,choices=[1,2],default=2)
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--approve')
    args = parser.parse_args(argv)
    if 'domain' in read(args.project):
        from .v2_project import V2Project
        from .v2_factory import run_project as run_v2
        project = V2Project(args.project)
        result = run_v2(project,args.action,stage=args.stage,budget=args.budget,
                        workers=args.workers,approval=args.approve)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return result
    if args.stage == 5:
        parser.error('legacy projects have four stages')
    project = Project(args.project,args.model)
    if args.action=='run' and not args.model:
        parser.error('real runs require a configured model')
    if args.action=='run' and args.stage!=1 and os.getenv('CODETEAMMEM_API_STYLE')!='responses':
        parser.error('Coding requires CODETEAMMEM_API_STYLE=responses')
    if args.action=='run' and (not args.budget or args.budget<1):
        parser.error('real runs require a positive explicit --budget')
    provider = OpenAIChatProvider.from_env(enabled=True,temperature=project.config['stage1']['temperature'],model=args.model) if args.action=='run' else None
    result = run_project(project,args.action,stage=args.stage,provider=provider,budget=args.budget,
                         workers=args.workers,repeats=args.repeats,approval=args.approve,qa_from=args.qa_from)
    print(json.dumps(result,ensure_ascii=False,indent=2))

