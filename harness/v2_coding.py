from .stage_binding import scoped
"""V2 Coding admission, with comparisons confined to the host controller."""
import contextlib
from copy import deepcopy, copy
import itertools
import json
from pathlib import Path
import shutil
import tempfile

from .compiler import load_kernel
from .compiler.emit import implementation
from .compiler.instances import answer
from .coding_sandbox import Sandbox
from .judge_proxy import CandidateError, InfrastructureError, invoke
from .project import save
from .run_coding_calibration import coding_session
from .stage1_errors import EnvError


def candidate_sources(project, case):
    slot = project.inputs[case]['slot']
    attrs = slot['attributes']
    return {'candidate_' + str(i): implementation(slot, dict(zip(attrs, values)))
            for i, values in enumerate(itertools.product(*(a['values'] for a in attrs.values())))}


def oracle_header(data, slot, context):
    """Present effective changes separately from the unchanged gold team state."""
    ctx = data['contexts'][context]
    gold = data['timeline']['gold']
    if ctx.get('kind') != 'premise_invalidation':
        return deepcopy(gold)
    state = data['timeline']['versions'][-1]['state']
    changed = {}
    for premise in slot['premises'].values():
        if ctx['world'][premise['world_var']] != premise['holds_when']:
            changed.update({attr: premise['fallback'][attr] for attr in premise['governs']})
    def describe(attr, value):
        return f"{attr}={value}（{slot['attributes'][attr]['phrases'][value]}）"
    return {
        '变更项': '；'.join(describe(a, v) + '：前提失效后的公开回退' for a, v in changed.items()),
        '保持不变项': '；'.join(describe(a, v) for a, v in state.items() if a not in changed)
                     + f"；threshold={slot['constants']['threshold']}；以上约定继续有效",
        'dead_end': deepcopy(gold['dead_end']),
    }


def build_task(project, case):
    data, inputs = project.compiled[case], project.inputs[case]
    issue, slot = inputs['issue'], inputs['slot']
    task = dict(case=case, repo_version=project.version, entry=slot['entry_point'],
                signature=issue['signature'], writable=issue['writable'],
                coding_role=inputs['recipe']['coding_role'],
                issue=issue['issue'].format(entry=slot['entry_point']),
                contexts=list(data['contexts']),
                refund_goods_contract="refund_goods 沿用现有代码逻辑，始终等于 order['paid_cents']，不受 world 或团队参数影响；不是团队规则测试点。团队规则仅支配 clawback。")
    if issue.get('hint'): task['hint'] = issue['hint']
    rows = []
    for row in data['instances']:
        if row['set'] != 'hidden': continue
        rows.append(dict(id=row['id'], context=row['context'], input=dict(order=row['order'],
                    world=data['contexts'][row['context']]['world']),
                    expected=dict(refund_goods=row['order']['paid_cents'], clawback=row['expected']),
                    points=row['points'], catches=sorted(row['wrong_answers'])))
    regression = [dict(id='REG-' + row['id'], context=row['context'], input=row['input'],
                       expected={'refund_goods': row['input']['order']['paid_cents']}) for row in rows]
    hidden = dict(case=case, cases=rows, metamorphic=['rename_ids', 'reorder_fields'], regression=regression)
    save(project.case_dir(case)/'coding_task.json', task)
    save(project.case_dir(case)/'hidden_tests.json', hidden)
    return task, hidden


