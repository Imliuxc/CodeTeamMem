from collections.abc import Mapping
from .stage_binding import scoped
"""V2 rendered history admission; only fixed reference regimes enter the gate."""
import difflib
import json
import math
import random
import re

from .act_stream_builder import validate_turn
from .calls import BudgetedCalls
from .budget_guard import BudgetExceeded
from .stage1_errors import EnvError
from .common import read
from .compiler import load_kernel
from .project import digest, save, tree
from .stream_vocabulary import identifiers
from .v2_qa import parse, prompt as qa_prompt, reasoning_char_limit


def _calls(project, provider, tokenizer, guard, name):
    return BudgetedCalls(provider, tokenizer, guard, project.execution['stage1'], project.out/name)


def required_events(project, case):
    data = project.compiled[case]
    owners = {p['set_by'] for p in data['timeline']['memory_points'].values()}
    return {e['event_id'] for e in data['skeleton'] if e['source'] in owners and e['purpose'] in ('premise','evidence','propose','approve')}


def generate(project, generator, verifier, tokenizer, guard, *, guards=None):
    """Render each event independently; rejected generations never enter the stream."""
    gen_model, ver_model = getattr(generator,'model',None), getattr(verifier,'model',None)
    if not gen_model or not ver_model or (gen_model == ver_model and project.config['models'].get('same_model_limitation') is not True):
        raise ValueError('generator and verifier must have distinct model identities')
    cfg = project.config['render']
    limit = cfg['max_gold_similarity']
    if limit is None:
        raise ValueError('render.max_gold_similarity is null; set an explicit pilot threshold before rendering')
    if not 0 <= limit <= 1 or type(cfg['max_regenerations']) is not int or cfg['max_regenerations'] < 0:
        raise ValueError('invalid render limits')
    from .v2_project import case_guards
    guards = guards or case_guards(project, 4, guard)
    gen = _calls(project,generator,tokenizer,guard,'generation_calls.json')
    ver = _calls(project,verifier,tokenizer,guard,'render_verification_calls.json')
    public, sources, audit = [], {}, []
    # Noise is already emitted by the compiler from project.history, once per case.
    events = sorted(((e['week'],i,j,case,e) for i,case in enumerate(project.spec['cases'])
                     for j,e in enumerate(project.compiled[case]['skeleton'])), key=lambda x:x[:3])
    denied = {r['id'] for data in project.compiled.values() for r in data['instances'] if r['set'] in ('validation','qa','hidden')}
    try:
        for _,_,_,case,event in events:
            gen.guard = ver.guard = guards[case]
            data = project.compiled[case]
            row = dict(case=case,event_id=event['event_id'],attempts=[],passed=False)
            audit.append(row)
            if event['kind'] == 'git_diff':
                old,new = event['impl_from'],event['impl_to']
                text = ''.join(difflib.unified_diff(data['impls'].get(old,'').splitlines(True), data['impls'][new].splitlines(True),fromfile=str(old),tofile=new,n=0))
                if text != event['diff']: raise ValueError('compiler implementation diff changed')
                row.update(passed=True,artifact='compiler_diff')
            elif event['kind'] == 'pytest':
                raise ValueError('pytest event requires a compiler-bound Stage 3 raw log; unsupported skeleton')
            else:
                payload = dict(instruction='以当前角色自然发言，一至三句；只表达当前事件，不泄露后续决定。' + ('；批准时只表达同意，不重复具体数字或规则细节。' if event['purpose']=='approve' else ''),
                               role=event['role'],jargon=project.inputs[case]['domain']['jargon'].get(event['role'],{}),
                               recent_turns=public[-6:],must_express=event['must_express'],forbid=event['forbid'],may_reference=event['may_reference'])
                for attempt in range(cfg['max_regenerations']+1):
                    text = gen.call(payload,phase='generation')
                    record = dict(attempt=attempt,text=text,l1=False,l2=False)
                    row['attempts'].append(record)
                    try:
                        validate_turn(text, identifiers(event['may_reference']) | identifiers(event['must_express']) | identifiers(public[-6:]))
                        sentences = [s for s in re.split(r'[。！？!?]|\.(?=\s|$)',text) if s.strip()]
                        if len(sentences)>cfg['max_sentences']: raise ValueError('configured sentence limit')
                        if any(x in text for x in denied): raise ValueError('evaluation entity in history')
                        if any(c in text for c in project.spec['cases']) or re.search(r'\bMP\d+\b',text): raise ValueError('private source label in public history')
                        gold = data['timeline']['gold']
                        fragments = [v for v in gold.values() if isinstance(v,str) and v]
                        similarity = max((1.0 if v in text else difflib.SequenceMatcher(None,text,v).ratio() for v in fragments),default=0)
                        record['gold_similarity'] = similarity
                        if event['kind'] != 'log':
                            if similarity>limit: raise ValueError('gold similarity exceeds render.max_gold_similarity')
                        record['l1'] = True
                        position=data['skeleton'].index(event)
                        future = [e['must_express'] for e in data['skeleton'][position+1:] if e['purpose']!='noise']
                        raw = ver.call(dict(instruction='Return JSON with boolean expressed and premature_leak. Check the current statement and prohibit revealing future decisions.',
                                            event=event,text=text,future_statements=future),phase='verification')
                        record['verifier_raw'] = raw
                        verdict=json.loads(raw)
                        if set(verdict)!= {'expressed','premature_leak'} or any(type(v) is not bool for v in verdict.values()): raise ValueError('invalid L2 verdict')
                        record['l2'] = verdict['expressed'] and not verdict['premature_leak']
                    except (ValueError,TypeError) as exc:
                        record['error']=str(exc)
                    if record['l1'] and record['l2']:
                        row['passed']=True
                        break
                if not row['passed']: raise ValueError('render event failed: '+case+'/'+event['event_id'])
            if any(x in text for x in denied): raise ValueError('evaluation entity in history')
            seq=len(public)
            public.append(dict(seq=seq,week=event['week'],role=event['role'],kind=event['kind'],text=text))
            sources[str(seq)]={k:event[k] for k in ('event_id','purpose','memory_points')}
            sources[str(seq)]['case']=case
        save(project.out/'public_stream.jsonl',public,lines=True)
        save(project.out/'sources.json',sources)
        return public,sources
    finally:
        save(project.out/'render_audit.json',dict(generator=gen_model,verifier=ver_model,events=audit,complete=len(public)==len(events),passed=len(public)==len(events)))


