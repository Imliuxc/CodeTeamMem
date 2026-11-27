"""Non-gate backbone comparison on the exact compiled Stage 2 call plan."""
import argparse
from datetime import datetime, timezone
from uuid import uuid4

from .budget_guard import BudgetGuard, BudgetExceeded
from .project import save, digest
from .stage1_errors import EnvError
from .stage1_provider import (provider_for_backbone, backbone_config,
                              OpenAIOfficialResponsesProvider, Utf8BoundTokenizer)
from .v2_project import V2Project
from . import v2_qa


def run(project, *, backbone_id, budget, verify_only=False):
    if type(budget) is not int or budget < 1:
        raise ValueError('positive explicit comparison budget required')
    project.assert_inputs()
    row = backbone_config(project.config, purpose='comparison', backbone_id=backbone_id)
    directory = project.out/'diagnostics'/'stage2_comparison'/(
        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')+'-'+uuid4().hex[:8])
    directory.mkdir(parents=True, exist_ok=False)
    guard = BudgetGuard(budget, enabled=True)
    manifest = dict(evidence_kind='non_gate_comparison', version=project.version,
                    backbone=row, budget=budget, complete=False, verify_only=verify_only,
                    plan_digest=digest({c:list(v2_qa.items(project,c)) for c in project.compiled}),
                    results={}, tokens=0)
    save(directory/'manifest.json', manifest)
    try:
        provider = provider_for_backbone(project.config, purpose='comparison',
                    backbone_id=backbone_id, enabled=True,
                    temperature=project.config['qa']['temperature'])
        if isinstance(provider, OpenAIOfficialResponsesProvider):
            evidence = provider.verify_model()
            save(directory/'models_list.json', evidence)
            if not evidence['exact_match']:
                raise EnvError('configured model id absent from official models list')
        if not verify_only:
            for case in project.compiled:
                result = v2_qa.calibrate(project, case, provider, Utf8BoundTokenizer(), guard,
                             output=directory/(case+'.json'), persist_gate_evidence=False)
                manifest['results'][case] = dict(complete=result['complete'],
                    metrics=result['metrics'], per_context_metrics=result['per_context_metrics'],
                    headroom=result['headroom'])
        manifest['complete'] = True
    except (EnvError, BudgetExceeded) as exc:
        manifest.update(status='budget_stop' if isinstance(exc,BudgetExceeded) else 'env_error',
                        error=str(exc))
    finally:
        manifest['tokens'] = guard.spent
        save(directory/'manifest.json', manifest)
    return dict(directory=str(directory), **manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--construction')
    parser.add_argument('--backbone', required=True)
    parser.add_argument('--budget', type=int, required=True)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    project = V2Project(args.project, construction=args.construction)
    result = run(project, backbone_id=args.backbone, budget=args.budget,
                 verify_only=args.verify_only)
    import json
    print(json.dumps(dict(directory=result['directory'], complete=result['complete'],
                          status=result.get('status'), tokens=result['tokens'])))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