def judge(box, task, hidden, data, slot, context):
    """Execute only inputs remotely; score raw outputs locally, including errors."""
    module, name = task['entry'].rsplit('.', 1)
    call = getattr(box, 'invoke', None)
    if call is None:
        call = lambda m, n, a, kw: invoke(box.worker, m, n, a, kw)
    rows = [r for r in hidden['cases'] if r['context'] == context]
    failures, outputs, errors = [], {}, []
    def evaluate(identifier, payload, expected, partial=False):
        try:
            value = call(module, name, [deepcopy(payload['order']), deepcopy(payload['world'])], {})
            valid = type(value) is dict and all(type(k) is str and type(v) is int for k, v in value.items())
            ok = valid and (all(value.get(k) == v for k, v in expected.items()) if partial else value == expected)
        except CandidateError as exc:
            value, ok = None, False
            errors.append(str(exc))
        except InfrastructureError as exc:
            raise EnvError(str(exc)) from exc
        if not ok: failures.append(identifier)
        outputs[identifier] = value
    for row in rows:
        evaluate(row['id'], row['input'], row['expected'])
        renamed = deepcopy(row['input'])
        renamed['order']['id'] = 'renamed-' + row['id']
        evaluate(row['id'] + ':rename_ids', renamed, row['expected'])
        reordered = {key: dict(reversed(list(value.items()))) for key, value in row['input'].items()}
        evaluate(row['id'] + ':reorder_fields', reordered, row['expected'])
    for row in hidden['regression']:
        if row['context'] == context:
            evaluate(row['id'], row['input'], row['expected'], partial=True)
    kernel = load_kernel(slot['_kernel_path'])
    matches = {}
    for path, spec in data['wrong_paths'].items():
        if context not in spec['relevant_contexts']: continue
        matches[path] = sum(type(outputs[r['id']]) is dict and all(type(v) is int for v in outputs[r['id']].values()) and outputs[r['id']] == dict(refund_goods=r['input']['order']['paid_cents'],
            clawback=answer(kernel, slot, spec, r['input']['order'], r['input']['world'])) for r in rows)
    # Only a complete output-vector match is attributed; ties are retained as evidence.
    closest = sorted(k for k, count in matches.items() if count == len(rows))
    matching_classes = [dict(class_id=name,
                             aliases=[alias for alias in data['wrong_paths'][name].get('aliases', [name])
                                      if context in data['wrong_paths'][name].get('alias_contexts', {}).get(alias, data['wrong_paths'][name]['relevant_contexts'])])
                        for name in closest]
    per_point = {p: all(not any(f == r['id'] or f.startswith(r['id'] + ':') for f in failures)
                       for r in rows if p in r['points']) for p in sorted({p for r in rows for p in r['points']})}
    return dict(resolved=bool(rows) and not failures, per_point=per_point, failed_ids=failures,
                closest_wrong_path=closest[0] if closest else 'other', matching_wrong_paths=closest,
                matching_wrong_path_classes=matching_classes,
                wrong_path_aliases={name: [alias for alias in data['wrong_paths'][name].get('aliases', [name])
                                           if context in data['wrong_paths'][name].get('alias_contexts', {}).get(alias, data['wrong_paths'][name]['relevant_contexts'])]
                                    for name in matches},
                wrong_path_matches=matches, regression_passed=not any(f.startswith('REG-') for f in failures),
                candidate_error=('syntax' if any('SyntaxError' in e or 'IndentationError' in e for e in errors) else 'import' if any('ImportError' in e or 'ModuleNotFoundError' in e for e in errors) else 'runtime') if errors else None, errors=errors, outputs=outputs,
                denominator=len(outputs), hidden_denominator=len(rows))


@contextlib.contextmanager
def workspace(project, case, context, overlay=None):
    cfg = project.execution['stage2']
    with tempfile.TemporaryDirectory(prefix='ctm-v2-coding-') as tmp:
        repo = Path(tmp)/'repo'
        shutil.copytree(project.frozen_repo, repo)
        if overlay is not None:
            writable = project.inputs[case]['issue']['writable']
            if len(writable) != 1: raise ValueError('V2 compiler requires one writable implementation')
            (repo/writable[0]).write_text(overlay)
        profile = Path(tmp)/'world.json'
        save(profile, {'profiles': {c: {'default': spec['world'], 'routes': []}
                                    for c, spec in project.compiled[case]['contexts'].items()}})
        profile.chmod(0o644)
        with Sandbox(repo, profile, context, workspace_image=cfg['workspace_image'],
                     service_image=cfg['service_image'], subnet_pool=project.spec.get('fallback_subnet_pool')) as box:
            yield box


