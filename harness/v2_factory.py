"""Five-stage V2 controller with reviewed history locks and formal measurement."""
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .budget_guard import BudgetGuard
from .common import read
from .factory import Factory
from .project import save, digest, tree
from .project_factory import Batch, exclusive, require_batch
from .stage1_errors import CalibrationFailed, EnvError, EvidenceInsufficient
from .stage1_provider import OpenAIChatProvider, Utf8BoundTokenizer, backbone_config, provider_for_backbone


def run_project(project, action, *, stage=None, provider=None, tokenizer=None, budget=None,
                workers=2, approval=None, reviewer=None, sandbox_factory=None,
                generator_provider=None, verifier_provider=None, adapters=None, **unused):
    from . import v2_qa, v2_coding
    from .v2_neutrality import static_check
    project.assert_inputs()
    state_path = project.out/'state.json'
    state = read(state_path) if state_path.exists() else None
    factory = Factory(state, stages=5, case_id=project.spec['id'], execution=project.execution)
    cases = project.spec['cases']
    replay_stage2_from = unused.pop('replay_stage2_from', None)
    replay_stage4_from = unused.pop('replay_stage4_from', None)
    if replay_stage2_from is not None and stage != 2:
        raise ValueError('Stage 2 replay source requires --stage 2')
    tokenizer = tokenizer or Utf8BoundTokenizer()
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8]
    archive = project.out/'batches'/run_id
    with exclusive(project):
        if action == 'lock' or (action == 'run' and stage in (4, 5)):
            return _later_stages(project, factory, action, stage, provider, tokenizer, budget,
                                 approval, generator_provider, verifier_provider, adapters,
                                 sandbox_factory, run_id, state_path, replay_stage4_from=replay_stage4_from)
        if (project.out/'PROJECT_LOCKED.json').exists() and action != 'check':
            raise ValueError('project version already locked')
        if action == 'check':
            results = {}
            def check(_):
                for case in cases:
                    neutral = static_check(project, case)
                    save(project.case_dir(case)/'neutrality.json', neutral)
                    results[case] = dict(compile=project.compiled[case]['static_check'], neutrality=neutral)
                save(project.out/'stage1_report.json', results)
                return all(r['compile']['passed'] and r['neutrality']['passed'] for r in results.values())
            try:
                if factory.state['stage'] == 0:
                    factory.advance(1, check)
                elif not check(1):
                    raise ValueError('Stage 1 static checks failed')
            finally:
                save(state_path, factory.state)
            return dict(stage=1, version=project.version, cases=results, state=factory.state,
                        approval=project.version)
        if action == 'preflight':
            results = {c:v2_coding.preflight(project,c,sandbox_factory=sandbox_factory) for c in cases}
            if not all(r['passed'] for r in results.values()):
                raise ValueError('V2 Docker self-check failed; see preflight.json')
            return results
        if action == 'smoke' and stage == 3:
            from copy import copy
            from .v2_project import stage_budget
            if type(budget) is not int or budget < 1: raise ValueError('smoke requires positive budget')
            def no_review(*args): raise ValueError('Stage 2 evidence changed')
            if not all(r['passed'] for r in v2_qa.review(project, reviewer=no_review)['cases'].values()):
                raise ValueError('Stage 2 admission failed')
            if provider is None:
                models = project.require_models()
                provider = OpenAIChatProvider.from_env(enabled=True, model=models['verifier'], temperature=project.config['qa']['temperature'])
            diagnostic = copy(project)
            diagnostic.case_dir = lambda c: project.out/'smoke_runs'/run_id/c
            guard = BudgetGuard(stage_budget(project.config, 3, budget)[0], enabled=True)
            return {c: v2_coding.stage3(diagnostic, c, provider, tokenizer, guard, sandbox_factory, smoke=True) for c in cases}
        if action == 'smoke':
            if stage != 2 or type(budget) is not int or budget < 1:
                raise ValueError('smoke requires --stage 2 and positive --budget')
            if not all(d['static_check']['passed'] for d in project.compiled.values()):
                raise ValueError('Smoke requires passing compile')
            if project.config.get('stage2', {}).get('early_review', False):
                early = v2_qa.review(project, reviewer=reviewer, early=True)
                if not all(row['passed'] for row in early['cases'].values()):
                    raise ValueError('Early design review failed; smoke not started')
            from . import v2_smoke
            from .v2_project import stage_budget
            if provider is None:
                project.require_models()
                provider = provider_for_backbone(project.config, enabled=True,
                                                temperature=project.config['qa']['temperature'])
            limit, _ = stage_budget(project.config, 2, budget)
            guard = BudgetGuard(limit, enabled=True)
            return {case: v2_smoke.run(project, case, provider, tokenizer, guard,
                    project.out/'smoke_runs'/run_id/(case+'.json')) for case in cases}
        if action == 'review':
            if reviewer is None:
                project.require_models()
            return v2_qa.review(project, reviewer=reviewer)
        if action != 'run':
            raise ValueError('unknown V2 action')
        if stage not in (2,3,4,5):
            raise ValueError('V2 run requires --stage 2..5; Stage 1 uses --action check')
        if type(budget) is not int or budget < 1:
            raise ValueError('V2 run requires a positive explicit --budget')
        if isinstance(provider, OpenAIChatProvider):
            project.require_models()
            if stage == 2 and provider.model != backbone_config(project.config)['model']:
                raise ValueError('Gate 2 requires the admission backbone')
        if provider is None and replay_stage2_from is None:
            models = project.require_models()
            provider = (provider_for_backbone(project.config, enabled=True,
                         temperature=project.config['qa']['temperature']) if stage == 2 else
                        OpenAIChatProvider.from_env(enabled=True, model=models['verifier'],
                         temperature=project.config['qa']['temperature']))
        if factory.state['gate'] and approval != project.version:
            raise ValueError('Gate requires --approve '+project.version)
        if stage == 2 and reviewer is None:
            project.require_models()
        if stage == 2 and project.config.get('stage2', {}).get('early_review', False):
            if not all(d['static_check']['passed'] for d in project.compiled.values()):
                raise ValueError('Early review requires passing compile')
            early = v2_qa.review(project, reviewer=reviewer, early=True)
            if not all(row['passed'] for row in early['cases'].values()):
                raise ValueError('Early design review failed; QA not started')
        if stage == 3:
            def no_new_review(*args):
                raise ValueError('Stage 2 evidence changed; repeat QA and design review')
            early = v2_qa.review(project, reviewer=no_new_review, early=True)
            if not all(r['passed'] for r in early['cases'].values()):
                raise ValueError('Early Stage 2 review does not pass')
            decision = v2_qa.review(project, reviewer=no_new_review)
            if not all(r['passed'] for r in decision['cases'].values()):
                raise ValueError('Stage 2 admission evidence does not pass')
        from .v2_project import stage_budget
        stage_limit, cap = stage_budget(project.config, stage, budget)
        batch = Batch(stage_limit, workers)
        def execute(_):
            # Each case reserves its complete allowance using the existing batch accountant.
            # Limits belong to the V2 construction plan, not frozen execution policy.
            def run_case(case, guard):
                if stage == 2:
                    if replay_stage2_from is None:
                        report = v2_qa.calibrate(project, case, provider, tokenizer, guard)
                    else:
                        source = Path(replay_stage2_from).resolve()
                        if source.is_dir():
                            source = source/'cases'/case/'stage2_qa.json'
                        elif len(cases) != 1:
                            raise ValueError('multi-case Stage 2 replay requires an artifact directory')
                        source_report = read(source)
                        from .stage_carryover import carry_qa
                        report = carry_qa(project, case, source, source_report)
                        report['replay_source'] = dict(
                            path=str(source), records=digest(source_report['records']))
                        save(project.case_dir(case)/'stage2_qa.json', report)
                        save(project.case_dir(case)/'stage2_report.json', report)
                else:
                    report = v2_coding.stage3(project,case,provider,tokenizer,guard,
                                             sandbox_factory=sandbox_factory)
                return report
            results = batch.run(cases, cap, run_case, archive/f'stage{stage}.json')
            if any(r['status']=='budget_stop' for r in results.values()):
                from .budget_guard import BudgetExceeded
                raise BudgetExceeded('V2 stage budget exhausted')
            if any(r['status']=='env_error' for r in results.values()):
                raise EnvError('V2 stage infrastructure failed; see batch evidence')
            require_batch(results)
            project.assert_inputs()
            if stage == 2:
                failed_checks = {check for row in results.values()
                                 for check in row['value']['qa_gate']['failed_checks']}
                prior_high = any(share is not None and share > row['value']['prior_probe']['limit'][attr]
                                 for row in results.values() for attr,share in row['value']['prior_probe']['team_value_share'].items())
                if not prior_high and 'negative_control_evidence' in failed_checks and failed_checks <= {'negative_control_evidence','prior_probe'}:
                    raise EvidenceInsufficient('Negative-control parse errors cannot establish low ability; review evidence before rerunning QA')
                if failed_checks:
                    return False
                review = v2_qa.review(project, reviewer=reviewer)
                return all(row['passed'] for row in review['cases'].values())
            passed = all(row['value']['gate']['passed'] for row in results.values())
            if passed:
                save(project.out/'stage3_admission.json', _stage3_evidence(project))
            return passed
        try:
            factory.advance(stage, execute, approve=approval == project.version)
        finally:
            factory.state['budget_accounted_tokens'] = stage_limit - batch.remaining
            save(state_path, factory.state)
        return dict(stage=stage, version=project.version, state=factory.state, approval=project.version)


