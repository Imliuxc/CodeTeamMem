from .stage_binding import scoped
"""V2 formal paired measurement. Controller-side labels never reach memory adapters."""
from collections import Counter
from copy import deepcopy, copy
import json
import math
from pathlib import Path
import random

from .budget_guard import BudgetExceeded
from .common import read
from .project import save, name_id
from .stage1_errors import EnvError
from .memory_adapters.baselines import LongContextConcatAdapter, NaiveChunkRAGAdapter
from . import v2_coding as coding, v2_qa as qa

CONDITIONS = ('qa_direct', 'coding_hinted', 'coding_natural')
BUSINESS = {'pass', 'model_wrong', 'parse_error'}


def required_events(data, context):
    points = data['contexts'][context]['tested_points']
    return {mp: {e['event_id'] for e in data['skeleton']
                 if e['source'] == data['timeline']['memory_points'][mp]['set_by']
                 and e['purpose'] in ('premise', 'evidence', 'propose', 'approve')}
            for mp in points}


def attribute(row):
    """Ordered diagnostic classification; missing provenance is not proof of a miss."""
    conditions = [row.get(k, {}) for k in CONDITIONS if not (row['regime']=='oracle_rule' and k=='coding_hinted')]
    if any(c.get('outcome') not in BUSINESS for c in conditions) or row.get('oracle_rule_coding_ok') is None:
        return 'excluded'
    if not row['oracle_rule_coding_ok']: return 'coding_ability'
    q = row['qa_direct']['outcome']=='pass'
    h = row.get('coding_hinted', row['coding_natural']).get('outcome')=='pass'
    n = row['coding_natural']['outcome']=='pass'
    if not q and (h or n): return 'inconsistent'
    if q and not h and n: return 'inconsistent'
    if not q:
        support = list(row['retrieval_support'].values())
        if any(v is False for v in support): return 'retrieval_miss'
        if support and all(v is True for v in support): return 'comprehension'
        return 'inconsistent'
    if not h: return 'grounding'
    if not n: return 'trigger'
    return 'success'


def source_ids(result, public):
    """Retain seq identity; chunk provenance alone does not prove complete event coverage."""
    raw = result.get('sources')
    if raw is None: return None, set()
    if not isinstance(raw,list): raise EnvError('retrieval sources must be a list or null')
    known = {e['seq']:e for e in public}
    seqs, covered = set(), set()
    from .memory_adapters.baselines import render_event
    intervals = {}
    for s in raw:
        seq = s if type(s) is int else s.get('seq') if isinstance(s,dict) else None
        if seq not in known: continue
        seqs.add(seq)
        event = known[seq]
        if type(s) is int:
            if event['text'] in result['text']: covered.add(seq)
        elif isinstance(s.get('text'),str) and s['text'] in result['text']:
            if 'start' not in s:
                if s['text']==event['text']: covered.add(seq)
            else:
                rendered = render_event(event)
                start,end = s.get('start'),s.get('end')
                if type(start) is int and type(end) is int and 0<=start<end<=len(rendered) and rendered[start:end]==s['text'] and s.get('source_chars')==len(rendered):
                    intervals.setdefault(seq,[]).append((start,end))
    for seq,spans in intervals.items():
        end=0
        for a,b in sorted(spans):
            if a>end: break
            end=max(end,b)
        if end==len(render_event(known[seq])): covered.add(seq)
    return sorted(seqs), covered