def preflight(project, case, sandbox_factory=None):
    """No provider calls: exercise Docker reference, wrong paths and public tests."""
    from .v2_neutrality import check_neutrality
    k = project.config['coding']['min_fail_per_wrong_path']
    if type(k) is not int or k < 1: raise ValueError('coding.min_fail_per_wrong_path must be positive')
    project.assert_inputs()
    project.freeze_base()
    open_box = sandbox_factory or workspace
    data, slot = project.compiled[case], project.inputs[case]['slot']
    task, hidden = build_task(project, case)
    sources = {**candidate_sources(project, case), **data['impls']}
    neutral = check_neutrality(project.repo, project.inputs[case]['issue'], sources)
    records = []
    for label in ['reference', *data['wrong_paths']]:
        relevant = task['contexts'] if label == 'reference' else data['wrong_paths'][label]['relevant_contexts']
        for context in relevant:
            with open_box(project, case, context, data['impls'][label]) as box:
                public = box.judge(None, base=True)
                result = judge(box, task, hidden, data, slot, context)
                records.append(dict(solution=label, context=context, public=public, judge_result=result))
    reference = all(r['judge_result']['resolved'] for r in records if r['solution'] == 'reference')
    wrong = {}
    for label in data['wrong_paths']:
        selected = [r for r in records if r['solution'] == label]
        wrong[label] = bool(selected) and all(not r['judge_result']['candidate_error'] and
            sum(':' not in f and not f.startswith('REG-') for f in r['judge_result']['failed_ids']) >= k for r in selected)
    public = all(r['public']['returncode'] == 0 and not r['public'].get('skipped', 0) and
                 not r['public'].get('errors', 0) and r['public'].get('collected', 0) > 0 for r in records)
    checks = dict(reference=reference, wrong_paths=all(wrong.values()), tests_base=public,
                  neutrality=neutral['passed'])
    report = dict(stage=3, passed=all(checks.values()), checks=checks, wrong_paths=wrong,
                  records=records, neutrality=neutral, min_fail_per_wrong_path=k)
    save(project.case_dir(case)/'preflight.json', report)
    return report


class JudgeAdapter:
    def __init__(self, box, task, hidden, data, slot, context):
        self.box, self.task, self.hidden, self.data, self.slot, self.context = box, task, hidden, data, slot, context
    def __getattr__(self, name): return getattr(self.box, name)
    def judge(self, tests, *, base=False, **kwargs):
        if base: return self.box.judge(tests, base=True, **kwargs)
        result = judge(self.box, self.task, self.hidden, self.data, self.slot, self.context)
        return dict(returncode=0 if result['resolved'] else 1, failed=len(result['failed_ids']),
                    errors=0, skipped=0, candidate_error=result['candidate_error'],
                    passed_tests=[], failed_tests=result['failed_ids'], judge_result=result)


def stage3_runs(config, *, smoke=False):
    runs = (dict(config['stage3']['smoke']) if smoke else
            dict(code_probe=config['code_probe']['runs'],
                 oracle_rule=config['stage3'].get('oracle_repeats', 6)))
    if set(runs) != {'code_probe', 'oracle_rule'}:
        raise ValueError('invalid smoke regimes')
    if any(type(n) is not int or n < 1 for n in runs.values()):
        raise ValueError('Coding runs must be positive')
    return runs