def _stage3_evidence(project):
    """Bind successful construction reports and candidate traces before rendering."""
    return dict(binding=project.bindings[3]['digest'], cases={case: {p:h for p,h in tree(project.case_dir(case)).items()
                   if p in ('stage3_report.json', 'preflight.json', 'coding_task.json', 'hidden_tests.json')
                   or p.startswith(('coding_writes/', 'coding_candidates/'))}
            for case in project.spec['cases']})


def _later_stages(project, factory, action, stage, provider, tokenizer, budget, approval,
                  generator, verifier, adapters, sandbox_factory, run_id, state_path, *,
                  replay_stage4_from=None):
    from . import v2_history, v2_exam
    from .budget_guard import BudgetExceeded
    locked = project.out/'PROJECT_LOCKED.json'
    if action == 'lock':
        evidence = v2_history.manifest(project)
        if approval != digest(evidence):
            raise ValueError('review digest does not match current evidence')
        if factory.state['stage'] != 4:
            raise ValueError('Stage 4 review required before lock')
        if locked.exists():
            v2_history.validate_lock(project)
        else:
            save(locked, dict(status='LOCKED', review_digest=approval, evidence=evidence,
                              approved_utc=run_id))
        factory.state.update(status='LOCKED', gate=True)
        save(state_path, factory.state)
        return dict(status='LOCKED', path=str(locked), review_digest=approval)
    if stage == 5:
        v2_history.validate_lock(project)
    elif locked.exists():
        raise ValueError('project version already locked')
    if type(budget) is not int or budget < 1:
        raise ValueError('V2 run requires a positive explicit --budget')
    verifier = verifier or provider
    if isinstance(verifier, OpenAIChatProvider) or isinstance(generator, OpenAIChatProvider):
        models = project.require_models()
        if verifier is not None and getattr(verifier, 'model', None) != models['verifier']:
            raise ValueError('configured verifier model required')
        if stage == 4 and generator is not None and getattr(generator, 'model', None) != models['generator']:
            raise ValueError('configured generator model required')
    if verifier is None:
        models = project.require_models()
        verifier = OpenAIChatProvider.from_env(enabled=True, model=models['verifier'],
                                               temperature=project.config['qa']['temperature'])
    if stage == 4 and generator is None:
        models = project.require_models()
        generator = OpenAIChatProvider.from_env(enabled=True, model=models['generator'],
                                                temperature=project.config['qa']['temperature'])
    if stage == 4:
        if read(project.out/'stage3_admission.json') != _stage3_evidence(project):
            raise ValueError('Stage 3 admission evidence changed')
        from . import v2_qa
        def no_review(*args):
            raise ValueError('Stage 2 evidence changed; repeat admission')
        if not all(r['passed'] for r in v2_qa.review(project, reviewer=no_review)['cases'].values()):
            raise ValueError('Stage 2 admission evidence does not pass')
    from .v2_project import stage_budget
    stage_limit, _ = stage_budget(project.config, stage, budget)
    guard = BudgetGuard(stage_limit, enabled=True)
    result = {}
    def execute(_):
        if stage == 4:
            result.update(v2_history.stage4(project, generator, verifier, tokenizer, guard,
                                            replay_from=replay_stage4_from))
            return result['passed']
        output = project.out/'stage5_runs'/run_id
        result.update(v2_exam.run(project, verifier, tokenizer, guard, output,
                                  adapters=adapters, sandbox_factory=sandbox_factory))
        if not result['complete']:
            if guard.tripped:
                raise BudgetExceeded('Stage 5 incomplete: budget exhausted')
            raise EnvError('Stage 5 incomplete; inspect summary and trial evidence')
        return True
    try:
        factory.advance(stage, execute, approve=approval == project.version or stage == 5)
        if stage == 4:
            factory.state.update(status='awaiting_review', gate=True)
            evidence = v2_history.manifest(project)
            result.update(status='awaiting_review', review_digest=digest(evidence),
                          review_cases=evidence['review_cases'], directory=str(project.out))
        return dict(result, stage=stage, version=project.version, state=factory.state)
    finally:
        factory.state['budget_accounted_tokens'] = guard.spent
        save(state_path, factory.state)
