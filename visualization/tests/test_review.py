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


def project(tmp_path,name='v'):
    p=tmp_path/'dataset/artifacts'/name
    (p/'stage1_compile').mkdir(parents=True)
    return p


def test_batch_identity_counts_and_mutable_report(tmp_path):
    v=Reviews(tmp_path);version=project(tmp_path)
    qa={'records':[dict(regime='full_facts',context='C',repeat=1,prompt='verbatim',expected=['x'],raw_answer='[]',outcome='model_wrong',credentials='forbidden')]}
    path=save(version/'cases/sample/stage2_qa.json',qa);original=path.read_bytes()
    rid=v.list()[0]['id'];group=select(v.catalog(rid)[1],'qa')
    assert v.overview(rid)['summary']=='V2 · 已有第 2 / 5 阶段产物'
    assert v.overview(rid)['counts']=={'sample':{'total':1,'scored':1}}
    assert v.query(rid,group)[0]['title']=='完整事实 · 环境 C · 第 1 次'
    detail=v.query(rid,group,'0')
    assert detail['fields']['prompt']=='verbatim' and 'credentials' not in str(detail)
    assert v.query(rid,group,'0',source_only=True)['record']['raw_answer']=='[]'
    assert {g.stage for g in v.catalog(rid)[1].values()}=={2}
    other=project(tmp_path,'v2');save(other/'cases/sample/stage2_qa.json',{'records':[]})
    assert len(v.query(rid,group))==1 and path.read_bytes()==original


def test_incremental_call_and_symlink(tmp_path):
    p=project(tmp_path)/'cases/c/stage2_qa.json'
    save(p,{'records':[dict(prompt='a')]})
    v=Reviews(tmp_path);rid=v.list()[0]['id'];g=select(v.catalog(rid)[1],'qa')
    rev=v.overview(rid)['groups'][0]['revision']
    save(p,{'records':[dict(prompt='a'),dict(prompt='b')]})
    assert v.overview(rid)['groups'][0]['revision']!=rev
    assert len(v.query(rid,g))==2 and v.query(rid,g,'0')['fields']['prompt']=='a'
    with pytest.raises(KeyError):v.query(rid,g,'-1')
    p.unlink();p.symlink_to(Path(__file__))
    with pytest.raises(KeyError):v.query(rid,g,'0')


