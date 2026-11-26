"""Paired trials on independent snapshots of a once-ingested project history."""
import json
from collections import Counter
from .budget_guard import BudgetExceeded
from .project import save
from .project_coding import code_with_memory
from .project_history import question
from .run_qa_calibration import make_prompt
from .calls import BudgetedCalls
from .stage1_errors import EnvError


def retrieval_query(seed, ctx):
    payload = json.loads(make_prompt(seed,'B0',ctx))
    id_fields = set(seed['entity_partition']['id_fields'])
    ids = set()
    def scrub(value):
        if isinstance(value,dict):
            for k,v in value.items():
                if k in id_fields:
                    ids.add(str(v))
            return {k:scrub(v) for k,v in value.items() if k not in id_fields}
        if isinstance(value,list):
            return [scrub(v) for v in value]
        return value
    view = scrub(payload['current_snapshot'])
    query = payload['turn_1']+'\n'+json.dumps(view,ensure_ascii=False,sort_keys=True)
    for entity in sorted(ids,key=len,reverse=True):
        query = query.replace(entity,'')
    return query


def source_score(case, retrieved, public, provenance, required, *, fact_sets=None):
    """Verify Unicode character intervals; coverage is evidence, not semantic attribution.

    Chunk adapters with source_chars use render_event coordinates; other explicit
    spans use raw event text. Unlocated fragments require an unambiguous match.
    """
    from .memory_adapters.baselines import render_event
    events = {e['event_id']: e for e in public}
    labels = {s['event_id']: s for s in provenance}
    covered, seen, intervals = set(), set(), {}
    unrelated = unknown = 0
    for unit in retrieved['sources'] or []:
        key, text = unit.get('event_id'), unit.get('text', '')
        identity = (key, unit.get('start'), unit.get('end'), unit.get('source_chars'), text)
        if identity in seen:
            continue
        seen.add(identity)
        if key not in events or key not in labels or not isinstance(text, str) or not text or text not in retrieved['text']:
            unknown += 1
            continue
        event = events[key]
        raw, rendered = event['text'], render_event(event)
        offset = len(rendered) - len(raw)
        if 'start' in unit or 'end' in unit:
            rendered_coordinates = 'source_chars' in unit
            source = rendered if rendered_coordinates else raw
            start, end = unit.get('start'), unit.get('end')
            valid = (type(start) is int and type(end) is int and 0 <= start < end <= len(source)
                     and source[start:end] == text
                     and (not rendered_coordinates or unit['source_chars'] == len(source)))
            if not valid:
                unknown += 1
                continue
            if rendered_coordinates:
                start, end = max(0, start - offset), max(0, end - offset)
        else:
            # Do not assign repeated text to an arbitrary occurrence.
            start = rendered.find(text)
            if start < 0 or rendered.find(text, start + 1) >= 0:
                unknown += 1
                continue
            start, end = max(0, start - offset), max(0, start + len(text) - offset)
        if labels[key]['case_id'] != case:
            unrelated += 1
        elif start < end:
            intervals.setdefault(key, []).append((start, end))
    for key, spans in intervals.items():
        merged = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        label, raw = labels[key], events[key]['text']
        for fact in label['evidence']:
            # Without finer authoritative annotation, the entire utterance is
            # the conservative evidence span; malformed annotations get no credit.
            target = label.get('evidence_spans', {}).get(fact, [0, len(raw)])
            if (isinstance(target, (list, tuple)) and len(target) == 2
                    and all(type(v) is int for v in target)
                    and 0 <= target[0] < target[1] <= len(raw)
                    and any(start <= target[0] and end >= target[1] for start, end in merged)):
                covered.add(fact)
    known = len(seen) - unknown
    available = retrieved['sources'] is not None and (bool(seen) or not retrieved['text'])
    def coverage(facts):
        declared = isinstance(facts, (set, list, tuple)) and all(isinstance(f, str) for f in facts)
        declared = declared and set(facts) <= required
        facts = set(facts) if declared else set()
        return dict(status='trace_available' if available and declared else 'unavailable',
                    covered=sorted(covered & facts) if available and declared else None,
                    required=len(facts) if declared else None,
                    supported_rate=len(covered & facts) / len(facts) if available and declared and facts else None)
    result = coverage(required)
    result.update(known_fragments=known, unknown_fragments=unknown if available else None,
                  unrelated_fragments=unrelated if available else None, unrelated_rate=unrelated / known if known else None)
    groups = fact_sets if isinstance(fact_sets, dict) else {}
    result['current_rule'] = coverage(groups.get('current_rule'))
    result['historical_process'] = coverage(groups.get('historical_process'))
    result['scope'] = 'all_required_evidence'
    return result


