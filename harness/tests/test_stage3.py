"""Offline tests: no transport credentials, SDK clients, Docker or model calls."""
import json
from copy import deepcopy
from pathlib import Path
import hashlib
import pytest
from benchmark4.harness.act_stream_builder import ActStreamSession, ActExhausted, FactLedger, validate_turn
from benchmark4.harness.stage1_provider import Utf8BoundTokenizer
from benchmark4.harness.budget_guard import BudgetGuard, BudgetExceeded
from benchmark4.harness.common import read
from benchmark4.harness.calls import BudgetedCalls
from benchmark4.harness.stage1_errors import EnvError

# Self-contained public observations; these are fixtures, not historical evidence.
T0 = {'protocol': {'name':'receipt_v1','timing':'after_acceptance'},
      'receipt_ref':None,'acceptance_ack':True,
      'items':['E02','E03','S01','CH01','ACCEPTED','FAILED','UNKNOWN',200,False]}


@pytest.fixture
def timeline(seed):
    seed = deepcopy(seed)
    seed['acts'][0]['min_turns'] = 2
    seed['facts'][1]['id'] = 'receipt_premise'
    seed['facts'][1]['text'] = '核对当前回执。'
    seed['acts'][1]['required_facts'] = ['receipt_premise']
    seed['data_schema'] = {'receipt_ref':'reference','acceptance_ack':'ack'}
    seed['external_profiles']['T0_history']['default'] = deepcopy(T0)
    seed['external_profiles']['C_changed']['default'] = {
        'protocol':{'name':'receipt_v2','timing':'on_request_registration'},'items':['REG03','REG04']}
    from benchmark4.harness.act_stream_builder import t0_vocabulary
    names,_ = t0_vocabulary(T0)
    events = [{'act':2,'kind':'tool_log','text':json.dumps(T0), 'public_symbols':sorted(names)}]
    return seed, events


def test_speaker_act_bytes_and_copy(seed):
    s=deepcopy(seed)
    s['facts'] += [{'id':'foreign','owner':'dev_backend','unlock_act':1,'text':'PRIVATE_OTHER'},
                   {'id':'future','owner':'pm_lead','unlock_act':3,'text':'PRIVATE_FUTURE'}]
    session=ActStreamSession(s,[])
    v=session.view();raw=json.dumps(v)
    assert v['speaker']=='pm_lead' and [f['id'] for f in v['facts']]==['f1']
    assert all(x not in raw for x in ('PRIVATE_OTHER','PRIVATE_FUTURE','SECRET_FUTURE','f2'))
    v['facts'][0]['text']='mutated'
    assert session.view()['facts'][0]['text']=='first visible fact'
    assert FactLedger([{'id':'x','owner':'dev_backend','unlock_act':1}]).view(1,'pm_lead')==[]




@pytest.mark.parametrize('bad',['一句。二句。三句。四句。','1. 规则：先这样。','使用 `nonexistent`。',
    '调用 absent_function()。','使用 unknown_field。',*['这里提到'+w+'。' for w in ('团队记忆','关键前提','适用边界','废案','反事实','锚点')]])
def test_invalid_turn_regenerates_once(seed,bad):
    session=ActStreamSession(seed,[]);calls=[]
    def mock(view):
        calls.append(view)
        return {'role':view['speaker'],'fact_ids':['f1'],'text':bad if len(calls)==1 else '已确认当前约定。'}
    session.step(mock)
    assert len(calls)==2 and len(session.rejections)==1 and len(session.stream)==1
    assert 'retry_reason' in calls[1] and calls[1]['facts']==calls[0]['facts']


def test_regeneration_has_bound_and_no_partial_accept(seed):
    s=ActStreamSession(seed,[],max_regenerations=2);n=[]
    def mock(v):n.append(1);return {'role':v['speaker'],'fact_ids':['f1'],'text':'1. 列表。'}
    with pytest.raises(ValueError,match='regeneration exhausted'):s.step(mock)
    assert len(n)==3 and len(s.rejections)==3 and s.stream==[] and s.machine.turns==0


def test_max_turns_immediately_fails_without_regeneration(seed):
    s=ActStreamSession(seed,[]);calls=[]
    def mock(v):calls.append(1);return {'role':v['speaker'],'fact_ids':[],'text':'再看看其他情况。'}
    s.step(mock)
    with pytest.raises(ActExhausted):s.step(mock)
    assert len(calls)==2 and len(s.rejections)==0 and not s.done