def test_stream_prefix_and_failed_generation(tmp_path):
    p=project(tmp_path)
    rows=[dict(seq=i,week=i+1,role='one',kind='dialogue',text=t) for i,t in enumerate(['now','later_private'])]
    (p/'public_stream.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
    save(p/'cases/c/verification.json',dict(status='FAILED',stop_reason='retry limit'))
    v=Reviews(tmp_path);rid=v.list()[0]['id'];gs=v.catalog(rid)[1];stream=select(gs,'stream')
    detail=v.query(rid,stream,'0')
    assert not detail['history'] and 'later_private' not in str(detail)
    assert v.query(rid,stream,'1')['history'][0]['text']=='now'
    msg=dict(phase='generation',prompt=json.dumps(dict(role='one',recent_turns=[])),text='now')
    save(p/'generation_calls.json',{'records':[msg]})
    assert v.query(rid,stream,'0')['fields']['prompt']==msg['prompt']
    save(p/'generation_calls.json',{'records':[msg,msg]})
    assert 'prompt' not in v.query(rid,stream,'0')['fields']
    save(p/'render_audit.json',dict(events=[dict(case='c',event_id='e',passed=False,attempts=[dict(error='rule')])]))
    gs=v.catalog(rid)[1]
    assert v.query(rid,select(gs,'render'),'0')['fields']['attempts'][0]['error']=='rule'

    assert v.query(rid,select(gs,'report'),'0')['fields']['stop_reason']=='retry limit'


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
    p=project(tmp_path)
    rows=[dict(seq=i,week=1,role='one',kind='dialogue',text=t) for i,t in enumerate(['now','later'])]
    (p/'public_stream.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
    save(p/'sources.json',{str(i):dict(event_id='e'+str(i),case='case'+str(i)) for i in range(2)})
    save(p/'stage5_runs/exam/system_x/c/A/1/result.json',dict(regime='system:x',attribution='grounding',qa_direct={'outcome':'pass'},coding_natural={'outcome':'model_wrong'}))
    v=Reviews(tmp_path)
    for run in v.list():
        gs=v.catalog(run['id'])[1]
        if run['kind']=='exam':
            assert {g.stage for g in gs.values()}=={5}
            detail=v.query(run['id'],select(gs,'result'),'0')['fields']
            assert detail['regime']=='system:x' and detail['attribution']=='grounding'
            assert detail['conditions']['coding_natural']['outcome']=='model_wrong'
        else:
            key=select(gs,'stream')
            assert [r['case'] for r in v.query(run['id'],key)]==['case0','case1']
            assert 'later' not in str(v.query(run['id'],key,'0'))


def test_batch_picker_distinguishes_qa_pass_from_newer_preflight(tmp_path):
    p=project(tmp_path)
    save(p/'cases/a/preflight.json',{'passed':True})
    v=Reviews(tmp_path);rid=v.list()[0]['id']
    assert 'stage2' not in v.list()[0]
    assert {g.stage for g in v.catalog(rid)[1].values()}=={3}
    save(p/'cases/a/stage2_qa.json',{'records':[{'outcome':'pass'}]})
    assert {g.stage for g in v.catalog(rid)[1].values()}=={2,3}


@pytest.mark.parametrize('damage',[None,'before','after','before_sha256','after_sha256'])
def test_captured_multi_file_multi_edit(tmp_path,damage):
    class Box:
        def sync_file(self,name): pass
    for name in ('x','y'): (tmp_path/name).write_text('old\n')
    rows=[]
    for name,text in [('x','one\n'),('y','middle\n'),('x','last\n')]:
        row={};capture_write(row,tmp_path/name,name,text,Box());rows.append(row)
    if damage: rows[2]['write_evidence'][damage]='tampered'
    result=edit_evidence(rows[2],{'log':rows},tmp_path,tmp_path,Reviews(tmp_path).safe)
    if damage: assert 'patch' not in result
    else:
        assert result['before']=='one\n' and result['after']=='last\n'
        assert result['label']=='写入实采' and result['patch']==patch('x','one\n','last\n')
    middle=edit_evidence(rows[1],{'log':rows},tmp_path,tmp_path,Reviews(tmp_path).safe)
    assert middle['before']=='old\n' and middle['after']=='middle\n'


def test_v2_nested_qa_item_and_condition_whitelist(tmp_path):
    p=project(tmp_path)
    qa={'case':'c','records':[dict(item=dict(regime='prior_probe',context='C1',repeat=2,expected={'x':1},secret='hidden'),prompt='raw',outcome='parse_error')]}
    save(p/'cases/c/stage2_qa.json',qa)
    from benchmark4.visualization.recordings import Recordings
    recordings=Recordings(tmp_path);rid=recordings.list()[0]['id']
    detail=recordings.call(rid,0)
    assert detail['regime']=='prior_probe' and detail['expected']=={'x':1}
    assert detail['repeat']==2 and 'secret' not in str(detail)
    assert recordings.summary(rid)['case_id']=='c'
    assert recordings.summary(rid)['cells'][0]['recorded']==1
    v=Reviews(tmp_path);run=v.list()[0]['id'];g=select(v.catalog(run)[1],'qa')
    assert v.query(run,g)[0]['regime']=='prior_probe'


def test_missing_write_capture_never_reconstructs(tmp_path):
    assert edit_evidence({}, {}, tmp_path, tmp_path, Reviews(tmp_path).safe)=={'label':'证据不足，无法核对本轮差异'}


def test_v2_coding_raw_turns_are_available(tmp_path):
    p=project(tmp_path)
    row=dict(regime='oracle_rule',context='A',repeat=1,log=[dict(turn=1,raw_answer='{"tool":"list"}',tool_result={'content':'file.py'})])
    save(p/'cases/c/stage3_report.json',dict(records=[row]))
    save(p/'stage5_runs/exam/oracle_rule/c/A/1/result.json',dict(regime='oracle_rule',coding_natural=row))
    v=Reviews(tmp_path)
    for run in v.list():
        gs=v.catalog(run['id'])[1]
        g=select(gs,'coding_natural' if run['kind']=='exam' else 'coding_trials')
        assert v.query(run['id'],g,'0')['turns'][0]['title']=='第 1 轮 · list'
        detail=v.query(run['id'],g,'0','0')
        assert detail['tool']=='list' and detail['fields']['tool_result']=={'content':'file.py'}
