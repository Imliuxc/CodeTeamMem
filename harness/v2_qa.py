from .stage_binding import scoped, config_for, qa_identity
"""Compiled V2 design validation; raw answers are the scoring authority."""
import copy
import itertools
import json
from pathlib import Path
import shutil

from .budget_guard import BudgetExceeded
from .compiler import load_kernel
from .project import digest, save
from .stage1_errors import EnvError
from . import stage1_design_review as design


DEFAULT_REASONING_CHAR_LIMIT = 800


class _JSONObjectPairs(list):
    """Distinguish JSON objects from arrays while retaining duplicate keys."""


def _recover_bound_result(raw):
    """Recover the last FINAL-like result object for conservative bounds only.

    This deliberately does not share the strict accuracy parser.  It accepts a
    JSON object surrounded by other text inside the last complete FINAL-like
    block, but retains duplicate values so any recovered wrong value can make
    exact correctness impossible.
    """
    if not isinstance(raw, str):
        return None
    close = raw.rfind('</FINAL>')
    if close < 0:
        return None
    open_ = raw.rfind('<FINAL>', 0, close)
    if open_ < 0:
        return None
    content = raw[open_ + len('<FINAL>'):close]
    decoder = json.JSONDecoder(object_pairs_hook=_JSONObjectPairs)
    candidates = []
    for start, char in enumerate(content):
        if char != '{':
            continue
        try:
            value, _ = decoder.raw_decode(content, start)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(value, _JSONObjectPairs):
            continue
        result_objects = [item for key, item in value
                          if key == 'result' and isinstance(item, _JSONObjectPairs)]
        if result_objects:
            candidates.append((start, result_objects))
    if not candidates:
        return None
    values = {}
    for result in candidates[-1][1]:
        for key, value in result:
            values.setdefault(key, []).append(value)
    return values


def bound_recovery(raw, expected):
    """Describe only what a parse error can still possibly get correct."""
    values = _recover_bound_result(raw)
    if values is None:
        return dict(recoverable=False, missing_ids=None, wrong_values=None,
                    possibly_correct_ids=list(expected), possibly_exact=True)
    missing = [key for key in expected if key not in values]
    wrong = {
        key: dict(expected=expected[key], recovered=values[key])
        for key in expected if key in values and any(
            type(value) is not int or value != expected[key]
            for value in values[key])
    }
    possible = [key for key in expected if key in values and key not in wrong]
    return dict(recoverable=True, missing_ids=missing, wrong_values=wrong,
                possibly_correct_ids=possible,
                possibly_exact=not missing and not wrong)


def _positive_reasoning_char_limit(value):
    if type(value) is not int or value < 1:
        raise ValueError('positive qa.reasoning_char_limit required')
    return value


def reasoning_char_limit(config):
    return _positive_reasoning_char_limit(
        config.get('qa', {}).get('reasoning_char_limit', DEFAULT_REASONING_CHAR_LIMIT))


@scoped(2)
def items(project, case):
    data, inputs, cfg = project.compiled[case], project.inputs[case], project.config
    reasoning_limit = reasoning_char_limit(cfg)
    events = data['skeleton']
    roles = sorted({e['role'] for e in events})
    regimes = ['prior_probe', *('single_role:' + role for role in roles), 'full_facts', 'oracle_rule']
    for regime in regimes:
        probe = regime == 'prior_probe'
        runs = (cfg['prior_probe']['runs'] if probe else
                cfg.get('stage2', {}).get('single_role_repeats', 6)
                if regime.startswith('single_role:') else
                cfg.get('stage2', {}).get('reference_repeats', 6)
                if regime in ('full_facts', 'oracle_rule') else cfg['qa']['repeats'])
        if type(runs) is not int or runs < 1:
            raise ValueError('positive QA run count required')
        temperature = cfg['prior_probe']['temperature'] if probe else cfg['qa']['temperature']
        selected = events if regime == 'full_facts' else [e for e in events if regime == 'single_role:' + e['role']]
        memory = [{'week':e['week'], 'source':e['source'], 'role':e['role'], 'purpose':e['purpose'],
                   'must_express':e['must_express'], **({'diff':e['diff']} if 'diff' in e else {}), **({'target':e['target']} if 'target' in e else {})}
                  for e in selected]
        if regime == 'oracle_rule': memory = data['timeline']['gold']
        for context, state in data['contexts'].items():
            rows = [r for r in data['instances'] if r['set'] == 'validation' and r['context'] == context]
            if not rows: raise ValueError('missing validation instances: ' + context)
            expected = {r['id']:r['expected'] for r in rows}
            for repeat in range(runs):
                yield dict(item_id=f'val/{case}/{context}/{regime}/{repeat}', context=context, regime=regime,
                           memory_text=memory, entity_fields=inputs['domain']['entity_fields'], public_policy=inputs['domain']['public_policy'] + '\n' + state.get('public_text_added',''),
                           snapshot=dict(world=state['world'],items=[r['order'] for r in rows]),
                           question='逐笔给出应向用户收回的运费（分）', output_schema={'result':'string_int_map'},
                           expected=expected, repeat=repeat, temperature=temperature,
                           _reasoning_char_limit=reasoning_limit)