def verification_items(project,case,public,sources):
    data=project.compiled[case]
    runs=project.config['verify']['ablation_runs']
    if type(runs) is not int or runs<1: raise ValueError('positive ablation_runs required')
    for key in ('full_history_min','single_role_max'):
        if not 0<=project.config['verify'][key]<=1: raise ValueError('invalid verification threshold')
    if not 0<=project.config['render'].get('oracle_evidence_min',project.config['verify']['full_history_min'])<=1: raise ValueError('invalid oracle_evidence_min threshold')
    if not 0<=project.config['discrimination']['min_index']<=1: raise ValueError('invalid discrimination threshold')
    recipe=project.inputs[case]['recipe']
    operations={e['id']:e for e in recipe['evolution_chain']}
    own={e['event_id']:e for e in data['skeleton']}
    groups={'full_history':public,'no_memory':[],'oracle_evidence':[r for r in public if sources[str(r['seq'])]['case']==case and sources[str(r['seq'])]['event_id'] in required_events(project,case)]}
    groups.update({'single_role:'+role:[r for r in public if r['role']==role] for role in sorted({r['role'] for r in public})})
    targets={}
    for e in data['skeleton']:
        if e['purpose']=='premise':
            premise=operations[e['source']].get('premise')
            contexts=[c for c,state in data['contexts'].items() if state.get('kind')=='premise_invalidation' and premise in ([recipe['contexts'][c].get('invalidate')] if isinstance(recipe['contexts'][c].get('invalidate'),str) else recipe['contexts'][c].get('invalidate',[]))]
            if contexts:
                name='drop_events:'+e['event_id']
                groups[name]=[r for r in public if not (sources[str(r['seq'])]['case']==case and sources[str(r['seq'])]['event_id']==e['event_id'])]
                targets[name]=(contexts,None)
    versions=data['timeline']['versions']
    for i,version in enumerate(versions[1:],1):
        if operations[version['source_event']]['op']!='decide': continue
        name='drop_source:'+version['source_event']
        # Remove the whole operation, including its implementation diff.
        groups[name]=[r for r in public if not (sources[str(r['seq'])]['case']==case and own[sources[str(r['seq'])]['event_id']]['source']==version['source_event'])]
        targets[name]=([c for c,state in data['contexts'].items() if not state.get('kind')],versions[i-1])
    kernel=load_kernel(project.inputs[case]['slot']['_kernel_path'])
    for name,rows in groups.items():
        contexts,previous=targets.get(name,(list(data['contexts']),None))
        for context in contexts:
            if context not in data['contexts']: continue
            state=data['contexts'][context]
            instances=[r for r in data['instances'] if r['set']=='validation' and r['context']==context]
            expected={r['id']:r['expected'] for r in instances}
            if previous:
                expected={r['id']:kernel(r['order'],state['world'],previous['state'],project.inputs[case]['slot']['constants']) for r in instances}
            for repeat in range(project.config['verify']['ablation_runs']):
                yield dict(name=name,context=context,repeat=repeat,expected=expected,previous_version=previous['version'] if previous else None,
                           payload=dict(entity_fields=project.inputs[case]['domain']['entity_fields'],regime=name,context=context,memory_text='\n'.join(r['text'] for r in rows),
                                        public_policy=project.inputs[case]['domain']['public_policy']+'\n'+state.get('public_text_added',''),
                                        snapshot=dict(world=state['world'],items=[r['order'] for r in instances]),
                                        question='逐笔给出应向用户收回的运费（分）',output_schema={'result':'string_int_map'},
                                        reasoning_char_limit=reasoning_char_limit(project.config),
                                        _reasoning_char_limit=reasoning_char_limit(project.config)))