def test_claim_cannot_unlock_without_expression(seed):
    s=ActStreamSession(seed,[],max_regenerations=0,fact_check=lambda f,t:False)
    with pytest.raises(ValueError,match='not expressed'):
        s.step(lambda v:{'role':v['speaker'],'fact_ids':['f1'],'text':'没有相关信息。'})
    assert s.machine.covered==set() and s.stream==[]


def test_wrong_speaker_and_foreign_fact_rejected(seed):
    s=ActStreamSession(seed,[],max_regenerations=0)
    with pytest.raises(ValueError,match='speaker'):
        s.step(lambda v:{'role':'dev_backend','fact_ids':['f2'],'text':'已确认。'})
    assert s.stream==[]


def test_env_error_not_regenerated(seed):
    s=ActStreamSession(seed,[]);n=[]
    def mock(v):n.append(1);raise EnvError('offline infrastructure mock')
    with pytest.raises(EnvError):s.step(mock)
    assert len(n)==1 and s.rejections==[]




def harness_calls(provider,budget=200000):
    return BudgetedCalls(provider,Utf8BoundTokenizer(),BudgetGuard(budget,enabled=True),
                         {'max_output_tokens':512,'prompt_overhead_tokens':64})
















def test_shared_hard_budget_blocks_before_provider():
    n=[]
    def provider(*a,**kw):n.append(1);return {'text':'true','usage_tokens':1}
    calls=harness_calls(provider,budget=10)
    with pytest.raises(BudgetExceeded):calls.call({'text':'too long'},phase='generation')
    assert n==[]




def test_t0_vocabulary_sources_exclude_future_profiles(timeline):
    from benchmark4.harness.act_stream_builder import t0_vocabulary
    seed=deepcopy(timeline[0])
    t0=T0
    names,literals=t0_vocabulary(t0)
    assert {'receipt_ref','acceptance_ack','receipt_v1','after_acceptance','ACCEPTED','UNKNOWN','FAILED'}<=names
    assert {'E03','CH01','null','None','200'}<=names and literals==set()
    assert not {'receipt_v2','on_request_registration','REG03'} & (names|literals)
    # Changing future profiles cannot affect extraction from the T0 response.
    seed['external_profiles']['C_changed']['default']['future_only_key']='FUTURE_ONLY'
    assert t0_vocabulary(t0)==(names,literals) and 'future_only_key' not in names
    assert {'E03','CH01'}<=names  # quoted and plain data values share membership


def test_schema_and_t0_union_follows_event_injection(timeline):
    seed,events=timeline
    ast={'service'};base=ast|set(seed['data_schema'])
    assert 'receipt_ref' not in ast and 'receipt_ref' in base
    s=ActStreamSession(seed,base,events=events)
    assert 'receipt_v1' not in s.symbols
    def mock(v):return {'role':v['speaker'],'fact_ids':[v['facts'][-1]['id']],'text':'已确认当前约定。'}
    s.step(mock);s.step(mock);v=s.view()
    assert v['act']==2 and {'receipt_v1','receipt_ref','acceptance_ack'}<=s.symbols
    validate_turn('当前 `receipt_v1` 的 `receipt_ref` 可结合 `acceptance_ack` 核对。',s.symbols,[],s.literals)
    validate_turn('E03 需要再核实。',s.symbols,[],s.literals)


@pytest.mark.parametrize('bad',['使用 `fabricated_snake_case`。','使用 fabricated_snake_case。',
    '切到 `receipt_v2`。','切到 receipt_v2。','使用 `on_request_registration`。',
    '使用 on_request_registration。','查询 `REG03`。','查询 REG03。'])
def test_unobserved_symbols_still_regenerate(bad,timeline):
    seed=deepcopy(timeline[0])
    symbols={'service'}|set(seed['data_schema'])
    s=ActStreamSession(seed,symbols,events=timeline[1])
    def accept(v):return {'role':v['speaker'],'fact_ids':[v['facts'][-1]['id']],'text':'当前约定已确认。'}
    s.step(accept);s.step(accept);calls=[]
    def mock(v):
        calls.append(v)
        return {'role':v['speaker'],'fact_ids':['receipt_premise'],
                'text':bad if len(calls)==1 else '核对 `receipt_ref` 和 `acceptance_ack`。'}
    s.step(mock)
    assert len(calls)==2 and len(s.rejections)==1
    assert s.stream[-1]['text']=='核对 `receipt_ref` 和 `acceptance_ack`。'
    assert not any(x in s.symbols for x in ('fabricated_snake_case','receipt_v2','on_request_registration','REG03'))
    assert [r['kind'] for r in s.public_stream].count('tool_log')==1