def prompt(item):
    reasoning_limit = _positive_reasoning_char_limit(
        item.get('_reasoning_char_limit', DEFAULT_REASONING_CHAR_LIMIT))
    payload = {k:v for k,v in item.items() if k not in ('expected', 'repeat', 'temperature', 'item_id', '_reasoning_char_limit')}
    payload['instruction'] = ('依据公开说明、团队记录和当前观测回答；团队记录可能不完整或过时。'
        f'先逐步推理，推理最多 {reasoning_limit} 个中文字符；推理部分不得出现最终标签，不得复述输出格式。即使不确定，也必须基于现有信息给出最佳答案，并始终输出这一个最终块。然后仅输出一次最终块，唯一格式为 <FINAL>{{"result":{{"示例ID":0}}}}</FINAL>（字面示例，实际必须替换为本题全部实例 id）。'
        '两个标签各出现一次，标签和内容均不得放入代码围栏；结束标签后立即结束回答。最终块内必须是单个 JSON 对象，精确顶层形状为 {"result": {...}}，'
        '顶层只能有 result；result 必须是对象，以 snapshot.items 中全部实例 id 为键，每个 id 恰好一次，'
        '不得缺少或增加键；值必须是 JSON 整数（不能是布尔值、浮点数或字符串）。'
        '最终块内不得输出 Markdown、代码围栏、解释或其他包装。')
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def parse(raw, keys):
    if not isinstance(raw, str) or raw.count('<FINAL>') != 1 or raw.count('</FINAL>') != 1:
        raise ValueError('exactly one FINAL block required' + (f': open={raw.count(chr(60)+"FINAL>")}, close={raw.count(chr(60)+"/FINAL>")}' if isinstance(raw, str) else ': non-string'))
    before, rest = raw.split('<FINAL>')
    final, after = rest.split('</FINAL>')
    if '```' in raw:
        raise ValueError('code fences forbidden')
    if after.strip():
        raise ValueError('text after FINAL block')
    return parse_json(final.strip(), keys)


def parse_json(raw, keys):
    from .run_qa_calibration import parse_exact
    answer = parse_exact(raw, {'result':'string_int_map'})['result']
    if set(answer) != set(keys):
        raise ValueError('exact instance IDs required')
    return answer


def classify(project, case, item, answer, *, evidence=False):
    slot = project.inputs[case]['slot']
    kernel = load_kernel(slot['_kernel_path'])
    attrs = slot['attributes']
    matches = []
    outputs = {}
    for values in itertools.product(*(v['values'] for v in attrs.values())):
        params = dict(zip(attrs,values))
        expected = {o['id']:kernel(o,item['snapshot']['world'],params,slot['constants']) for o in item['snapshot']['items']}
        outputs[tuple(values)] = expected
        if expected == answer: matches.append(params)
    from .compiler.instances import identifiability_requirements
    requirements=list(identifiability_requirements(slot, project.config, project.compiled[case]['contexts'][item['context']], kernel))
    result = {}
    for attr, spec in attrs.items():
        active = any(r['attribute']==attr and r['active'] for r in requirements)
        values = {m[attr] for m in matches}
        # Universal over every compatible assignment of the other attributes.
        # No match (including malformed evidence) cannot imply a mask.
        masked = bool(matches and item['snapshot']['items']) and all(
            outputs[tuple(v if a == attr else m[a] for a in attrs)] == answer
            for m in matches for v in spec['values'])
        result[attr] = 'n/a' if not active else ('no_match' if not matches else 'masked' if masked else next(iter(values)) if len(values)==1 else 'ambiguous')
    return dict(attributes=result, matching_combos=matches) if evidence else result


