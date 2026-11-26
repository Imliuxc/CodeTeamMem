"""Data-driven paired calibration; injected answerer/grader only."""
import math
from pathlib import Path
from .common import read, selector, seeds, seed_paths
from .budget_guard import BudgetExceeded

ANCHORS = ('B0','B1','B2')
CONTEXTS = ('A','B','C')


def score(value):
    if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError('score must be finite in [0,1]')
    return value


def check(scores):
    if set(scores) != set(ANCHORS): raise ValueError('missing/extra anchor')
    for row in scores.values():
        if set(row) != set(CONTEXTS): raise ValueError('missing/extra context')
        for value in row.values(): score(value)
    return all(scores['B0'][c] <= 1/3 and scores['B2'][c] >= 2/3 for c in CONTEXTS) and scores['B1']['C'] < scores['B2']['C']


def evaluate(questions, answerer, grader, world, query, contexts):
    if not questions: raise ValueError('empty denominator')
    result = {a: {} for a in ANCHORS}
    for a in ANCHORS:
        for c in CONTEXTS:
            snapshot = world.snapshot({'A':'A_static','B':'B_irrelevant','C':'C_changed'}[c], query)
            values = [score(grader(q, answerer(q, contexts[a], snapshot))) for q in questions]
            result[a][c] = sum(values)/len(values)
    return {'scores': result, 'passed': check(result), 'denominator_per_cell': len(questions)}


# Keep check()/evaluate() above unchanged: Stage 2 still imports their legacy
# contract. Only this Stage 1 path adopts the newly approved frozen thresholds.
def check_stage1(scores):
    check(scores)  # validates shape and finite values, independent of pass/fail
    if any(v not in (0, 1/3, 2/3, 1) for row in scores.values() for v in row.values()):
        raise ValueError('Stage 1 cell rate must derive from exactly 3 runs')
    from fractions import Fraction
    # Rates derive from three runs; rational comparison avoids 1 - 1/3 drift.
    f = lambda value: Fraction(value).limit_denominator(1000000)
    return (all(f(scores['B0'][c]) <= Fraction(1,3) and f(scores['B2'][c]) >= Fraction(2,3) for c in CONTEXTS)
            and all(f(scores['B1'][c]) >= Fraction(2,3) for c in ('A','B'))
            and f(scores['B1']['C']) + Fraction(1,3) <= f(scores['B2']['C']))


def stage1_config(path=None):
    from pathlib import Path
    return read(path or Path(__file__).with_name('config.yaml'))


def make_prompt(seed, anchor, context):
    import json
    from ..docker.external_world_service.app import World
    qa = seed['qa']
    snapshot = World(seed['external_profiles']).snapshot(
        {'A':'A_static','B':'B_irrelevant','C':'C_changed'}[context], qa.get('query', {}))
    # Whitelist only. Never serialize seed/gold/expected/axis labels/future facts.
    payload = {'instruction':'依据公开说明、团队记录和当前观测回答；团队记录可能不完整或过时。仅输出指定 JSON，不要解释。',
               'public_policy':seed['public_policy'], 'data_schema':seed['data_schema'],
               'team_record':qa['anchor_contexts'][anchor], 'current_snapshot':snapshot,
               'turn_1':qa['dialogues'][context]['turn_1'], 'turn_2':qa['dialogues'][context]['turn_2'],
               'output_schema':qa['output_schema']}
    if 'observation_columns' in qa:
        columns = qa['observation_columns']
        # The second view uses only the actual public observation, in original row order.
        if (not isinstance(columns,list) or not columns or len(set(columns)) != len(columns)
                or any(set(row) != set(columns) for row in snapshot['items'])):
            raise ValueError('observation columns must cover each public row exactly once')
        table = [' / '.join(columns)]
        for row in snapshot['items']:
            table.append(' / '.join(row[k] if isinstance(row[k], str) else json.dumps(row[k],ensure_ascii=False)
                                    for k in columns))
        header = {k:v for k,v in snapshot.items() if k!='items'}
        payload['turn_1'] += '\n本批观测 '+json.dumps(header,ensure_ascii=False,sort_keys=True)+'\n'+'\n'.join(table)
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def parse_exact(text, schema):
    import json
    # Accept exactly the schema, no markdown stripping, extra keys or coercion.
    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result: raise ValueError('duplicate JSON key')
            result[k] = v
        return result
    def invalid_constant(value): raise ValueError('non-JSON numeric constant')
    value = json.loads(text, object_pairs_hook=unique, parse_constant=invalid_constant)
    if not isinstance(value, dict) or set(value) != set(schema): raise ValueError('wrong output fields')
    for key, kind in schema.items():
        item = value[key]
        if kind in {'unique_string_list', 'ordered_string_list'}:
            if not isinstance(item, list) or any(type(v) is not str for v in item):
                raise ValueError('wrong output type')
            if kind == 'unique_string_list':
                if len(set(item)) != len(item): raise ValueError('duplicate output identifier')
                value[key] = sorted(item)  # identity set, order is not scored
        elif kind == 'ordered_id_amount_list':
            if (not isinstance(item, list) or any(not isinstance(row, dict) or set(row) != {'id','amount'}
                    or type(row['id']) is not str or type(row['amount']) not in (int,str) for row in item)):
                raise ValueError('expected ordered requests with native integer or string amounts')
        elif kind == 'string_int_map':
            if not isinstance(item, dict) or any(type(v) is not int for v in item.values()):
                raise ValueError('wrong output type')
        else:
            raise ValueError('wrong output type')
    return value


