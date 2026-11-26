"""Generate one chronological history; keep source labels outside of public text."""
from collections import Counter
import json

from .act_stream_builder import validate_turn
from .common import read
from .project import digest, save
from .project_coding import code_with_memory
from .run_qa_calibration import make_prompt, parse_exact
from .run_stage3 import BudgetedCalls
from .stream_vocabulary import identifiers


def expressed(calls, statement, message):
    raw = calls.call(dict(instruction='只输出 JSON 布尔值。判断发言是否准确表达所给动作及其状态，区分提议、待定、已确认和已否决。',
                          statement=statement,message=message),phase='verification',max_output=32)
    value = json.loads(raw)
    if type(value) is not bool:
        raise ValueError('invalid action assessment')
    return value


def generate(project, calls, preparations):
    public, sources, checkpoint = [], [], project.out/'acts'
    for idx, slot in enumerate(project.spec['schedule'], 1):
        case, n = slot['case_id'], slot['act_id']
        seed, recipe = project.seeds[case], project.recipes[case]
        act = recipe['acts'][str(n)]
        path = checkpoint/f'{idx:04d}.json'
        binding = digest([project.version, preparations[case], public, sources])
        if path.exists():
            cached = read(path)
            if cached['input'] != binding or cached['checksum'] != digest([cached['public'],cached['sources']]):
                raise ValueError('act checkpoint changed; start a new history run')
            public.extend(cached['public'])
            sources.extend(cached['sources'])
            continue
        start = len(public)
        def append(kind, role, text, evidence):
            seq = len(public)
            event = dict(sequence=seq, event_id=f'e{seq:06d}', kind=kind, role=role, text=text)
            public.append(event)
            sources.append(dict(event_id=event['event_id'], case_id=case, act_id=n, evidence=evidence))
        obs = act.get('observation')
        if obs:
            observed = preparations[case]['observations'][obs]
            append('tool_log','gateway',json.dumps(observed,ensure_ascii=False,sort_keys=True),[obs])
        unlocked = {}
        for seen in project.spec['schedule'][:idx]:
            unlocked[seen['case_id']] = seen['act_id']
        facts = {f['id']:f for f in seed['facts']}
        for action in act['actions']:
            speaker, fact = action['speaker'], facts[action['fact']]
            private = [f['text'] for c,last in unlocked.items() for f in project.seeds[c]['facts']
                       if f['role']==speaker and f['unlock_act']<=last]
            visible = sorted({symbol for prior in project.spec['schedule'][:idx]
                              for symbol in project.recipes[prior['case_id']]['acts'][str(prior['act_id'])].get('public_symbols',[])})
            for attempt in range(2):
                view = dict(instruction='以当前角色自然回应同事，完成所给动作，一至三句话，不输出标签。',
                            speaker=speaker, action=action['goal'], private_facts=private,
                            public_history=public, public_symbols=visible)
                if attempt:
                    view['retry'] = '请直接回应未说清的动作，保持提议或已决定的真实状态。'
                raw = calls.call(view,phase='generation')
                try:
                    validate_turn(raw, set(visible)|identifiers(private)|identifiers([e['text'] for e in public]),
                                  seed.get('banned_meta_words',[]))
                    stated = (raw.strip() and raw not in [r['text'] for r in public]
                              and expressed(calls,fact['text'],raw))
                    if obs and action.get('uses_observation'):
                        stated = stated and expressed(calls,action['uses_observation'],raw)
                except ValueError:
                    stated = False
                if stated:
                    append('dialogue',speaker,raw,[fact['id']])
                    break
                if attempt:
                    raise ValueError(f'unresolved action: {case}/{n}/{speaker}')
                # Keep a valid clarification on the timeline; never publish a rejected claim.
                if action.get('clarification'):
                    q = action['clarification']
                    append('dialogue',q['speaker'],q['text'],[])
        bounds = seed['acts'][n-1]
        turns = sum(e['kind']=='dialogue' for e in public[start:])
        if not bounds['min_turns'] <= turns <= bounds['max_turns']:
            raise ValueError('act turn bounds exceeded')
        part, provenance = public[start:], sources[start:]
        save(path, dict(input=binding,checksum=digest([part,provenance]),public=part,sources=provenance))
    # Evaluated entities may never enter historical messages, including other cases' logs.
    for case,seed in project.seeds.items():
        items_key = project.recipes[case]['pairing']['items_key']
        for profile in ('A_static','B_irrelevant','C_changed'):
            values = seed['external_profiles'][profile]['default'][items_key]
            ids = {str(item[k]) for item in values for k in seed['entity_partition']['id_fields'] if k in item}
            if any(i in r['text'] for i in ids for r in public):
                raise ValueError('evaluation entity in shared history')
    save(project.out/'public_stream.jsonl',public,lines=True)
    save(project.out/'sources.json',sources)
    return public, sources


def question(seed, ctx, memory, calls):
    payload = json.loads(make_prompt(seed,'B0',ctx))
    payload['team_record'] = memory
    raw = calls.call(payload,phase='verification')
    schema = seed['qa']['output_schema']
    try:
        got = parse_exact(raw,schema)
        expected = parse_exact(json.dumps(seed['qa']['expected'][ctx]),schema)
        outcome = 'pass' if got==expected else 'model_wrong'
    except (ValueError,TypeError):
        outcome = 'parse_error'
    return dict(raw_answer=raw,outcome=outcome)


def verify_case(project, case, public, sources, calls, provider, tokenizer, guard,
                *, coding=code_with_memory):
    own = {s['event_id'] for s in sources if s['case_id']==case}
    groups = {'full':public, 'own':[r for r in public if r['event_id'] in own],
              'others':[r for r in public if r['event_id'] not in own]}
    for person in sorted({r['role'] for r in public if r['kind']=='dialogue'}):
        groups['person/'+person] = [r for r in public if r['kind']=='dialogue' and r['role']==person]
        groups['with_logs/'+person] = [r for r in public if r['role']==person or r['kind']!='dialogue']
    report = dict(records=[],groups={},passed=False,history_hash=digest(public),sources_hash=digest(sources),
                  repositories_hash=digest(read(project.out/'repo_versions.json')))
    out = project.case_dir(case)/'verification.json'
    try:
        for group, rows in groups.items():
            report['groups'][group] = {}
            for ctx in 'ABC':
                counts = Counter()
                for repeat in range(1,4):
                    row = question(project.seeds[case],ctx,rows,calls)
                    counts[row['outcome']] += 1
                    report['records'].append(dict(group=group,context=ctx,repeat=repeat,**row))
                # Malformed guesses cannot certify that the restricted view was insufficient.
                passed = (counts['pass']>=2 if group in ('full','own')
                          else counts['pass']+counts['parse_error']<=1)
                report['groups'][group][ctx] = dict(counts=dict(counts),denominator=3,passed=passed)
        passed = all(cell['passed'] for table in report['groups'].values() for cell in table.values())
        spot = project.spec['coding_spotcheck']
        if spot['case_id']==case:
            result = coding(project, case, spot['context'], json.dumps(public,ensure_ascii=False),
                            provider,tokenizer,guard,project.case_dir(case)/'spotcheck')
            report['coding'] = result['outcome']
            passed &= result['outcome']=='pass'
        report['passed'] = passed
        return report
    finally:
        save(out, report)