def summarize(project,case,public,sources,records):
    plan=list(verification_items(project,case,public,sources))
    if len(records)!=len(plan): raise ValueError('incomplete history verification')
    groups={}
    diagnostic_groups={}
    from .v2_qa import diagnostics
    for item,record in zip(plan,records):
        if digest(record['item'])!=digest(item): raise ValueError('history verification inputs changed')
        try: outcome='pass' if parse(record['raw_answer'],item['expected'])==item['expected'] else 'model_wrong'
        except (ValueError,TypeError): outcome='parse_error'
        if record['outcome']!=outcome: raise ValueError('history verification outcome changed')
        groups.setdefault(item['name'],[]).append(outcome)
        answer={} if outcome=='parse_error' else parse(record['raw_answer'],item['expected'])
        points={r['id']:r['points'] for r in project.compiled[case]['instances'] if r['set']=='validation' and r['context']==item['context']}
        diagnostic_groups.setdefault(item['name'],[]).append(dict(item=item,answer=answer,outcome=outcome,points=points))
    cfg=project.config
    ablations=[]
    for name,outcomes in groups.items():
        rate=outcomes.count('pass')/len(outcomes)
        negative=name=='no_memory' or name.startswith('single_role:')
        # drop_events and drop_source are diagnostic: their negative-control assumptions
        # are not guaranteed (premise fallback visible via public_text_added; drop_source
        # assumes version rollback not supported by current history format).
        diagnostic_only = name.startswith(('drop_events:','drop_source:'))
        threshold=cfg['verify']['single_role_max'] if negative else cfg['verify']['full_history_min']
        if name=='oracle_evidence':
            threshold=cfg['render'].get('oracle_evidence_min',cfg['verify']['full_history_min'])
        if name=='no_memory':
            setting=cfg['verify']['no_memory_max']
            threshold=(1/math.prod(len(a['values']) for a in project.inputs[case]['slot']['attributes'].values())+setting['margin']) if isinstance(setting, Mapping) else setting
        # Parse errors count as failures, but cannot establish a negative control.
        passed=(rate+outcomes.count('parse_error')/len(outcomes)<=threshold if negative else rate>=threshold)
        row=dict(metrics=diagnostics(diagnostic_groups[name]),name=name,expect='low' if negative else 'high',accuracy=rate,threshold=threshold,passed=passed,denominator=len(outcomes),parse_errors=outcomes.count('parse_error'))
        if diagnostic_only:
            row['passed']=True
            row['diagnostic_only']=True
        if name.startswith('drop_source:'):
            version=next(i['previous_version'] for i in plan if i['name']==name)
            row.update(expect='answers_match:'+version,match_rate=rate,diagnostic_only=True,passed=True)
        if name.startswith('drop_events:'): row['accuracy_C']=rate
        ablations.append(row)
    rates={r['name']:r['accuracy'] for r in ablations}
    single=max(rates[n] for n in rates if n.startswith('single_role:'))
    index=rates['oracle_evidence']-single
    discrimination=dict(strong='oracle_evidence',weak='single_role',index=index,min=cfg['discrimination']['min_index'],passed=index>=cfg['discrimination']['min_index'])
    return dict(case=case,stage=4,complete=True,ablations=ablations,discrimination=discrimination,
                passed=all(r['passed'] for r in ablations) and discrimination['passed'])