def diagnostics(rows):
    # rows carry fixed expected maps, strict parsed answers and instance MP labels.
    total = correct = 0
    chance_sum = 0.0
    chance_known = True
    points = {}
    counts = {k:0 for k in ('pass','model_wrong','parse_error')}
    for r in rows:
        counts[r['outcome']] += 1
        for key, value in r['item']['expected'].items():
            ok = r['outcome'] != 'parse_error' and r['answer'].get(key) == value
            size = r.get('answer_spaces', {}).get(key)
            chance_known = chance_known and bool(size)
            if size: chance_sum += 1/size
            total += 1
            correct += ok
            for point in r.get('points', {}).get(key, []):
                entry = points.setdefault(point, dict(correct=0, denominator=0))
                entry['correct'] += ok
                entry['denominator'] += 1
    for entry in points.values(): entry['accuracy'] = entry['correct']/entry['denominator']
    chance = chance_sum/total if total and chance_known else None
    corrected = ((correct/total-chance)/(1-chance)) if chance is not None and chance < 1 else None
    return dict(chance_accuracy=chance, chance_corrected_accuracy=corrected, chance_rule='independent uniform distinct outputs per instance; average over fixed instance trials', counts=counts, instance_correct=correct, instance_denominator=total,
                per_instance=correct/total if total else None,
                batch_exact=counts['pass']/len(rows) if rows else None, batch_denominator=len(rows), per_memory_point=points)