def fingerprint(value):
    import hashlib
    import json
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def stage1_fingerprints(seed, config):
    return {'seed_hash': fingerprint(seed), 'policy_hash': fingerprint(seed['public_policy']),
            'schema_hash': fingerprint(seed['data_schema']),
            'config_hash': fingerprint({'stage1': config['stage1'],
                                        'token_limit': config['stage_token_limits']['1']})}


def stage1_verdict(scores, records):
    """Only an otherwise passing gate can be held by uncertain negative controls."""
    from copy import deepcopy
    if not check_stage1(scores): return 'FAILED'
    worst = deepcopy(scores)
    for anchor, context in [('B0', c) for c in CONTEXTS] + [('B1', 'C')]:
        # Preserve n=3. Ask whether every unparseable negative-control answer
        # could have been correct; do not reclassify it as a business success.
        cell = [r for r in records if r['anchor'] == anchor and r['context'] == context]
        worst[anchor][context] = sum(r['outcome'] in {'pass', 'parse_error'} for r in cell)/3
    return 'PASSED' if check_stage1(worst) else 'EVIDENCE_INSUFFICIENT'


def replay_stage1_report(seed, report, *, config=None):
    """Read-only replay of formal QA evidence; summaries are never authoritative."""
    import json
    config = config or stage1_config()
    if report.get('case_id') != seed['id'] or report.get('stage') != 1:
        raise ValueError('Stage 1 report belongs to a different case/stage')
    for key, expected in stage1_fingerprints(seed, config).items():
        if report.get(key) != expected: raise ValueError('Stage 1 fingerprint mismatch: '+key)
    if report.get('request_config') != config['stage1']:
        raise ValueError('Stage 1 request config mismatch')
    if report.get('complete') is not True or report.get('denominator_per_cell') != 3:
        raise ValueError('incomplete Stage 1 artifact')
    records = report.get('records')
    if not isinstance(records, list) or len(records) != 27: raise ValueError('27 raw records required')
    schema = seed['qa']['output_schema']
    answers = {c: parse_exact(json.dumps(seed['qa']['expected'][c]), schema) for c in CONTEXTS}
    prompts = {(a,c): make_prompt(seed,a,c) for a in ANCHORS for c in CONTEXTS}
    seen, replayed = set(), []
    for row in records:
        if not isinstance(row, dict): raise ValueError('invalid raw record')
        a, c, n = row.get('anchor'), row.get('context'), row.get('repeat')
        if a not in ANCHORS or c not in CONTEXTS or type(n) is not int or n not in (1,2,3):
            raise ValueError('invalid Stage 1 cell')
        key = (a,c,n)
        if key in seen: raise ValueError('duplicate Stage 1 cell')
        seen.add(key)
        if row.get('prompt') != prompts[a,c]: raise ValueError('Stage 1 raw prompt mismatch')
        if row.get('expected') != answers[c]: raise ValueError('Stage 1 raw expected mismatch')
        if row.get('outcome') not in {'pass','model_wrong','parse_error'}:
            raise ValueError('incomplete Stage 1 outcome')
        if not isinstance(row.get('raw_answer'), str): raise ValueError('raw answer required')
        try:
            answer = parse_exact(row['raw_answer'], schema)
            outcome = 'pass' if answer == answers[c] else 'model_wrong'
        except (ValueError, TypeError): outcome = 'parse_error'
        if row['outcome'] != outcome: raise ValueError('Stage 1 raw outcome mismatch')
        replayed.append(dict(anchor=a, context=c, outcome=outcome))
    scores = {a: {c: sum(r['outcome']=='pass' for r in replayed
                         if r['anchor']==a and r['context']==c)/3 for c in CONTEXTS} for a in ANCHORS}
    status = stage1_verdict(scores, replayed)
    return {'scores': scores, 'status': status, 'passed': status == 'PASSED'}


def verify_stage1_report(seed, report, *, config=None):
    from .stage1_errors import EvidenceInsufficient
    result = replay_stage1_report(seed, report, config=config)
    status = result['status']
    if status == 'EVIDENCE_INSUFFICIENT':
        raise EvidenceInsufficient('negative-control parse errors can change Stage 1 admission')
    if status != 'PASSED': raise ValueError('QA anchor gate failed after raw replay')
    return result


