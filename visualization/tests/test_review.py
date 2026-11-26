"""Artifact-only construction review, including ambiguous and interrupted runs."""
import json
from pathlib import Path

import pytest

from benchmark4.visualization.review import Reviews
from benchmark4.visualization.review_diff import edit_evidence, patch, sha
from benchmark4.harness.run_coding_calibration import capture_write


def save(p, obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(obj))
    return p


def select(catalog, kind):
    return next(k for k,v in catalog.items() if v.kind==kind)


def test_batch_identity_counts_and_mutable_report(tmp_path):
    v=Reviews(tmp_path)
    version=tmp_path/'dataset/artifacts/projects/v'
    case=version/'cases/sample'
    qa={'records':[dict(anchor='B2',context='C',repeat=1,prompt='verbatim',expected=['x'],
                        raw_answer='[]',outcome='model_wrong',credentials='forbidden')]}
    path=save(case/'qa.json',qa)
    original=path.read_bytes()
    batch=save(version/'batches/one/stage1.json',{'sample':{'status':'failed','error':'gate'}})
    rid=v.list()[0]['id']
    group=select(v.catalog(rid)[1],'qa')
    assert v.overview(rid)['summary']=='停在第 1 阶段 · 1 道题，0 道通过'
    assert v.overview(rid)['counts']=={'sample':{'total':1,'scored':1}}
    assert v.query(rid,group)[0]['title']=='完整记忆 · 环境 C · 第 1 次'
    detail=v.query(rid,group,'0')
    assert detail['fields']['prompt']=='verbatim' and 'credentials' not in str(detail)
    assert v.query(rid,group,'0',source_only=True)['record']['raw_answer']=='[]'
    assert {g.stage for g in v.catalog(rid)[1].values()}=={1}
    save(version/'batches/two/stage1.json',{'sample':{'status':'ok'}})
    assert all(g.kind!='qa' for g in v.catalog(rid)[1].values())
    save(batch.parent/'sample/qa.json',qa)
    assert select(v.catalog(rid)[1],'qa')
    assert path.read_bytes()==original


def test_incremental_call_and_symlink(tmp_path):
    p=tmp_path/'d/cases/c/qa_calibration_runs/0001.json'
    save(p,{'records':[dict(prompt='a')]})
    v=Reviews(tmp_path); rid=v.list()[0]['id']; g=select(v.catalog(rid)[1],'qa')
    rev=v.overview(rid)['groups'][0]['revision']
    save(p,{'records':[dict(prompt='a'),dict(prompt='b')]})
    assert v.overview(rid)['groups'][0]['revision']!=rev
    assert len(v.query(rid,g))==2 and v.query(rid,g,'0')['fields']['prompt']=='a'
    with pytest.raises(KeyError): v.query(rid,g,'-1')
    p.unlink(); p.symlink_to(Path(__file__))
    with pytest.raises(KeyError): v.query(rid,g,'0')


def test_stream_prefix_and_failed_generation(tmp_path):
    c=tmp_path/'d/cases/c'; a=c/'stage3_runs/0001'
    first=dict(kind='dialogue',act=1,role='one',text='now')
    later=dict(kind='dialogue',act=2,role='two',text='later_private')
    save(a/'generation.json',dict(public_stream=[first,later],rejections=[dict(act=1,speaker='one',reason='rule')]))
    save(a/'report.json',dict(status='FAILED',stop_reason='retry limit'))
    msg=dict(phase='generation',prompt=json.dumps({'view':dict(act=1,speaker='one')}),
             text=json.dumps({'role':'one','text':'now'}))
    save(a/'model_calls.json',{'records':[msg,dict(phase='generation',prompt='{"statement":"s","message":"m"}',text='false')]})
    v=Reviews(tmp_path);rid=v.list()[0]['id'];gs=v.catalog(rid)[1]
    stream=select(gs,'stream')
    detail=v.query(rid,stream,'0')
    assert not detail['history'] and 'later_private' not in str(detail)
    assert detail['fields']['prompt']==msg['prompt']
    assert v.query(rid,stream,'1')['history'][0]['text']=='now'
    assert v.query(rid,select(gs,'calls'))[1]['kind']=='校验调用'
    assert v.query(rid,select(gs,'rejections'),'0')['fields']['reason']=='rule'
    assert v.query(rid,select(gs,'report'),'0')['fields']['stop_reason']=='retry limit'
    save(a/'model_calls.json',{'records':[msg,msg]})
    assert 'prompt' not in v.query(rid,stream,'0')['fields']