def qa_trial(project,case,context,memory,provider,tokenizer,guard):
    data,inputs=project.compiled[case],project.inputs[case]
    rows=[r for r in data['instances'] if r['set']=='qa' and r['context']==context]
    if not rows: raise ValueError('missing formal QA instances')
    expected={r['id']:r['expected'] for r in rows}
    item=dict(context=context,memory_text=memory,entity_fields=inputs['domain']['entity_fields'],
        public_policy=inputs['domain']['public_policy']+'\n'+data['contexts'][context].get('public_text_added',''),
        snapshot=dict(world=data['contexts'][context]['world'],items=[r['order'] for r in rows]),
        question='逐笔给出应向用户收回的运费（分）',output_schema={'result':'string_int_map'},
        _reasoning_char_limit=qa.reasoning_char_limit(project.config))
    prompt=qa.prompt(item)
    cfg=project.execution['stage1']
    measured={}
    def tracked(text, *, max_output):
        result=provider(text,max_output=max_output); measured.update(result); return result
    try:
        raw=guard.call(tracked,prompt,tokenizer=tokenizer,max_output=project.config['qa'].get('max_output_tokens',4096),prompt_overhead=cfg['prompt_overhead_tokens'],truncate=False)
    except (BudgetExceeded,EnvError) as exc:
        exc.trial_evidence=dict(prompt=prompt,raw_answer=measured.get('text'),
                                **{k:v for k,v in measured.items() if k != 'text'})
        raise
    try:
        answer=qa.parse(raw,expected)
        outcome='pass' if answer==expected else 'model_wrong'
    except (ValueError,TypeError): answer={};outcome='parse_error'
    points={p:all(answer.get(r['id'])==r['expected'] for r in rows if p in r['points']) for p in sorted({p for r in rows for p in r['points']})}
    metrics=qa.diagnostics([dict(item={'expected':expected},answer=answer,outcome=outcome,points={r['id']:r['points'] for r in rows})])
    return dict(metrics=metrics,outcome=outcome,per_point=points,prompt=prompt,raw_answer=raw,usage_tokens=measured['usage_tokens'],instance_denominator=len(rows))


def coding_trial(project,case,context,memory,condition,provider,tokenizer,guard,output,sandbox_factory):
    from .coding_protocol import for_coding, session_config
    provider=for_coding(provider,project.config['coding'].get('temperature',0.7))
    data,inputs=project.compiled[case],project.inputs[case]
    task=read(project.case_dir(case)/'coding_task.json'); hidden=read(project.case_dir(case)/'hidden_tests.json')
    seed=dict(public_policy=inputs['domain']['public_policy'],data_schema=inputs['domain']['entity_fields'],qa={'anchor_contexts':{'measurement':memory}})
    instruction=dict(issue=task['issue'],coding_role=task['coding_role'],signature=task['signature'],public_text_added=data['contexts'][context].get('public_text_added',''))
    if condition=='coding_hinted': instruction['hint']=task.get('hint','请根据团队历史中的约定实现。')
    session_task=dict(instruction=instruction,writable_paths=task['writable'],hidden_tests=None,test_files={c:c for c in data['contexts']},require_base_tests=True)
    before=guard.spent
    with (sandbox_factory or coding.workspace)(project,case,context) as box:
        judge=coding.JudgeAdapter(box,task,hidden,data,inputs['slot'],context)
        result=coding.coding_session(seed,session_task,judge,provider,tokenizer,guard,session_config(project),'measurement',context,write_trace=output/'writes.jsonl')
        save(output/'candidate.json',{p:(box.repo/p).read_text() for p in task['writable']})
    judged=result.get('judge',{}).get('judge_result',{})
    return dict(result,per_point=judged.get('per_point',{p:False for p in data['contexts'][context]['tested_points']}),
                closest_wrong_path=None if result['outcome']=='pass' else judged.get('closest_wrong_path','other'),steps=result.get('turns'),tokens=guard.spent-before)


def plan(project,systems):
    return [(case,c,i,r) for case,data in project.compiled.items() for c in data['contexts']
            for i in range(project.config['qa']['repeats'])
            for r in ['oracle_rule','no_memory','full_history','oracle_evidence',*('system:'+s for s in systems)]]


def tau(x,y):
    concord=discord=tx=ty=0
    for i in range(len(x)):
        for j in range(i):
            a,b=x[i]-x[j],y[i]-y[j]
            if a*b>0: concord+=1
            elif a*b<0: discord+=1
            elif a==0 and b!=0: tx+=1
            elif b==0 and a!=0: ty+=1
    den=math.sqrt((concord+discord+tx)*(concord+discord+ty))
    return (concord-discord)/den if den else None