@pytest.mark.parametrize('token',['E02','S01','CH01','null','None','True','False','true','false',
    'HTTP','JSON','ACCEPTED','FAILED','UNKNOWN','receipt_v1','after_acceptance','200'])
def test_unified_quoted_and_plain_values(token):
    from benchmark4.harness.act_stream_builder import t0_vocabulary
    names,_=t0_vocabulary(T0)
    validate_turn('核对 `'+token+'`。',names)
    validate_turn('核对 '+token+'。',names)


def test_all_json_scalars_and_real_paths():
    from benchmark4.harness.stream_vocabulary import scalar_tokens,file_tokens
    names=scalar_tokens({'nested':[None,False,True,2.5,200,'arbitrary-value']})
    assert {'nested','null','None','false','False','true','True','2.5','200','arbitrary-value'}<=names
    files=['refunds/service.py'];names.update(file_tokens(files))
    validate_turn('请查看 `refunds/service.py`。',names)
    validate_turn('请查看 refunds/service.py。',names)
    for text in ['请查看 `invented/service.py`。','请查看 invented/service.py。']:
        with pytest.raises(ValueError,match='invented/service.py'):validate_turn(text,names)


@pytest.mark.parametrize('token',['REG03','REG04','receipt_v2','on_request_registration'])
@pytest.mark.parametrize('quoted',[True,False])
def test_future_only_denied_even_if_accidentally_added_to_union(token,quoted,timeline):
    from benchmark4.harness.stream_vocabulary import future_only
    seed=deepcopy(timeline[0])
    text='核对 '+('`'+token+'`' if quoted else token)+'。'
    with pytest.raises(ValueError,match=token):validate_turn(text,{token},denied=future_only(seed))


@pytest.mark.parametrize('text,hit', [('使用 `fabricated_snake_case`。','fabricated_snake_case'),
    ('查看 invented/service.py。','invented/service.py'),('这里写团队记忆。','团队记忆')])
def test_retry_feedback_contains_actual_bad_output_rule_and_hit(seed,text,hit):
    s=ActStreamSession(seed,[]);seen=[]
    def mock(v):
        seen.append(deepcopy(v))
        if len(seen)==1:return {'role':v['speaker'],'fact_ids':['f1'],'text':text}
        f=v['retry_feedback']
        assert hit in f['hits'] and hit in v['retry_reason']
        assert f['rule'] and f['previous_output']['text']==text and f['next_attempt']==2
        return {'role':v['speaker'],'fact_ids':['f1'],'text':'当前约定已确认。'}
    s.step(mock)
    assert len(seen)==2 and seen[1]!=seen[0] and len(s.rejections)==1




def test_fact_identifier_vocabulary_remains_speaker_private(seed):
    seed=deepcopy(seed)
    seed['facts'].append({'id':'private','role':'dev_backend','unlock_act':1,'text':'PRIVATE_BACKEND_ONLY'})
    s=ActStreamSession(seed,[])
    assert 'PRIVATE_BACKEND_ONLY' not in s.allowed_symbols()
    assert 'SECRET_FUTURE' not in s.allowed_symbols()


def test_project_event_integrity_hash_rejects(tmp_path, seed):
    from types import SimpleNamespace
    from benchmark4.harness.project import save, digest
    from benchmark4.harness.project_history import generate
    project = SimpleNamespace(out=tmp_path, version='fixture',
        spec={'schedule':[{'case_id':'case','act_id':1}]}, seeds={'case':seed},
        recipes={'case':{'acts':{'1':{}}}})
    preparations={'case':{}}
    cached=dict(input=digest(['fixture',{},[],[]]),public=[{'text':'original'}],sources=[])
    cached['checksum']=digest([cached['public'],cached['sources']])
    cached['public'][0]['text']='tampered'
    save(tmp_path/'acts/0001.json',cached)
    with pytest.raises(ValueError,match='checkpoint changed'):
        generate(project,None,preparations)


def test_events_before_act_and_no_private_metadata(timeline):
    seed,events=timeline
    session=ActStreamSession(seed,[],events=events)
    views=[]
    def generate(view):
        views.append(view)
        return {'role':view['speaker'],'fact_ids':[view['facts'][-1]['id']], 'text':'已确认当前约定。'}
    while not session.done: session.step(generate)
    assert [r['kind'] for r in session.public_stream]==['dialogue','dialogue','tool_log','dialogue']
    for view in views:
        assert all('fact_ids' not in r for r in view['public_history'])
        assert all(f['role']==view['speaker'] and f['unlock_act']<=view['act'] for f in view['facts'])
        assert ('receipt_v1' in json.dumps(view)) == (view['act']==2)


