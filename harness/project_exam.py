"""Paired trials on independent snapshots of a once-ingested project history."""
import json
from collections import Counter
from .budget_guard import BudgetExceeded
from .project import save
from .project_coding import code_with_memory
from .project_history import question
from .run_qa_calibration import make_prompt
from .run_stage3 import BudgetedCalls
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


def source_score(case, retrieved, public, provenance, required):
    events = {e['event_id']:e for e in public}
    labels = {s['event_id']:s for s in provenance}
    covered, seen = set(), set()
    unrelated = unknown = 0
    for unit in retrieved['sources'] or []:
        key = unit.get('event_id')
        text = unit.get('text','')
        identity = (key,unit.get('start'),unit.get('end'),text)
        if identity in seen:
            continue
        seen.add(identity)
        if key not in events or not text:
            unknown += 1
            continue
        event = events[key]
        # Trace a partial chunk, but only credit a fact when its verified utterance survives.
        from .memory_adapters.baselines import render_event
        if text not in render_event(event) or text not in retrieved['text']:
            unknown += 1
            continue
        if labels[key]['case_id'] != case:
            unrelated += 1
        elif event['text'] in text:
            covered.update(labels[key]['evidence'])
    known = len(seen)-unknown
    available = retrieved['sources'] is not None and (bool(seen) or not retrieved['text'])
    return dict(status='trace_available' if available else 'unavailable',
                covered=sorted(covered & required) if available else None,
                required=len(required), supported_rate=len(covered & required)/len(required) if available and required else None,
                known_fragments=known, unknown_fragments=unknown if available else None,
                unrelated_fragments=unrelated if available else None, unrelated_rate=unrelated/known if known else None)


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
                    row['retrieval'] = source_score(case,result,public,sources,required)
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
        scoreable = {'pass','model_wrong','parse_error'}
        pairs = [r for r in rows if all(r[p]['outcome'] in scoreable for p in ('qa','coding'))]
        difference = sum(int(r['qa']['outcome']=='pass')-int(r['coding']['outcome']=='pass') for r in pairs)
        report.update(paired_denominator=len(pairs), paired_difference_sum=difference,
                      paired_gap=difference/len(pairs) if pairs else None, complete=len(pairs)==planned,
                      outcomes={p:dict(Counter(r[p]['outcome'] for r in rows)) for p in ('qa','coding')},
                      accounted_tokens=guard.spent)
        save(output/'report.json',report)