def summarize(project,records,systems):
    expected=plan(project,systems)
    keys=[(r['case'],r['context'],r['repeat'],r['regime']) for r in records]
    complete=(len(keys)==len(expected) and set(keys)==set(expected) and len(set(keys))==len(keys)
              and all(type(r['repeat']) is int for r in records)
              and all(all(r.get(c,{}).get('outcome') in BUSINESS for c in CONDITIONS if not (r['regime']=='oracle_rule' and c=='coding_hinted')) for r in records))
    result=dict(complete=complete,eligible=complete,planned=len(expected),observed=len(records),weighting='macro_equal_case',systems={},references={},rq1_rank_agreement={'qa_vs_coding_kendall_tau':None},outcomes=dict(Counter(r.get(c,{}).get('outcome','not_run') for r in records for c in CONDITIONS if not (r['regime']=='oracle_rule' and c=='coding_hinted'))))
    if not complete: return result
    cases=list(project.compiled)
    def mean(vals): return sum(vals)/len(vals) if vals else None
    def macro(rows,fn): return mean([mean([fn(r) for r in rows if r['case']==case]) for case in cases])
    regimes=list(dict.fromkeys(r['regime'] for r in records))
    for regime in regimes:
        rows=[r for r in records if r['regime']==regime]
        conditions=[c for c in CONDITIONS if not (regime=='oracle_rule' and c=='coding_hinted')]
        rates={c:macro(rows,lambda r:r[c]['outcome']=='pass') for c in conditions}
        shares=Counter(r['attribution'] for r in rows if r['attribution']!='excluded')
        points=sorted({p for r in rows for p in r['qa_direct']['per_point']})
        per_point={p:{label:mean([mean([r[c]['per_point'][p] for r in rows if r['case']==case and p in r[c]['per_point']]) for case in cases if any(r['case']==case and p in r[c]['per_point'] for r in rows)]) for label,c in [('qa','qa_direct'),('coding','coding_natural')]} for p in points}
        cfg=project.config['measurement']['bootstrap']; n=cfg['n_boot']
        if type(n) is not int or n<1: raise ValueError('bootstrap n_boot must be positive')
        rng=random.Random(cfg['seed']); case_rates=[mean([r['coding_natural']['outcome']=='pass' for r in rows if r['case']==case]) for case in cases]
        samples=sorted(mean(rng.choices(case_rates,k=len(cases))) for _ in range(n))
        report=dict(rates=rates,denominator=len(rows),attribution={k:v/sum(shares.values()) for k,v in sorted(shares.items())},per_point=per_point,ci95_by_case={'coding_natural':[samples[int(.025*(n-1))],samples[int(.975*(n-1))]]},bootstrap=dict(cfg))
        from .coding_protocol import submission_metrics
        report['submission_metrics']={c:{case:submission_metrics([r[c] for r in rows if r['case']==case]) for case in cases} for c in conditions if c.startswith('coding_')}
        measured=[r['qa_direct'].get('metrics') for r in rows]
        if all(measured):
            denom=sum(m['instance_denominator'] for m in measured)
            mp={}
            for m in measured:
                for p, entry in m['per_memory_point'].items():
                    target=mp.setdefault(p,dict(correct=0,denominator=0))
                    for key in ('correct','denominator'): target[key]+=entry[key]
            for entry in mp.values(): entry['accuracy']=entry['correct']/entry['denominator']
            report['qa_diagnostics']=dict(per_instance=sum(m['instance_correct'] for m in measured)/denom,instance_denominator=denom,batch_exact=sum(m['counts']['pass'] for m in measured)/len(measured),per_memory_point=mp)
        (result['systems'] if regime.startswith('system:') else result['references'])[regime.removeprefix('system:')]=report
    for report in result['systems'].values():
        report['net_gain_coding']=report['rates']['coding_natural']-result['references']['no_memory']['rates']['coding_natural']
        report['gap_to_oracle_evidence']=result['references']['oracle_evidence']['rates']['coding_natural']-report['rates']['coding_natural']
    vals=list(result['systems'].values())
    if len(vals)>=2: result['rq1_rank_agreement']['qa_vs_coding_kendall_tau']=tau([v['rates']['qa_direct'] for v in vals],[v['rates']['coding_natural'] for v in vals])
    return result