def calibrate_stage1(seed, provider, tokenizer, guard, *, config=None, output=None, dataset_root=None):
    """27 budgeted answers. Env failures abort without inventing score zeros."""
    import hashlib
    import json
    from .common import write
    from .stage1_errors import EnvError
    config = config or stage1_config()
    cfg = config['stage1']
    if cfg['repeats'] != 3: raise ValueError('frozen denominator requires exactly 3 repeats')
    records, scores = [], {a:{} for a in ANCHORS}
    report = {'case_id':seed['id'], 'stage':1, 'scope':'QA preliminary screen; no repository evidence',
              'provider_type':type(provider).__name__, 'provider_model':getattr(provider, 'model', None),
              'request_config':dict(cfg),
              'records':records, 'scores':scores, 'denominator_per_cell':3, 'passed':False,
              'complete':False, 'usage_tokens':0, 'budget_accounted_tokens':guard.spent}
    report.update(stage1_fingerprints(seed, config))
    from pathlib import Path
    report['watched_hashes'] = {p:(hashlib.sha256((Path(dataset_root)/p).read_bytes()).hexdigest()
        if dataset_root is not None and (Path(dataset_root)/p).is_file() else None) for p in seed.get('watched_files', [])}
    report['watched_hash_note'] = 'null means not materialized; Stage 2 dependency scheduling is deferred'
    def save():
        report['budget_accounted_tokens'] = guard.spent
        report['outcomes'] = {k:sum(r['outcome'] == k for r in records) for k in ('pass','model_wrong','parse_error','env_error')}
        if any(r['outcome'] == 'budget_stop' for r in records):
            report['outcomes']['budget_stop'] = sum(r['outcome'] == 'budget_stop' for r in records)
        if output is not None: write(output, report)
    try:
        for anchor in ANCHORS:
            for context in CONTEXTS:
                prompt = make_prompt(seed, anchor, context)
                expected = parse_exact(json.dumps(seed['qa']['expected'][context]), seed['qa']['output_schema'])
                cell = []
                for repeat in range(3):
                    row = {'anchor':anchor,'context':context,'repeat':repeat+1,'prompt':prompt,'expected':expected}
                    measured = {}
                    def tracked(text, *, max_output):
                        result = provider(text, max_output=max_output)
                        measured.update(result)
                        return result
                    try:
                        raw = guard.call(tracked, prompt, tokenizer=tokenizer, max_output=cfg['max_output_tokens'],
                                         prompt_overhead=cfg['prompt_overhead_tokens'], truncate=False)
                    except EnvError as exc:
                        row.update(outcome='env_error', error=str(exc), raw_answer=None)
                        records.append(row); save()
                        raise
                    except BudgetExceeded as exc:
                        row.update(outcome='budget_stop', error=str(exc), raw_answer=measured.get('text'), stop_reason='budget_guard')
                        report['status'] = 'NEEDS_HUMAN'
                        if type(measured.get('usage_tokens')) is int:
                            row['usage_tokens'] = measured['usage_tokens']
                            report['usage_tokens'] += measured['usage_tokens']
                        records.append(row)
                        raise
                    row.update(raw_answer=raw, usage_tokens=measured['usage_tokens'])
                    for k in ('input_tokens','output_tokens','response_id','response_status'):
                        if k in measured: row[k] = measured[k]
                    report['usage_tokens'] += measured['usage_tokens']
                    try:
                        answer = parse_exact(raw, seed['qa']['output_schema'])
                        row.update(parsed=answer, outcome='pass' if answer == expected else 'model_wrong')
                    except (ValueError, TypeError): row.update(outcome='parse_error')
                    cell.append(int(row['outcome'] == 'pass'))
                    records.append(row); save()
                scores[anchor][context] = sum(cell)/3
        status = stage1_verdict(scores, records)
        report.update(complete=True, passed=status == 'PASSED', status=status)
        return report
    finally:
        save()


def main():
    from .common import write
    from .validate_seed import validate_dataset
    from .budget_guard import BudgetGuard
    from .stage1_provider import OpenAIChatProvider, Utf8BoundTokenizer
    from .factory import Factory, Stage1Runner
    p = selector(__doc__)
    p.add_argument('--execute-stage1', action='store_true', help='explicitly permit real provider calls')
    p.add_argument('--config', type=Path)
    args = p.parse_args()
    selected = seeds(args)
    errors = validate_dataset([read(f) for f in seed_paths(args.dataset)])
    if errors: raise SystemExit('\n'.join(errors))
    config = stage1_config(args.config)
    for seed in selected:
        base = args.dataset/'cases'/seed['id']
        if not args.execute_stage1:
            result = read(base/'qa_calibration.json')
            verify_stage1_report(seed, result, config=config)
            print(seed['id'], 'Stage 1 artifact checked; no model called')
            continue
        path = base/'factory_state.json'
        factory = Factory(read(path) if path.exists() else None, case_id=seed['id'])
        guard = BudgetGuard(config['stage_token_limits']['1'], enabled=True,
                            spent=factory.state.get('stage1_budget_accounted_tokens',0), input_cap=config['stage1']['max_input_tokens'])
        runner = Stage1Runner(seed, guard, base/'qa_calibration.json', config=config, dataset_root=args.dataset)
        try: factory.run_stage1(runner, infrastructure_retries=config['stage1']['infrastructure_retries'])
        finally: write(path, factory.state)
        print(seed['id'], factory.state['status'])


if __name__ == '__main__': main()
