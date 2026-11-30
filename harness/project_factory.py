"""V2 project CLI and shared budgeted batch execution."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
from .budget_guard import BudgetExceeded, BudgetGuard
from .project import save
from .stage1_errors import EnvError, EvidenceInsufficient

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


@contextmanager
def exclusive(project):
    with (project.out/'writer.lock').open('a') as handle:
        try:
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('another process owns this project run') from None
        yield



def main(argv):
    from .v2_project import V2Project
    from .v2_factory import run_project
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True, type=Path)
    parser.add_argument('--action', choices=['check','preflight','review','run','lock','smoke'], default='check')
    parser.add_argument('--stage', type=int, choices=range(1,6))
    parser.add_argument('--budget', type=int)
    parser.add_argument('--workers', type=int, choices=[1,2], default=2)
    parser.add_argument('--approve')
    parser.add_argument('--replay-stage2-from', type=Path,
                        help='existing Stage 2 QA JSON or artifact directory; replays raw answers without QA calls')
    parser.add_argument('--replay-stage4-from', type=Path,
                        help='existing Stage 4 artifact directory; replays history generation, only reruns verification')
    args = parser.parse_args(argv)
    project = V2Project(args.project)
    result = run_project(project, args.action, stage=args.stage, budget=args.budget,
                         workers=args.workers, approval=args.approve,
                         replay_stage2_from=args.replay_stage2_from,
                         replay_stage4_from=args.replay_stage4_from)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result