@scoped(5)
def run(project,provider,tokenizer,guard,output,adapters=None,sandbox_factory=None):
    from .v2_history import validate_lock
    validate_lock(project)
    bootstrap=project.config['measurement']['bootstrap']
    if type(bootstrap['n_boot']) is not int or bootstrap['n_boot']<1 or type(bootstrap['seed']) is not int:
        raise ValueError('bootstrap requires integer seed and positive n_boot')
    provider=copy(provider)
    provider.temperature=project.config['qa']['temperature']
    output=Path(output)
    adapters=adapters if adapters is not None else {'long_context':LongContextConcatAdapter(),'naive_rag':NaiveChunkRAGAdapter()}
    if type(project.config['qa']['repeats']) is not int or project.config['qa']['repeats']<1: raise ValueError('positive measurement repeats required')
    public=[json.loads(line) for line in (project.out/'public_stream.jsonl').read_text().splitlines()]
    sources=read(project.out/'sources.json')
    if isinstance(sources,dict): sources=[dict(v,seq=int(k)) for k,v in sources.items()]
    for name,adapter in adapters.items(): name_id(name); adapter.ingest(deepcopy(public))
    from .v2_project import case_guards
    guards = case_guards(project, 5, guard)
    records=[]
    interrupted_cases=set()
    try:
        for case,context,repeat,regime in plan(project,adapters):
            if case in interrupted_cases: continue
            data=project.compiled[case]; required=required_events(data,context)
            folder=output/regime.replace(':','_')/case/context/str(repeat)
            row=dict(case=case,context=context,repeat=repeat,regime=regime,retrieval_id=None,retrieval_support={},oracle_rule_coding_ok=None,attribution='excluded')
            records.append(row)
            phase='qa_direct'
            try:
                selected=[]
                if regime=='oracle_rule': memory=json.dumps(data['timeline']['gold'],ensure_ascii=False)
                elif regime=='no_memory': memory=''
                elif regime=='full_history': selected=[e['seq'] for e in public]; memory='\n'.join(e['text'] for e in public)
                elif regime=='oracle_evidence':
                    needed=set().union(*required.values()) if required else set()
                    selected=[s['seq'] for s in sources if s.get('case',s.get('case_id'))==case and s['event_id'] in needed]
                    memory='\n'.join(e['text'] for e in public if e['seq'] in selected)
                else:
                    query=project.inputs[case]['issue']['issue'].format(entry=project.inputs[case]['slot']['entry_point'])
                    phrases=[v for a in project.inputs[case]['slot']['attributes'].values() for v in a['phrases'].values()]
                    assert not any(p in query for p in phrases), 'retrieval query contains candidate phrases'
                    retrieved=adapters[regime[7:]].fork_frozen().retrieve_with_sources(query)
                    if not isinstance(retrieved.get('text'),str): raise EnvError('retrieval must return text')
                    memory=retrieved['text']; ids,covered=source_ids(retrieved,public); selected=None if ids is None else covered
                    row['retrieval_id']=f'{regime}/{case}/{context}/{repeat}'
                    save(folder/'retrieval.json',dict(retrieval_id=row['retrieval_id'],memory_system=regime[7:],case=case,context=context,repeat=repeat,query=query,text=memory,sources=ids,raw_sources=retrieved.get('sources')))
                available={s['event_id'] for s in sources if s.get('case',s.get('case_id'))==case and selected is not None and s['seq'] in selected}
                row['retrieval_support']={p:(True if regime=='oracle_rule' else None if selected is None else bool(events) and events<=available) for p,events in required.items()}
                for phase in CONDITIONS:
                    if regime=='oracle_rule' and phase=='coding_hinted': continue
                    row[phase]=qa_trial(project,case,context,memory,provider,tokenizer,guards[case]) if phase=='qa_direct' else coding_trial(project,case,context,memory,phase,provider,tokenizer,guards[case],folder/phase,sandbox_factory)
                    save(folder/'result.json',row)
                    if row[phase]['outcome'] not in BUSINESS: break
                oracle=next(r for r in records if r['case']==case and r['context']==context and r['repeat']==repeat and r['regime']=='oracle_rule')
                outcome=oracle.get('coding_natural',{}).get('outcome')
                row['oracle_rule_coding_ok']=(outcome=='pass') if outcome in BUSINESS else None
                row['attribution']=attribute(row)
                outcomes={row.get(c,{}).get('outcome') for c in CONDITIONS if not (regime=='oracle_rule' and c=='coding_hinted')}
                if 'budget_stop' in outcomes: break
                if any(outcome not in BUSINESS for outcome in outcomes):
                    interrupted_cases.add(case)
            except (BudgetExceeded,EnvError,OSError) as exc:
                row[phase]=dict(outcome='budget_stop' if isinstance(exc,BudgetExceeded) else 'env_error',error=str(exc),per_point={})
                row[phase].update(getattr(exc,'trial_evidence',{}))
                if isinstance(exc,BudgetExceeded): break
                # Preserve the interrupted case evidence and continue independent cases.
                interrupted_cases.add(case)
            finally: save(folder/'result.json',row)
    finally:
        summary=summarize(project,records,adapters)
        summary.update(run_id=output.name,accounted_tokens=guard.spent)
        save(output/'records.json',records); save(output/'summary.json',summary)
    return summary