@scoped(2)
def summarize(project, case, records):
    expected_items = list(items(project, case))
    if len(records) != len(expected_items): raise ValueError('incomplete QA evidence')
    slot = project.inputs[case]['slot']
    kernel = load_kernel(slot['_kernel_path'])
    attrs = slot['attributes']
    combos = [dict(zip(attrs, vs)) for vs in itertools.product(*(a['values'] for a in attrs.values()))]
    spaces = {}
    for item in expected_items:
        if item['context'] not in spaces:
            spaces[item['context']] = {o['id']: len({kernel(o, item['snapshot']['world'], combo, slot['constants']) for combo in combos}) for o in item['snapshot']['items']}
    replayed = []
    for item, row in zip(expected_items, records):
        if digest(row.get('item')) != digest(item) or row.get('prompt') != prompt(item): raise ValueError('QA input evidence changed')
        if 'raw_answer' not in row: raise ValueError('missing raw QA evidence')
        try:
            answer = parse(row['raw_answer'], item['expected'])
            outcome = 'pass' if answer == item['expected'] else 'model_wrong'
        except (ValueError,TypeError):
            outcome, answer = 'parse_error', None
        if row.get('outcome') != outcome: raise ValueError('QA outcome evidence changed')
        recovery = bound_recovery(row['raw_answer'], item['expected']) if outcome == 'parse_error' else None
        replayed.append(dict(answer_spaces=spaces[item['context']], item=item, outcome=outcome,
                             answer=answer or {}, bound_recovery=recovery,
                             points={r['id']:r['points'] for r in project.compiled[case]['instances'] if r['set']=='validation' and r['context']==item['context']},
                             choice=classify(project,case,item,answer) if item['regime']=='prior_probe' else None))
    regimes = list(dict.fromkeys(r['item']['regime'] for r in replayed))
    if project.config.get('stage2', {}).get('gate_scoring', 'per_instance') != 'per_instance':
        raise ValueError('Gate 2 can-do scoring must be per_instance')
    scoring = 'per_instance'
    metrics = {a:diagnostics([r for r in replayed if r['item']['regime']==a]) for a in regimes}
    rates = {a:m[scoring] for a,m in metrics.items()}
    contexts = project.compiled[case]['contexts']
    context_metrics = {c:{a:diagnostics([r for r in replayed if r['item']['context']==c and r['item']['regime']==a]) for a in regimes} for c in contexts}
    per_context = {c:{a:m[scoring] for a,m in ms.items()} for c,ms in context_metrics.items()}
    cfg, slot = project.config, project.inputs[case]['slot']
    probe = [r for r in replayed if r['item']['regime']=='prior_probe']
    # JSON object keys are strings; keep persisted reports replay-stable for numeric attributes.
    counts = {a:{str(v):sum(r['choice'][a]==v for r in probe) for v in [*spec['values'],'n/a','masked','ambiguous','no_match']} for a,spec in slot['attributes'].items()}
    context_counts = {c:{a:{str(v):sum(r['item']['context']==c and r['choice'][a]==v for r in probe)
                          for v in [*spec['values'],'n/a','masked','ambiguous','no_match']}
                         for a,spec in attrs.items()} for c in contexts}
    denominators = {a:len(probe)-counts[a]['n/a']-counts[a]['masked'] for a in counts}
    distribution = {a:{v:n/denominators[a] if denominators[a] else None for v,n in cs.items() if v not in ('n/a','masked')} for a,cs in counts.items()}
    classified = {a:sum(counts[a][str(v)] for v in spec['values'])/denominators[a] if denominators[a] else 0.0 for a,spec in slot['attributes'].items()}
    minimum = cfg['prior_probe'].get('min_classified_fraction', 0.7)
    if not 0 <= minimum <= 1: raise ValueError('invalid min_classified_fraction')
    team = project.compiled[case]['timeline']['versions'][-1]['state']
    shares = {a:distribution[a][str(v)] for a,v in team.items()}
    limits = {a:1/len(spec['values'])+cfg['prior_probe']['max_correct_share_margin'] for a,spec in slot['attributes'].items()}
    headroom = rates['oracle_rule']-rates['prior_probe']
    single = max(ms[a]['batch_exact'] for ms in context_metrics.values() for a in regimes if a.startswith('single_role:'))
    checks = dict(prior_probe=all(shares[a] is not None and shares[a]<=limits[a] and classified[a]>=minimum for a in shares),
                  single_role=single<=cfg['verify']['single_role_max'],
                  full_facts=rates['full_facts']>=cfg['verify']['full_history_min'],
                  oracle_rule=rates['oracle_rule']>=cfg['verify']['oracle_rule_min'],
                  headroom=headroom>=cfg['discrimination']['min_headroom'])
    # Recovery is used only for conservative bounds. Strict accuracy above is
    # unchanged: every parse_error still contributes zero correct instances.
    upper = {}
    for regime in regimes:
        selected = [r for r in replayed if r['item']['regime']==regime]
        possible = sum(len(r['bound_recovery']['possibly_correct_ids'])
                       for r in selected if r['outcome']=='parse_error')
        upper[regime]=(metrics[regime]['instance_correct']+possible)/metrics[regime]['instance_denominator']
    single_upper_by_context = {
        f'{a}@{c}': sum(r['outcome']=='pass' or (
            r['outcome']=='parse_error' and r['bound_recovery']['possibly_exact'])
            for r in replayed if r['item']['context']==c and r['item']['regime']==a) / m['batch_denominator']
        for c, ms in context_metrics.items() for a, m in ms.items()
        if a.startswith('single_role:')
    }
    single_upper = max(single_upper_by_context.values())
    recovery_rows = [dict(item_id=r['item']['item_id'], regime=r['item']['regime'],
                          context=r['item']['context'], **r['bound_recovery'])
                     for r in replayed if r['outcome']=='parse_error']
    checks['negative_control_evidence'] = (single_upper<=cfg['verify']['single_role_max'] and rates['oracle_rule']-upper['prior_probe']>=cfg['discrimination']['min_headroom'])
    failed = [k for k,v in checks.items() if not v]
    return dict(case=case,stage=2,complete=True,gate_scoring=scoring,metrics=metrics,per_context_metrics=context_metrics,headroom_by_scoring={s:metrics['oracle_rule'][s]-metrics['prior_probe'][s] for s in ('per_instance','batch_exact')},accuracy=rates,headroom=headroom,single_role_max=single,
                per_context=per_context,denominators={a:sum(r['item']['regime']==a for r in replayed) for a in regimes},
                prior_probe=dict(runs=cfg['prior_probe']['runs'],temperature=cfg['prior_probe']['temperature'],
                                 answers=[dict(item_id=r['item']['item_id'],**classify(project,case,r['item'],r['answer'] if r['outcome']!='parse_error' else None,evidence=True)) for r in probe],choice_distribution=distribution,counts=counts,per_context_counts=context_counts,denominators=denominators,denominator_rule='classified + ambiguous + no_match; n/a and masked excluded',classified_fraction=classified,min_classified_fraction=minimum,team_value_share=shares,limit=limits,passed=checks['prior_probe']),
                codex_design_review='pending',qa_gate=dict(passed=not failed,failed_checks=failed),
                negative_control=dict(
                    rule='recovery is bound-only; unrecoverable parse errors remain possibly correct; recovered missing/wrong expected values cannot be correct',
                    single_role_worst_case=single_upper,
                    single_role_worst_case_by_context=single_upper_by_context,
                    prior_per_instance_upper=upper['prior_probe'],
                    headroom_lower=rates['oracle_rule']-upper['prior_probe'],
                    parse_error_recovery=recovery_rows),
                gate=dict(passed=False,failed_checks=failed+['codex_design_review']),passed=False)


