"""Index persisted construction artifacts. Only IDs from the catalog address evidence."""
from dataclasses import dataclass, replace
from functools import lru_cache
import json
from pathlib import Path
import re

from .recordings import CALL_FIELDS, DATASETS, call_fields
from .review_diff import action, edit_evidence, sha

REGIMES = {'no_memory':'无记忆', 'oracle_rule':'Oracle 规则', 'full_facts':'完整事实', 'oracle_evidence':'Oracle 证据'}
OUTCOMES = {'ok':'通过', 'failed':'未通过', 'pass':'正确', 'model_wrong':'答案不符', 'parse_error':'格式错误'}


def pick(obj, keys):
    return {k:obj[k] for k in keys if k in obj}


def uid(path):
    return sha(str(path).encode())[:16]


@lru_cache(maxsize=12)
def load(path, version):
    if path.suffix == '.patch': return path.read_bytes().decode()
    if path.suffix == '.jsonl':
        return [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]
    return json.loads(path.read_bytes())


@dataclass(frozen=True)
class Group:
    stage: int
    title: str
    path: Path
    kind: str
    case: str = ''
    status: str = ''


class Reviews:
    def __init__(self, root=DATASETS):
        self.root = Path(root).resolve()

    def safe(self, path):
        # Never index a symlink, including an ancestor below the datasets root.
        if not path.is_relative_to(self.root) or path.resolve() != path:
            raise ValueError('invalid evidence path')
        return path

    def read(self, path):
        path = self.safe(path)
        st = path.stat()
        version = (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
        if st.st_size > 512*1024:
            return load.__wrapped__(path,version)
        return load(path,version)

    glob = staticmethod(Path.glob)
    is_file = staticmethod(Path.is_file)
    exists = staticmethod(Path.exists)
    is_dir = staticmethod(Path.is_dir)

    def file_hash(self,path):
        return sha(self.safe(path).read_bytes())

    def runs(self):
        runs=[]
        for pattern,kind in [('*/artifacts/*','project'),('*/artifacts/*/stage5_runs/*','exam')]:
            for p in self.glob(self.root,pattern):
                if p.resolve()!=p or not self.is_dir(p): continue
                if kind=='project' and not self.is_dir(p/'stage1_compile'): continue
                runs.append(dict(id=uid(p.relative_to(self.root)),dataset=p.relative_to(self.root).parts[0],
                                 batch=p.name,kind=kind,version=p.name if kind=='project' else p.parent.parent.name,path=p))
        return sorted(runs,key=lambda r:r['batch'],reverse=True)

    def list(self,runs=None):
        result=[]
        for r in self.runs() if runs is None else runs:
            item=pick(r,('id','dataset','batch','kind','version'))
            verdicts={}
            for report in self.glob(r['path'],'cases/*/stage2_report.json'):
                if report.resolve()!=report: continue
                try:
                    row=self.read(report)
                    verdicts[report.parent.name]='ok' if row.get('complete') is True and row.get('passed') is True else 'failed' if row.get('complete') is True else 'unknown'
                except (ValueError,OSError): verdicts[report.parent.name]='unknown'
            if verdicts: item['stage2']=verdicts
            result.append(item)
        return result

    def catalog(self,rid,run=None):
        run=run or next((r for r in self.runs() if r['id']==rid),None)
        if run is None: raise KeyError(rid)
        p=run['path'];groups={}
        def add(stage,title,path,kind,case=''):
            if path.resolve()!=path or not self.is_file(path): return
            groups[uid((str(path.relative_to(self.root)),kind))]=Group(stage,title,path,kind,case)
        if run['kind']=='exam':
            for file,kind in [('result.json','result'),('coding.json','session'),('writes.jsonl','writes'),('qa_calls.json','calls')]:
                for q in sorted(self.glob(p,'**/'+file)):
                    add(5,str(q.relative_to(p)),q,kind)
                    if kind=='result':
                        for condition in ('coding_hinted','coding_natural'):
                            add(5,str(q.relative_to(p))+' · '+condition,q,condition)
            add(5,'正式测量汇总',p/'summary.json','summary')
        else:
            for q in sorted(self.glob(p,'stage1_compile/*/*.json')):
                add(1,str(q.relative_to(p)),q,'summary',q.parent.name)
            for marker,stage in [('stage1_report.json',1),('stage2_report.json',2),('stage3_report.json',3)]:
                add(stage,'阶段报告',p/marker,'summary')
            for file,stage,kind in [('stage2_qa.json',2,'qa'),('stage2_report.json',2,'report'),
                                    ('stage3_report.json',3,'coding_trials'),('preflight.json',3,'prep'),
                                    ('verification.json',4,'report')]:
                for q in sorted(self.glob(p,'cases/*/'+file)):
                    add(stage,q.parent.name+' · '+file,q,kind,q.parent.name)
            for q in sorted(self.glob(p,'cases/*/coding_writes/*.jsonl')):
                add(3,q.stem+' · 实采写入',q,'writes',q.parents[1].name)
            add(4,'公共历史',p/'public_stream.jsonl','stream')
            add(4,'来源映射',p/'sources.json','summary')
            add(4,'人工锁定',p/'PROJECT_LOCKED.json','lock')
            for file,kind in [('render_audit.json','render'),('generation_calls.json','calls'),('render_verification_calls.json','calls')]:
                add(4,file,p/file,kind)
            for q in sorted(self.glob(p,'stage4*/*.json')):
                add(4,str(q.relative_to(p)),q,'calls' if 'calls' in q.name else 'report')
        last=max((g.stage for g in groups.values()),default=0)
        return run,groups,f'V2 · 已有第 {last} / 5 阶段产物'

    def overview(self,rid):
        run,groups,summary = self.catalog(rid)
        counts = {}
        for g in groups.values():
            if g.kind=='qa' and run['kind']=='project':
                try:
                    rows=self.rows(g)
                    counts[g.case]=dict(total=len(rows), scored=sum(r.get('outcome') in
                                        ('pass','model_wrong','parse_error') for r in rows))
                except (OSError,ValueError):
                    counts[g.case]=None
        reasons=[]
        batch=next((g for g in reversed(list(groups.values())) if g.kind=='batch'),None)
        if batch:
            reasons=list(dict.fromkeys(str(r['error']) for r in self.read(batch.path).values() if r.get('error')))
        return dict(summary=summary,reasons=reasons,counts=counts,groups=[dict(id=k,stage=g.stage,title=g.title,case=g.case,status=g.status,
            revision=g.path.stat().st_mtime_ns) for k,g in groups.items()])

    def rows(self,g):
        v = self.read(g.path)
        if g.kind=='stream':
            if isinstance(v,list): return v
            return v.get('public_stream',v.get('public',[]))
        if g.kind in ('coding_hinted','coding_natural'): return [v[g.kind]] if g.kind in v else []
        if g.kind=='render': return v.get('events',[])
        if g.kind=='writes': return v
        if g.kind=='session': return v.get('log',[])
        if g.kind=='qa': return [call_fields(r) for r in v.get('records',[])]
        if g.kind in ('calls','coding_trials'): return v if isinstance(v,list) else v.get('records',[])
        if g.kind=='batch': return [dict(case=k,**r) for k,r in v.items()]
        return [v]

    def entries(self,g,rows=None,start=0):
        rows = self.rows(g) if rows is None else rows
        labels = {}
        if g.kind=='stream' and g.path.name=='public_stream.jsonl' and (g.path.parent/'sources.json').is_file():
            sources = self.read(g.path.parent/'sources.json')
            if isinstance(sources,dict): sources=[dict(v,seq=int(k)) for k,v in sources.items()]
            labels = {s['seq']:s.get('case',s.get('case_id','')) for s in sources}
        entries = []
        for i,r in enumerate(rows,start):
            item = self.describe(g,r,i)
            item['case'] = labels.get(r.get('seq'),g.case)
            entries.append(item)
        if g.kind=='session' and (g.path.parent/'candidate.patch').is_file():
            entries.append(dict(id='final',title='整个尝试 · 最终补丁',kind='最终补丁',case=g.case))
        return entries

    def describe(self,g,r,i):
        kind = g.kind
        title = g.title
        attrs = pick(r,('regime','condition','attribution','context','repeat','outcome','turn','role','week','seq'))
        if kind in ('qa','coding_trials','coding_hinted','coding_natural'):
            title = f"{REGIMES.get(r.get('regime'),r.get('regime',''))} · 环境 {r.get('context','?')} · 第 {r.get('repeat','?')} 次"
        elif kind in ('session','writes'):
            tool = action(r).get('tool','未知操作')
            title = f"第 {r.get('turn',i+1)} 轮 · {tool}"
        elif kind=='stream':
            kind = r.get('kind','沟通')
            title = ' · '.join(filter(None,[f"第 {r['week']} 周" if 'week' in r else '',r.get('role'),kind]))
        elif kind=='calls':
            prompt = r.get('prompt','')
            try: inp = json.loads(prompt)
            except (TypeError, ValueError): inp = {}
            view = (inp.get('view') or inp) if isinstance(inp,dict) else {}
            kind = '校验调用' if r.get('phase')=='verification' or isinstance(inp,dict) and 'statement' in inp and 'message' in inp else r.get('phase','调用')
            if kind=='generation':
                kind = '重新生成' if ('retry_feedback' in view or 'retry' in view) else '生成候选'
            title = f'调用 {i+1} · {kind}'
        elif kind=='batch': title = r['case']+' · '+OUTCOMES.get(r.get('status'),r.get('status',''))
        return dict(id=str(i),title=title,kind=kind,**attrs)

    def query(self,rid,gid,entry=None,turn=None,*,source_only=False):
        run,groups,_ = self.catalog(rid)
        g = groups[gid]
        if entry is None: return self.entries(g)
        return self.detail(run,g,entry,turn,source_only=source_only)

    def detail(self,run,g,entry,turn=None,*,source_only=False,rows=None):
        source = str(g.path.relative_to(self.root))
        if entry=='final' and g.kind=='session':
            p = g.path.parent/'candidate.patch'
            return dict(source=str(p.relative_to(self.root)),label='整个尝试 · 最终补丁',
                        diff=dict(label='原始采集 · 最终补丁',patch=self.read(p)))
        rows = self.rows(g) if rows is None else rows
        if not entry.isdecimal() or int(entry)>=len(rows): raise KeyError(entry)
        i = int(entry)
        r = rows[i]
        if g.kind in ('coding_hinted','coding_natural'): g=replace(g,kind='coding_trials')
        if source_only:
            if turn is not None:
                if g.kind!='coding_trials' or not turn.isdecimal() or int(turn)>=len(r.get('log',[])): raise KeyError(turn)
                r=r['log'][int(turn)]
            # Allow only this row; reports containing other rounds are never passed through.
            fields=pick(r,(*CALL_FIELDS,'tool_result','tool_call_id','write_evidence','turn','kind','seq','week',
                           'role','text','phase','name','git_diff','pytest','public_symbols','source',
                           'source_sha256','reason','speaker','attempt','status','passed','commit','error',
                           'approved_utc','approval','stream','rule','hits','case','accounted_tokens','value'))
            if g.kind=='result': fields.update({condition:pick(r[condition],(*CALL_FIELDS,'per_point','reason')) for condition in ('qa_direct','coding_hinted','coding_natural') if condition in r})
            if g.kind=='summary': fields=r
            return dict(source=source,position=entry,turn=turn,record=fields)
        result = dict(source=source,position=entry,**self.describe(g,r,i))
        if g.kind in ('qa','calls'):
            result['fields'] = pick(r,(*CALL_FIELDS,'text','phase','provider_called','method'))
        elif g.kind=='coding_trials' and turn is None:
            result.update(fields=pick(r,('regime','condition','attribution','context','repeat','outcome','reason','error')),
                          turns=[self.describe(Group(g.stage,'',g.path,'session'),x,j) for j,x in enumerate(r.get('log',[]))])
        elif g.kind in ('coding_trials','session','writes'):
            sess = r if g.kind=='coding_trials' else {'log':rows} if g.kind=='writes' else self.read(g.path)
            if g.kind=='coding_trials':
                if not turn.isdecimal() or int(turn)>=len(sess.get('log',[])): raise KeyError(turn)
                r = sess['log'][int(turn)]
            if g.kind=='coding_trials':
                result.update(self.describe(Group(g.stage,'',g.path,'session'),r,int(turn)))
            result['fields'] = pick(r,(*CALL_FIELDS,'turn','tool_result','tool_call_id','progress','test_command'))
            a = action(r)
            result['tool'] = a.get('tool')
            if result['tool']=='write':
                folder=g.path.parent
                result['diff'] = edit_evidence(r,sess,folder,run['path'],self.safe)
            if r is sess['log'][-1]:
                result['fields'].update(pick(sess,('judge','outcome','reason','smoke','error')))
        elif g.kind=='stream':
            result['fields'] = pick(r,('kind','week','seq','role','text','event_id','source','source_sha256'))
            result['history'] = [pick(x,('role','kind','text')) for x in rows[:i] if x.get('kind')=='dialogue']
            if r.get('kind')=='git_diff': result['diff'] = dict(label='原始采集',patch=r.get('text',''))
            # Bind only a unique utterance with the exact V2 recent context.
            calls = g.path.parent/'generation_calls.json'
            if r.get('kind')=='dialogue' and calls.is_file():
                matches=[]
                for c in self.read(calls).get('records',[]):
                    try:
                        view=json.loads(c['prompt'])
                        if (c.get('text')==r.get('text') and view.get('role')==r.get('role')
                                and view.get('recent_turns')==rows[max(0,i-6):i]):
                            matches.append(c)
                    except (ValueError,TypeError,AttributeError,KeyError): continue
                if len(matches)==1:
                    result['fields'].update(prompt=matches[0]['prompt'],raw_answer=matches[0]['text'])
                    result['prompt_source']=str(calls.relative_to(self.root))
        elif g.kind=='lock':
            result['fields']=pick(r,('status','approval','approved_utc','stream','review_digest'))
        elif g.kind=='result':
            result['fields']=pick(r,('case','regime','attribution','context','repeat','retrieval_id','retrieval_support','oracle_rule_coding_ok'))
            result['fields']['conditions']={condition:pick(r[condition],(*CALL_FIELDS,'reason','judge','per_point','instance_denominator')) for condition in ('qa_direct','coding_hinted','coding_natural') if condition in r}
        elif g.kind=='render':
            result['fields']=pick(r,('case','event_id','passed','artifact','attempts'))
        elif g.kind=='report':
            result['fields']=pick(r,('status','passed','complete','stop_reason','regenerations','usage','groups'))
        elif g.kind=='prep':
            result['fields']=pick(r,('passed','checks','writable_paths','project_version'))
        else:
            result['fields']=r
        return result