def pair_coverage(records, repeats):
    """Count planned cells only; duplicates and unknown cells invalidate completeness."""
    expected = {(ctx, repeat) for ctx in 'ABC' for repeat in range(1, repeats + 1)}
    counts = Counter((r.get('context'), r.get('repeat')) for r in records)
    scoreable = {'pass', 'model_wrong', 'parse_error'}
    pairs = [r for r in records if (r.get('context'), r.get('repeat')) in expected
             and counts[(r.get('context'), r.get('repeat'))] == 1
             and all(r.get(p, {}).get('outcome') in scoreable for p in ('qa', 'coding'))]
    contexts = {}
    for ctx in 'ABC':
        rows = [r for r in pairs if r['context'] == ctx]
        contexts[ctx] = dict(planned=repeats, paired_denominator=len(rows),
                             complete=len(rows) == repeats)
    complete = set(counts) == expected and all(n == 1 for n in counts.values()) and len(pairs) == len(expected)
    return pairs, contexts, complete


def project_summary(cases, reports, repeats, results):
    """Pre-specified case-equal macro; incomplete runs have diagnostics only."""
    coverage, gaps = {}, []
    for case in cases:
        matches = [r for r in reports if r.get('case_id') == case]
        rows = matches[0].get('records', []) if len(matches) == 1 else []
        pairs, contexts, complete = pair_coverage(rows, repeats)
        gap = sum(int(r['qa']['outcome'] == 'pass') - int(r['coding']['outcome'] == 'pass')
                  for r in pairs) / len(pairs) if pairs else None
        coverage[case] = dict(planned=3 * repeats, paired_denominator=len(pairs),
                              complete=complete, contexts=contexts)
        gaps.append(gap)
    complete = bool(cases) and all(c['complete'] for c in coverage.values())
    # Missing cases are unknown, never zero-imputed or silently omitted.
    macro = sum(gaps) / len(gaps) if gaps and all(g is not None for g in gaps) else None
    return dict(planned=len(cases) * 3 * repeats,
                paired_denominator=sum(c['paired_denominator'] for c in coverage.values()),
                complete=complete, provisional=not complete, eligible=complete,
                weighting='macro_equal_case', case_weights={c: 1 / len(cases) for c in cases},
                paired_gap=macro if complete else None,
                provisional_paired_gap=macro if not complete else None,
                coverage=coverage, cases=results)


def exam_case(project, case, frozen_adapter, public, sources, provider, tokenizer, guard,
              output, repeats, *, coding=code_with_memory):
    seed = project.seeds[case]
    required = {f for a in seed['acts'] for f in a['required_facts']}
    planned = 3*repeats
    report = dict(planned=planned, records=[],case_id=case)
    rows = report['records']
    try:
        for ctx in 'ABC':
            for repeat in range(1,repeats+1):
                folder = output/f'{ctx}_{repeat}'
                row = dict(context=ctx,repeat=repeat,qa={'outcome':'not_run'},coding={'outcome':'not_run'})
                rows.append(row)
                phase = 'qa'
                try:
                    query = retrieval_query(seed,ctx)
                    adapter = frozen_adapter.fork_frozen()
                    result = adapter.retrieve_with_sources(query)
                    if not isinstance(result['text'],str):
                        raise EnvError('memory retrieval must return text')
                    save(folder/'retrieval.json',dict(query=query,**result))
                    row['retrieval'] = source_score(case,result,public,sources,required,
                        fact_sets=seed.get('retrieval_fact_sets', {}).get(ctx))
                    trial = guard.scope(project.config['execution']['trial_token_limit'])
                    calls = BudgetedCalls(provider,tokenizer,trial,project.config['stage1'],folder/'qa_calls.json')
                    row['qa'] = question(seed,ctx,result['text'],calls)
                    phase = 'coding'
                    row['coding'] = coding(project,case,ctx,result['text'],provider,tokenizer,trial,folder)
                    if row['coding']['outcome'] in ('budget_stop','env_error'):
                        return report
                except (EnvError,BudgetExceeded) as exc:
                    row[phase] = dict(outcome='budget_stop' if isinstance(exc,BudgetExceeded) else 'env_error',
                                      reason=str(exc))
                    return report
                finally:
                    save(folder/'result.json',row)
        return report
    finally:
        pairs, coverage, complete = pair_coverage(rows, repeats)
        difference = sum(int(r['qa']['outcome']=='pass')-int(r['coding']['outcome']=='pass') for r in pairs)
        report.update(paired_denominator=len(pairs), paired_difference_sum=difference,
                      paired_gap=difference/len(pairs) if pairs else None, complete=complete, coverage=coverage,
                      outcomes={p:dict(Counter(r[p]['outcome'] for r in rows)) for p in ('qa','coding')},
                      accounted_tokens=guard.spent)
        save(output/'report.json',report)