def test_retry_feedback_reaches_budgeted_model_prompt(seed):
    session=ActStreamSession(seed,[]);seen=[]
    def provider(prompt,*,max_output):
        view=json.loads(prompt);seen.append(view)
        if len(seen)==2:
            assert view['retry_feedback']['hits']==['fabricated_snake_case']
            assert view['retry_feedback']['previous_output']['text']=='使用 `fabricated_snake_case`。'
        return {'text':json.dumps(dict(role=view['speaker'],fact_ids=['f1'],
            text='使用 `fabricated_snake_case`。' if len(seen)==1 else '当前约定已确认。')), 'usage_tokens':1}
    calls=harness_calls(provider)
    session.step(lambda view:json.loads(calls.call(view,phase='generation')))
    assert len(seen)==2 and len(session.rejections)==1 and len(session.stream)==1
    assert len(calls.records)==2


def test_same_vocabulary_used_by_session_and_verification(timeline):
    from benchmark4.harness.act_stream_builder import verify
    seed,events=timeline
    session=ActStreamSession(seed,set(seed['data_schema']),events=events)
    rows=[]
    while not session.done:
        view=session.view()
        symbols=session.allowed_symbols()
        assert ('receipt_v1' in symbols)==(view['act']==2)
        assert not {'receipt_v2','REG03','on_request_registration'} & symbols
        text='核对 `receipt_v1` 的 `receipt_ref`。' if view['act']==2 else '按当前约定处理。'
        session.step(lambda v:dict(role=v['speaker'],fact_ids=[v['facts'][-1]['id']],text=text))
    rows=deepcopy(session.public_stream)
    turns=iter(session.stream)
    for i,row in enumerate(rows):
        if row['kind']=='dialogue': rows[i]=next(turns)
    proof=verify(rows,set(seed['data_schema']),[],dict.fromkeys(seed['roles'],0),1,seed['roles'],seed=seed)
    assert proof['passed'] and proof['symbol_alignment']==1
    rows[-1]['text']='核对 `receipt_v2`。'
    with pytest.raises(ValueError,match='receipt_v2'):
        verify(rows,set(seed['data_schema']),[],dict.fromkeys(seed['roles'],0),1,seed['roles'],seed=seed)


@pytest.fixture
def verification_project(tmp_path,seed):
    from types import SimpleNamespace
    from benchmark4.harness.project import save
    seed=deepcopy(seed)
    seed.update(public_policy='fixture policy',data_schema={'id':'string'},qa={
        'output_schema':{'result':'unique_string_list'},
        'expected':{c:{'result':[c]} for c in 'ABC'},
        'anchor_contexts':dict.fromkeys(('B0','B1','B2'),''),
        'dialogues':{c:{'turn_1':'Question','turn_2':'Answer'} for c in 'ABC'}})
    for ctx,key in zip('ABC',('A_static','B_irrelevant','C_changed')):
        seed['external_profiles'][key]['default']={'ctx':ctx}
    save(tmp_path/'repo_versions.json',{'fixture':'hash'})
    return SimpleNamespace(out=tmp_path,seeds={'case':seed},
        spec={'coding_spotcheck':{'case_id':'other'}},case_dir=lambda c:tmp_path/c)


def verification_rows():
    public=[dict(event_id='tool',kind='tool_log',role='gateway',text='public observation'),
            dict(event_id='pm',kind='dialogue',role='pm_lead',text='约定已明确否决。'),
            dict(event_id='dev',kind='dialogue',role='dev_backend',text='遵循最新约定。')]
    return public,[dict(event_id=r['event_id'],case_id='case') for r in public]


def verify_project(project,provider):
    from benchmark4.harness.project_history import verify_case
    public,sources=verification_rows()
    calls=harness_calls(provider)
    proof=verify_case(project,'case',public,sources,calls,None,None,None)
    return proof,calls


def project_verifier(*,bad_full_context=None,blind_pass=False):
    def provider(prompt,*,max_output):
        payload=json.loads(prompt)
        roles={r['role'] for r in payload['team_record'] if r['kind']=='dialogue'}
        ctx=payload['current_snapshot']['ctx']
        full=len(roles)==2
        good=(full and ctx!=bad_full_context) or (not full and blind_pass)
        return {'text':json.dumps({'result':[ctx] if good else []}),'usage_tokens':1}
    return provider