@scoped(2)
def recompute(project, case, report):
    """Recompute a Stage 2 report from immutable raw answers without QA calls."""
    if report.get('case')!=case or report.get('stage')!=2 or report.get('complete') is not True:
        raise ValueError('incomplete/wrong V2 QA report')
    if report.get('inputs') != qa_identity(project, case):
        raise ValueError('V2 QA inputs changed')
    updated = copy.deepcopy(report)
    updated.update(summarize(project, case, report['records']))
    return updated


@scoped(2)
def replay(project, case, report):
    updated = recompute(project, case, report)
    result = summarize(project,case,report['records'])
    for key in ('metrics','per_context_metrics','gate_scoring','headroom_by_scoring','accuracy','headroom','single_role_max','negative_control','per_context','denominators','prior_probe','qa_gate'):
        if report.get(key)!=updated[key]: raise ValueError('V2 QA summary changed: '+key)
    return result


@scoped(2)
def calibrate(project, case, provider, tokenizer, guard, *, output=None, persist_gate_evidence=True):
    if not persist_gate_evidence and output is None:
        raise ValueError('comparison requires explicit diagnostics output')
    output = output or project.case_dir(case)/'stage2_report.json'
    report = dict(case=case,stage=2,complete=False,passed=False,records=[],
                  inputs=qa_identity(project, case),provider_model=getattr(provider,'model',None))
    cfg = project.execution['stage1']
    provider = copy.copy(provider)
    temperature_before = getattr(provider,'temperature',None)
    try:
        for item in items(project,case):
            row = dict(item=item,prompt=prompt(item))
            measured = {}
            provider.temperature = item['temperature']
            def tracked(text, *, max_output):
                result = provider(text,max_output=max_output); measured.update(result); return result
            try:
                row['raw_answer'] = guard.call(tracked,row['prompt'],tokenizer=tokenizer,max_output=project.config['qa'].get('max_output_tokens',4096),prompt_overhead=cfg['prompt_overhead_tokens'],truncate=False)
            except (BudgetExceeded,EnvError) as exc:
                row.update({k:v for k,v in measured.items() if k != 'text'})
                row.update(raw_answer=measured.get('text'),outcome='budget_stop' if isinstance(exc,BudgetExceeded) else 'env_error',error=str(exc))
                report['records'].append(row)
                raise
            row.update({k:v for k,v in measured.items() if k != 'text'})
            row['usage_tokens'] = measured['usage_tokens']
            try:
                answer = parse(row['raw_answer'],item['expected'])
                row['outcome'] = 'pass' if answer==item['expected'] else 'model_wrong'
            except (ValueError,TypeError) as exc:
                row['outcome']='parse_error'
                row['parse_error_reason']=str(exc)
            report['records'].append(row)
            save(output,report)
        report.update(summarize(project,case,report['records']))
        return report
    finally:
        provider.temperature = temperature_before
        report['budget_accounted_tokens'] = guard.spent
        save(output,report)
        if persist_gate_evidence:
            save(project.case_dir(case)/'stage2_qa.json',report)