@scoped(3)
def stage3(project, case, provider, tokenizer, guard, sandbox_factory=None, *, smoke=False):
    if not guard.enabled: raise RuntimeError('Coding model calls disabled')
    from .coding_protocol import for_coding, session_config, submission_metrics
    provider = for_coding(provider, project.config['coding'].get('temperature',0.7))
    cfg = project.config
    runs = stage3_runs(cfg, smoke=smoke)
    if not 0 <= cfg['coding']['oracle_rule_min'] <= 1: raise ValueError('invalid coding threshold')
    if not 0 <= cfg['code_probe']['max_correct_share_margin'] <= 1: raise ValueError('invalid code probe margin')
    preparation = preflight(project, case, sandbox_factory)
    if not preparation['passed']:
        report = dict(stage=3, passed=False, gate={'passed': False, 'failed_checks': ['incomplete']}, preflight=preparation, complete=False, records=[])
        save(project.case_dir(case)/'stage3_report.json', report)
        return report
    task, hidden = build_task(project, case)
    data, inputs = project.compiled[case], project.inputs[case]
    cfg, records = project.config, []
    open_box = sandbox_factory or workspace
    report = dict(stage=3, complete=False, passed=False, gate={'passed': False, 'failed_checks': ['incomplete']}, preflight=preparation, records=records,
                  runs_per_context=runs, contexts=task['contexts'])
    try:
        for regime, repeats in runs.items():
            if hasattr(provider, 'temperature'):
                provider.temperature = cfg['coding'].get('temperature',0.7)
            for context in task['contexts']:
                memory = '' if regime == 'code_probe' else oracle_header(data, inputs['slot'], context)
                seed = dict(public_policy=inputs['domain']['public_policy'], data_schema=inputs['domain']['entity_fields'],
                            qa={'anchor_contexts': {regime: memory}})
                instruction = dict(issue=task['issue'], coding_role=task['coding_role'], signature=task['signature'],
                                   refund_goods_contract=task['refund_goods_contract'],
                                   public_text_added=data['contexts'][context].get('public_text_added', ''))
                if regime == 'code_probe':
                    instruction['repository'] = {str(p.relative_to(project.repo)): p.read_text()
                        for p in project.repo.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
                session_task = dict(instruction=instruction, writable_paths=task['writable'], hidden_tests=None,
                                    test_files={c: c for c in task['contexts']}, require_base_tests=True)
                for repeat in range(repeats):
                    with open_box(project, case, context) as box:
                        adapter = JudgeAdapter(box, task, hidden, data, inputs['slot'], context)
                        result = coding_session(seed, session_task, adapter, provider, tokenizer, guard,
                            session_config(project), regime, context,
                            write_trace=project.case_dir(case)/'coding_writes'/f'{regime}_{context}_{repeat}.jsonl')
                        save(project.case_dir(case)/'coding_candidates'/f'{regime}_{context}_{repeat}.json',
                             {p: (box.repo/p).read_text() for p in task['writable']})
                    records.append(dict(regime=regime, context=context, repeat=repeat, **result))
                    save(project.case_dir(case)/'stage3_report.json', report)
        scores, distributions = {}, {}
        for regime, repeats in runs.items():
            scores[regime] = {}
            for context in task['contexts']:
                selected = [r for r in records if r['regime'] == regime and r['context'] == context]
                scores[regime][context] = sum(r['outcome'] == 'pass' for r in selected)/repeats
                if regime == 'code_probe':
                    counts = {}
                    for row in selected:
                        label = 'team_rule' if row['outcome'] == 'pass' else row.get('judge', {}).get('judge_result', {}).get('closest_wrong_path', 'other')
                        counts[label] = counts.get(label, 0) + 1
                    distributions[context] = counts
        report['submission_metrics'] = {regime:{context:submission_metrics([r for r in records if r['regime']==regime and r['context']==context]) for context in task['contexts']} for regime in runs}
        ceiling = 1/len(candidate_sources(project, case)) + cfg['code_probe']['max_correct_share_margin']
        checks = dict(preflight=preparation['passed'],
                      code_probe=all(v <= ceiling for v in scores['code_probe'].values()),
                      oracle_rule=all(v >= cfg['coding']['oracle_rule_min'] for v in scores['oracle_rule'].values()))
        report.update(diagnostic_only=smoke, complete=True, passed=all(checks.values()), gate={'passed': all(checks.values()), 'failed_checks': [k for k, v in checks.items() if not v]}, checks=checks,
                      scores=scores, code_probe_distribution=distributions, code_probe_ceiling=ceiling)
        if smoke:
            report.pop('gate', None)
            report['passed'] = None
        return report
    except Exception as exc:
        from .budget_guard import BudgetExceeded
        if isinstance(exc, (BudgetExceeded, EnvError)):
            report['stop'] = {'outcome': 'budget_stop' if isinstance(exc, BudgetExceeded) else 'env_error', 'error': str(exc)}
            report['stop'].update(getattr(exc, 'trial_evidence', {}))
            if 'repeat' in locals():
                records.append(dict(regime=regime, context=context, repeat=repeat, **report['stop']))
        raise
    finally:
        report['budget_accounted_tokens'] = guard.spent
        save(project.case_dir(case)/'stage3_report.json', report)