@pytest.mark.parametrize('damage',[None,'baseline','final','patch','unknown'])
def test_verified_multi_file_multi_edit(tmp_path,damage):
    case=tmp_path/'d/cases/c'; folder=case/'coding_trials/r/test'; base=tmp_path/'d/repo_base'
    base.mkdir(parents=True)
    for n in ('x','y'): (base/n).write_text('old\n')
    save(case/'stage2_preparation.json',{'snapshots':{n:sha(b'old\n') for n in ('x','y')}})
    save(folder/'candidate_hashes.json',{'x':sha(b'last\n'),'y':sha(b'middle\n')})
    rows=[dict(raw_answer=json.dumps(dict(tool='write',arguments=dict(path=n,content=s))),
               tool_result=dict(returncode=0,content='written')) for n,s in [('x','one\n'),('y','middle\n'),('x','last\n')]]
    for turn,r in enumerate(rows,1): r['turn']=turn
    total=patch('y','old\n','middle\n')+patch('x','old\n','last\n')
    (folder/'candidate.patch').write_text(total)
    if damage=='baseline': (base/'x').write_text('changed')
    if damage=='final': save(folder/'candidate_hashes.json',{})
    if damage=='patch': (folder/'candidate.patch').write_text(total[:-4])
    if damage=='unknown': rows[1].pop('tool_result')
    result=edit_evidence(rows[2],{'log':rows},folder,case,Reviews(tmp_path).safe)
    if damage: assert 'patch' not in result
    else: assert result['before']=='one\n' and result['after']=='last\n' and result['label']=='可验证重建'


def test_write_trace_records_disk_and_sync_outcome(tmp_path):
    class Box:
        def sync_file(self,name): raise OSError('offline sync failure')
    p=tmp_path/'slot';p.write_bytes(b'old\r\n')
    row={}
    with pytest.raises(OSError): capture_write(row,p,'slot','new\n',Box())
    result=edit_evidence(row,{},tmp_path,tmp_path,Reviews(tmp_path).safe)
    assert result['before']=='old\r\n' and result['after']=='new\n'
    assert result['status']['local_write']=='ok' and result['status']['sync']=='failed'
    row['write_evidence']['after']='different'
    assert 'patch' not in edit_evidence(row,{},tmp_path,tmp_path,Reviews(tmp_path).safe)


def test_exam_project_isolation_and_history_sources(tmp_path):
    version=tmp_path/'d/artifacts/projects/v'; b=version/'batches/b'
    save(b/'history.json',{'history':{'status':'ok'}})
    stream=b/'public_stream.jsonl'
    rows=[dict(event_id='e0',sequence=0,kind='dialogue',role='one',text='now'),
          dict(event_id='e1',sequence=1,kind='dialogue',role='two',text='later')]
    stream.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    save(b/'sources.json',[dict(event_id=r['event_id'],case_id='case'+str(i)) for i,r in enumerate(rows)])
    save(b/'generation.json',dict(records=[dict(phase='generation',prompt=json.dumps(dict(speaker='one',public_history=[])),text='now')]))
    save(version/'stage4_runs/exam/m/c/A_1/coding.json',dict(log=[dict(turn=1,raw_answer='{"tool":"list"}')]))
    v=Reviews(tmp_path)
    for run in v.list():
        gs=v.catalog(run['id'])[1]
        if run['kind']=='exam':
            assert {g.stage for g in gs.values()}=={4}
            assert v.query(run['id'],select(gs,'session'),'0')['tool']=='list'
        else:
            key=select(gs,'stream')
            assert [r['case'] for r in v.query(run['id'],key)]==['case0','case1']
            assert 'later' not in str(v.query(run['id'],key,'0'))
            assert v.query(run['id'],key,'0')['fields']['raw_answer']=='now'


def test_batch_picker_distinguishes_qa_pass_from_newer_preflight(tmp_path):
    batches = tmp_path/'project/artifacts/projects/version/batches'
    save(batches/'001/stage1.json', {'a': {'status':'failed'}})
    save(batches/'002/stage1.json', {'a': {'status':'ok','value':'reused'}, 'b': {'status':'ok'}})
    save(batches/'003/preflight.json', {'a': {'status':'ok'}})
    runs = Reviews(tmp_path).list()
    assert runs[0]['preflight'] and 'stage1' not in runs[0]
    assert next(r for r in runs if 'stage1' in r)['stage1'] == {'a':'ok','b':'ok'}
    assert runs[-1]['stage1'] == {'a':'failed'}
