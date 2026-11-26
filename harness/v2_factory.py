"""Five-stage V2 controller; this batch implements admission Stages 1–3."""
from datetime import datetime, timezone
from uuid import uuid4

from .budget_guard import BudgetGuard
from .common import read
from .factory import Factory
from .project import save
from .project_factory import Batch, exclusive, require_batch
from .stage1_errors import CalibrationFailed, EnvError
from .stage1_provider import OpenAIChatProvider, Utf8BoundTokenizer


def run_project(project, action, *, stage=None, provider=None, tokenizer=None, budget=None,
                workers=2, approval=None, reviewer=None, sandbox_factory=None, **unused):
    from . import v2_qa, v2_coding
    from .v2_neutrality import static_check
    project.assert_inputs()
    state_path = project.out/'state.json'
    state = read(state_path) if state_path.exists() else None
    factory = Factory(state, stages=5, case_id=project.spec['id'])
    cases = project.spec['cases']
    tokenizer = tokenizer or Utf8BoundTokenizer()
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8]
    archive = project.out/'batches'/run_id
    with exclusive(project):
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
        if action == 'review':
            if reviewer is None:
                project.require_models()
            return v2_qa.review(project, reviewer=reviewer)
        if action != 'run':
            raise ValueError('V2 locking is reserved for Stage 4 (not implemented in Batch 2b-1)')
        if stage not in (2,3,4,5):
            raise ValueError('V2 run requires --stage 2..5; Stage 1 uses --action check')
        if stage in (4,5):
            raise ValueError(f'V2 Stage {stage} is not implemented in Batch 2b-1')
        if type(budget) is not int or budget < 1:
            raise ValueError('V2 run requires a positive explicit --budget')
        if isinstance(provider, OpenAIChatProvider):
            project.require_models()
        if provider is None:
            models = project.require_models()
            provider = OpenAIChatProvider.from_env(enabled=True, model=models['verifier'],
                                                   temperature=project.config['qa']['temperature'])
        if factory.state['gate'] and approval != project.version:
            raise ValueError('Gate requires --approve '+project.version)
        if stage == 2 and reviewer is None:
            project.require_models()
        if stage == 3:
            def no_new_review(*args):
                raise ValueError('Stage 2 evidence changed; repeat QA and design review')
            decision = v2_qa.review(project, reviewer=no_new_review)
            if not all(r['passed'] for r in decision['cases'].values()):
                raise ValueError('Stage 2 admission evidence does not pass')
        batch = Batch(budget, workers)
        def execute(_):
            # Each case reserves its complete allowance using the existing batch accountant.
            cap = min(budget, project.execution['stage_token_limits'][str(stage-1)])
            def run_case(case, guard):
                if stage == 2:
                    report = v2_qa.calibrate(project, case, provider, tokenizer, guard)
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
                review = v2_qa.review(project, reviewer=reviewer)
                return all(row['passed'] for row in review['cases'].values())
            return all(row['value']['gate']['passed'] for row in results.values())
        try:
            factory.advance(stage, execute, approve=approval == project.version)
        finally:
            factory.state['budget_accounted_tokens'] = budget - batch.remaining
            save(state_path, factory.state)
        return dict(stage=stage, version=project.version, state=factory.state, approval=project.version)
