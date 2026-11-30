"""Stage 4 replay runner: reuses existing public_stream.jsonl from a prior artifact,
skips history generation and runs only verify_case(). Not in any stage binding.

Usage:
    python3 -m benchmark4.harness.run_stage4_replay \
        --project datasets/refund_v2/project.yaml \
        --replay-from datasets/refund_v2/artifacts/<hash> \
        --budget 1000000
"""
import argparse, json
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True, type=Path)
    parser.add_argument('--replay-from', required=True, type=Path,
                        help='Artifact directory with public_stream.jsonl + sources.json + render_audit.json')
    parser.add_argument('--budget', type=int, required=True)
    args = parser.parse_args(argv)

    from .v2_project import V2Project
    from .stage1_provider import OpenAIChatProvider, Utf8BoundTokenizer
    from .budget_guard import BudgetGuard
    from .project import save, digest
    from .common import read
    from .factory import Factory
    from .project_factory import exclusive
    from . import v2_history
    from .stage_binding import chain

    project = V2Project(args.project)
    state_path = project.out / 'state.json'
    state = read(state_path) if state_path.exists() else None
    factory = Factory(state, stages=5, case_id=project.spec['id'], execution=project.execution)

    models = project.require_models()
    verifier = OpenAIChatProvider.from_env(enabled=True, model=models['verifier'],
                                           temperature=project.config['qa']['temperature'])
    tokenizer = Utf8BoundTokenizer()

    from .v2_project import stage_budget
    stage_limit, _ = stage_budget(project.config, 4, args.budget)
    guard = BudgetGuard(stage_limit, enabled=True)

    result = {}
    with exclusive(project):
        def execute(_):
            result.update(v2_history.stage4(project, None, verifier, tokenizer, guard,
                                            replay_from=args.replay_from))
            return result['passed']
        try:
            factory.advance(4, execute, approve=False)
            if result.get('passed'):
                factory.state.update(status='awaiting_review', gate=True)
                evidence = v2_history.manifest(project)
                result.update(status='awaiting_review', review_digest=digest(evidence),
                              directory=str(project.out))
        except Exception as exc:
            result['error'] = str(exc)
        finally:
            factory.state['budget_accounted_tokens'] = guard.spent
            save(state_path, factory.state)

    print(json.dumps(dict(result, stage=4, version=project.version, state=factory.state),
                     ensure_ascii=False, indent=2))
    return result


if __name__ == '__main__':
    main()
