"""Small protocol diagnostic; never writes QA admission evidence."""
import copy

from . import v2_qa
from .project import save


def plan(project, case):
    cfg = project.config.get('stage2', {}).get('smoke', {})
    roles = sorted({e['role'] for e in project.compiled[case]['skeleton']})
    role = cfg.get('single_role_role', roles[0])
    if role not in roles:
        raise ValueError('unknown smoke role')
    counts = {key: cfg.get(key, default) for key, default in
              [('oracle_rule', 1), ('full_facts', 1), ('prior_probe', 5), ('single_role', 1)]}
    if any(type(n) is not int or n < 1 for n in counts.values()):
        raise ValueError('positive smoke repeat counts required')
    # Use shared prompt construction with an independent, explicitly sized plan.
    view = copy.copy(project)
    view.config = copy.deepcopy(project.config)
    view.config['qa']['repeats'] = max(counts.values())
    view.config['prior_probe']['runs'] = counts['prior_probe']
    view.config.setdefault('stage2', {})['single_role_repeats'] = counts['single_role']
    view.config['stage2']['reference_repeats'] = max(counts['oracle_rule'], counts['full_facts'])
    for item in v2_qa.items(view, case):
        regime = item['regime']
        if regime.startswith('single_role:') and regime != 'single_role:' + role:
            continue
        if item['repeat'] < counts[regime.split(':')[0]]:
            yield item


def run(project, case, provider, tokenizer, guard, output):
    cfg = project.config.get('stage2', {}).get('smoke', {})
    parse_max = cfg.get('parse_error_max', .1)
    oracle_min = cfg.get('oracle_per_instance_min', .8)
    if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in (parse_max, oracle_min)):
        raise ValueError('smoke thresholds must be in [0,1]')
    planned = list(plan(project, case))
    report = dict(kind='smoke', gate_evidence=False, complete=False, planned_calls=len(planned), records=[])
    provider = copy.copy(provider)
    try:
        for item in planned:
            provider.temperature = item['temperature']
            raw = guard.call(provider, v2_qa.prompt(item), tokenizer=tokenizer,
                             max_output=project.config['qa'].get('max_output_tokens', 4096),
                             prompt_overhead=project.execution['stage1']['prompt_overhead_tokens'], truncate=False)
            try:
                answer = v2_qa.parse(raw, item['expected'])
                outcome = 'pass' if answer == item['expected'] else 'model_wrong'
            except (ValueError, TypeError):
                answer, outcome = {}, 'parse_error'
            report['records'].append(dict(item=item, raw_answer=raw, outcome=outcome,
                correct=sum(answer.get(k) == v for k, v in item['expected'].items()), total=len(item['expected'])))
            save(output, report)
        regimes = {}
        for row in report['records']:
            metric = regimes.setdefault(row['item']['regime'], dict(correct=0, denominator=0, calls=0, parse_errors=0))
            metric['correct'] += row['correct']
            metric['denominator'] += row['total']
            metric['calls'] += 1
            metric['parse_errors'] += row['outcome'] == 'parse_error'
        for metric in regimes.values():
            metric['per_instance_accuracy'] = metric['correct'] / metric['denominator']
        rate = sum(r['outcome'] == 'parse_error' for r in report['records']) / len(planned)
        report.update(complete=True, regimes=regimes, parse_error_rate=rate,
            thresholds=dict(parse_error_max=parse_max, oracle_per_instance_min=oracle_min),
            protocol_problems=(['parse_error_rate'] if rate > parse_max else []) +
                              (['oracle_per_instance'] if regimes['oracle_rule']['per_instance_accuracy'] < oracle_min else []))
        return report
    finally:
        report['budget_accounted_tokens'] = guard.spent
        save(output, report)