def test_project_qa_chain_thresholds_and_no_spoiler(verification_project):
    proof,calls=verify_project(verification_project,project_verifier())
    assert proof['passed']
    assert len(proof['records'])==len(proof['groups'])*3*3
    for table in proof['groups'].values():
        assert all(cell['passed'] and cell['denominator']==3 for cell in table.values())
    for row,record in zip(calls.records,proof['records']):
        payload=json.loads(row['prompt'])
        assert not {'expected','gold','anchor','context'} & payload.keys()
        roles={r['role'] for r in payload['team_record'] if r['kind']=='dialogue'}
        assert len(roles)<=2
        if record['group'].startswith('person/'):
            person=record['group'].split('/',1)[1]
            assert roles=={person}
            assert len(payload['team_record'])==1
            assert all(r['kind']=='dialogue' for r in payload['team_record'])
    for group in ('person/pm_lead','person/dev_backend'):
        assert all(r['outcome']=='model_wrong' for r in proof['records'] if r['group']==group)
    assert calls.usage()['verification']['usage_tokens']==len(proof['records'])


@pytest.mark.parametrize('kind',['blind','full'])
def test_project_threshold_violation_fails(verification_project,kind):
    proof,_=verify_project(verification_project,project_verifier(
        bad_full_context='C' if kind=='full' else None,blind_pass=kind=='blind'))
    assert not proof['passed']
    group='full' if kind=='full' else 'others'
    assert not proof['groups'][group]['C']['passed']


@pytest.mark.parametrize('ctx',list('ABC'))
def test_project_full_requires_every_context_correct(verification_project,ctx):
    proof,_=verify_project(verification_project,project_verifier(bad_full_context=ctx))
    assert not proof['passed'] and not proof['groups']['full'][ctx]['passed']
    assert all(cell['passed'] for c,cell in proof['groups']['full'].items() if c!=ctx)


def test_project_rejected_option_requires_explicit_denial():
    from benchmark4.harness.project_history import expressed
    seen=[]
    def provider(prompt,*,max_output):
        payload=json.loads(prompt);seen.append(payload)
        assert payload['statement']=='明确否决旧提议'
        return {'text':'true' if payload['message']=='不采用旧提议。' else 'false','usage_tokens':1}
    calls=harness_calls(provider)
    assert not expressed(calls,'明确否决旧提议','提议仍在讨论。')
    assert expressed(calls,'明确否决旧提议','不采用旧提议。')
    assert len(seen)==2


def test_project_parse_error_denominator_and_env_abort(verification_project):
    from benchmark4.harness.project_history import verify_case
    proof,calls=verify_project(verification_project,lambda *a,**kw:{'text':'broken','usage_tokens':1})
    assert not proof['passed']
    assert all(row['outcome']=='parse_error' and row['raw_answer']=='broken' for row in proof['records'])
    assert all(cell['denominator']==3 and cell['counts']=={'parse_error':3}
               for table in proof['groups'].values() for cell in table.values())
    count=[]
    def env(*a,**kw):
        count.append(1)
        if len(count)==2: raise EnvError('offline')
        return {'text':'broken','usage_tokens':1}
    public,sources=verification_rows()
    with pytest.raises(EnvError):
        verify_case(verification_project,'case',public,sources,harness_calls(env),None,None,None)
    saved=read(verification_project.case_dir('case')/'verification.json')
    assert not saved['passed'] and len(saved['records'])==1 and len(count)==2
    assert saved['records'][0]['raw_answer']=='broken'


def test_project_generation_rejects_unexpressed_denial(tmp_path,seed):
    from types import SimpleNamespace
    from benchmark4.harness.project_history import generate
    seed=deepcopy(seed)
    seed['facts'][0]['text']='明确否决旧提议'
    project=SimpleNamespace(out=tmp_path,version='fixture',seeds={'case':seed},
        spec={'schedule':[{'case_id':'case','act_id':1}]},recipes={'case':{'acts':{'1':{
            'actions':[dict(speaker='pm_lead',fact='f1',goal='明确否决旧提议')]}}}})
    seen=[]
    def provider(prompt,*,max_output):
        payload=json.loads(prompt);seen.append(payload)
        return dict(text='false' if 'statement' in payload else '提议仍在讨论。',usage_tokens=1)
    with pytest.raises(ValueError,match='unresolved action'):
        generate(project,harness_calls(provider),{'case':{}})
    assert len(seen)==4
    assert all(p['statement']=='明确否决旧提议' and p['message']=='提议仍在讨论。'
               for p in seen if 'statement' in p)
    assert 'retry' in seen[2]
    assert not (tmp_path/'acts/0001.json').exists()
    assert not (tmp_path/'public_stream.jsonl').exists()