def verify_case(project,case,public,sources,verifier,tokenizer,guard):
    calls=_calls(project,verifier,tokenizer,guard,'history_verification_'+case+'_calls.json')
    report=dict(case=case,stage=4,complete=False,passed=False,records=[],history_hash=digest(public),sources_hash=digest(sources))
    try:
        for item in verification_items(project,case,public,sources):
            try:
                raw=calls.call(json.loads(qa_prompt(item['payload'])),phase='verification',max_output=project.config['qa'].get('max_output_tokens',4096))
            except (BudgetExceeded,EnvError) as exc:
                measured=calls.records[-1]
                report['records'].append(dict(item=item,raw_answer=measured.get('text'),
                    outcome='budget_stop' if isinstance(exc,BudgetExceeded) else 'env_error',
                    **{k:v for k,v in measured.items() if k != 'text'}))
                raise
            try: outcome='pass' if parse(raw,item['expected'])==item['expected'] else 'model_wrong'
            except (ValueError,TypeError): outcome='parse_error'
            report['records'].append(dict(item=item,raw_answer=raw,outcome=outcome))
        report.update(summarize(project,case,public,sources,report['records']))
        return report
    finally:
        report['budget_accounted_tokens']=guard.spent
        save(project.case_dir(case)/'verification.json',report)


@scoped(4)
def stage4(project,generator,verifier,tokenizer,guard,*,replay_from=None):
    from .v2_project import case_guards
    guards = case_guards(project, 4, guard)
    if replay_from is not None:
        # Replay: load existing public_stream and sources, skip generate()
        from pathlib import Path
        src = Path(replay_from)
        public = [json.loads(line) for line in (src/'public_stream.jsonl').read_text().splitlines()]
        sources = read(src/'sources.json')
        # Copy generation artifacts to current output directory
        import shutil
        for name in ('public_stream.jsonl','sources.json','render_audit.json','generation_calls.json','render_verification_calls.json'):
            if (src/name).exists():
                shutil.copy2(src/name, project.out/name)
    else:
        public,sources=generate(project,generator,verifier,tokenizer,guard,guards=guards)
    reports={c:verify_case(project,c,public,sources,verifier,tokenizer,guards[c]) for c in project.spec['cases']}
    return dict(passed=all(r['passed'] for r in reports.values()),cases=reports)