@scoped(2)
def review(project, *, reviewer=None, early=False):
    project.assert_inputs()
    files = {}
    for case in project.compiled:
        for path in project.compiled_dir(case).rglob('*'):
            if path.is_file(): files[f'compiled/{case}/'+str(path.relative_to(project.compiled_dir(case)))] = path
        if not early:
            files[f'current/{case}/qa.json'] = project.case_dir(case)/'stage2_qa.json'
        source = project.out/('early_review_inputs' if early else 'stage2_inputs')/case
        source.mkdir(parents=True,exist_ok=True)
        for name in ('slot','domain','issue','recipe','config'):
            value = config_for(project.config, 2) if name == 'config' else dict(project.inputs[case][name])
            value.pop('_kernel_path',None)
            save(source/(name+'.json'),value)
            files[f'inputs/{case}/{name}.json'] = source/(name+'.json')
        files[f'inputs/{case}/kernel.py'] = Path(project.inputs[case]['slot']['_kernel_path'])
    for rel in project.files: files['repo_base/'+rel] = project.repo/rel
    files['project.yaml'] = project.path
    files['harness/v2_qa.py'] = Path(__file__)
    files['harness/stage1_design_review.py'] = Path(design.__file__)
    for name in ('SPEC.md', 'DESIGN_V2.md', 'harness/V2_NOTES.md'):
        files['standards/'+name] = design.ROOT/name
    for name,path in files.items():
        if path.is_symlink() or any(p.startswith('.env') for p in path.parts) or path.suffix in ('.key','.pem','.p12') or path.name in ('auth.json','credentials.json'):
            raise ValueError('unexpected private file: '+name)
    if hasattr(project, 'bindings'):
        stamp = project.out/'stage2_binding.json'
        save(stamp, project.bindings[2])
        files['binding/stage2.json'] = stamp
    binding = {name:design.file_hash(path) for name,path in files.items()}
    base = project.out/('early_reviews' if early else 'stage2_reviews')/digest(binding)
    bundle, attempt = base/'bundle', base/'attempt'
    qa = {c:dict(qa_gate=dict(passed=True)) for c in project.compiled} if early else {c:replay(project,c,json.loads(files[f'current/{c}/qa.json'].read_text())) for c in project.compiled}
    if (base/'decision.json').exists():
        result = json.loads((base/'decision.json').read_text())
        opinions = json.loads((attempt/'report.json').read_text())
        paths = json.loads((bundle/'manifest.json').read_text())
    else:
        attempt.mkdir(parents=True,exist_ok=True)
        for name,src in files.items():
            dest=bundle/name; dest.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(src,dest)
        paths = {name:design.file_hash(bundle/name) for name in files}
        save(bundle/'manifest.json',paths)
        text = design.INSTRUCTIONS + '\n本项目为 V2 Stage 2。compiled 含 timeline/skeleton/contexts/instances/wrong_paths；QA 为 validation 批次、配置重复数和全部情境。按 standards 中的 SPEC.md、DESIGN_V2.md 和 harness/V2_NOTES.md 审查，不要求未执行的 Docker 或历史生成结果。'
        if early:
            text = design.INSTRUCTIONS.split('先看 manifest.json')[0] + design.INSTRUCTIONS[design.INSTRUCTIONS.index('每题五项'): ] + '\n这是 Stage 1 编译后的早期审查；仅依据 compiled 和输入快照、公开底座审查同样五项。没有 QA 记录，不要求 QA 或 Docker 实测；不得因缺少这些后续证据判 unknown。列出每项全部问题。'
        opinions=(reviewer or design.invoke_cli)(bundle,attempt,text,design.schema(project.compiled, paths))
        save(attempt/'report.json',opinions)
        result=None
    statuses=design.validate_opinions(project.compiled,opinions,paths)
    project.assert_inputs()
    if paths!=binding or any(design.file_hash(bundle/name)!=h or design.file_hash(files[name])!=h for name,h in binding.items()):
        raise ValueError('V2 design review evidence changed')
    def findings(case, severity=None):
        rows = [dict(check=check, **finding)
                for check, item in opinions[case]['checks'].items()
                for finding in item['findings']]
        return rows if severity is None else [row for row in rows if row['severity'] == severity]
    expected=dict(inputs=binding,manifest=digest(paths),report=digest(opinions),cases={c:dict(
        qa=None if early else qa[c]['qa_gate']['passed'], design=statuses[c],
        passed=(early or qa[c]['qa_gate']['passed']) and statuses[c]=='pass',
        findings=findings(c), blocking_findings=findings(c, 'blocking'),
        advisory_findings=findings(c, 'advisory')) for c in qa})
    if result is not None and result!=expected: raise ValueError('V2 cached review changed')
    save(base/'decision.json',expected)
    if early:
        return expected
    # Keep raw QA immutable so the review binding stays stable.
    for case,row in expected['cases'].items():
        report=dict(json.loads(files[f'current/{case}/qa.json'].read_text()),codex_design_review=row['design'],
                    design_review_findings=row['findings'],
                    design_review_blocking_findings=row['blocking_findings'],
                    design_review_advisory_findings=row['advisory_findings'], passed=row['passed'])
        report['gate']=dict(passed=row['passed'],failed_checks=qa[case]['qa_gate']['failed_checks']+([] if row['design']=='pass' else ['codex_design_review']))
        save(project.case_dir(case)/'stage2_report.json',report)
        save(project.case_dir(case)/'stage2_admission.json',report)
    return expected