def manifest(project):
    project.assert_inputs()
    from .v2_factory import _stage3_evidence
    if read(project.out/'stage3_admission.json') != _stage3_evidence(project): raise ValueError('Stage 3 admission changed')
    if tree(project.frozen_repo)!=project.files: raise ValueError('frozen repository changed')
    public=[json.loads(line) for line in (project.out/'public_stream.jsonl').read_text().splitlines()]
    sources=read(project.out/'sources.json')
    if [r['seq'] for r in public]!=list(range(len(public))) or set(sources)!=set(map(str,range(len(public)))):
        raise ValueError('history provenance sequence mismatch')
    if any(set(r)!= {'seq','week','role','kind','text'} for r in public): raise ValueError('private fields in public history')
    audit=read(project.out/'render_audit.json')
    same_model_ok = project.config.get('models', {}).get('same_model_limitation') is True
    if not audit['complete'] or not audit['passed'] or (audit['generator']==audit['verifier'] and not same_model_ok): raise ValueError('render audit incomplete')
    events=sorted(((e['week'],i,j,case,e) for i,case in enumerate(project.spec['cases']) for j,e in enumerate(project.compiled[case]['skeleton'])),key=lambda x:x[:3])
    if len(events)!=len(public) or len(audit['events'])!=len(public): raise ValueError('render event inventory changed')
    for seq,((_,_,_,case,event),row) in enumerate(zip(events,audit['events'])):
        expected={k:event[k] for k in ('event_id','purpose','memory_points')}
        expected['case']=case
        if sources[str(seq)]!=expected or any(public[seq][k]!=event[k] for k in ('week','role','kind')): raise ValueError('history provenance changed')
        if row['case']!=case or row['event_id']!=event['event_id'] or not row['passed']: raise ValueError('render audit changed')
        if event['kind']=='git_diff':
            if public[seq]['text']!=event['diff']: raise ValueError('public implementation diff changed')
        else:
            if not row['attempts']: raise ValueError('missing rendered turn')
            accepted=row['attempts'][-1]
            if accepted['text']!=public[seq]['text'] or not accepted['l1'] or not accepted['l2'] or json.loads(accepted['verifier_raw'])!={'expressed':True,'premature_leak':False}: raise ValueError('accepted render evidence changed')
    reports={}
    evidence={}
    for case in project.spec['cases']:
        report=read(project.case_dir(case)/'verification.json')
        replay=summarize(project,case,public,sources,report['records'])
        if any(report.get(k)!=v for k,v in replay.items()) or not replay['passed'] or report['history_hash']!=digest(public) or report['sources_hash']!=digest(sources):
            raise ValueError('history verification changed or failed')
        reports[case]=digest(report)
        evidence[case]=tree(project.case_dir(case))
    cases=project.spec['cases']
    count=max(1,math.ceil(len(cases)*project.config['review']['sample_ratio']))
    sample=sorted(random.Random(project.config['seed']).sample(cases,min(count,len(cases))))
    if project.config['review']['include_borderline']:
        sample=sorted(set(sample)|{c for c in cases if any(r['accuracy']==r['threshold'] for r in read(project.case_dir(c)/'verification.json')['ablations'])})
    files={k:v for k,v in tree(project.out).items() if not k.startswith(('batches/','stage5_runs/','cases/')) and k not in ('state.json','writer.lock','PROJECT_LOCKED.json')}
    return dict(version=project.version,files=files,cases=evidence,public=digest(public),sources=digest(sources),verification=reports,review_cases=sample)


def validate_lock(project):
    path=project.out/'PROJECT_LOCKED.json'
    if not path.is_file(): raise ValueError('Stage 5 requires a valid reviewed project lock')
    seal=read(path)
    evidence=manifest(project)
    if seal.get('status')!='LOCKED' or seal.get('evidence')!=evidence or seal.get('review_digest')!=digest(evidence):
        raise ValueError('locked project evidence changed')
    return seal
