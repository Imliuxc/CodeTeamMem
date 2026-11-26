"""Index persisted construction artifacts. Only IDs from the catalog address evidence."""
from dataclasses import dataclass, replace
from functools import lru_cache
import json
from pathlib import Path
import re

from .recordings import CALL_FIELDS, DATASETS
from .review_diff import action, edit_evidence, sha

ANCHORS = {'B0':'无记忆', 'B1':'部分记忆', 'B2':'完整记忆'}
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
        runs = []
        for pattern, kind in [('*/artifacts/projects/*/batches/*','project'),
                              ('*/artifacts/projects/*/stage4_runs/*','exam'), ('*/cases/*','legacy')]:
            for p in self.glob(self.root,pattern):
                if p.resolve() != p or not self.is_dir(p): continue
                ds = p.relative_to(self.root).parts[0]
                if kind == 'legacy' and not any(self.exists(p/name) for name in
                        ('qa_calibration_runs','stage3_runs','coding_trials','stage4_runs','coding_calibration_runs')):
                    continue
                runs.append(dict(id=uid(p.relative_to(self.root)), dataset=ds, batch=p.name, kind=kind,
                                 version='' if kind=='legacy' else p.parent.parent.name, path=p))
        return sorted(runs,key=lambda r:(r['kind']!='legacy',r['batch']),reverse=True)

    def list(self,runs=None):
        items = []
        for r in (self.runs() if runs is None else runs):
            item = pick(r, ('id','dataset','batch','kind','version'))
            items.append(item)
            if r['kind'] != 'project':
                continue
            path = r['path']/'stage1.json'
            if self.is_file(path):
                try:
                    report = self.read(path)
                    if isinstance(report,dict) and report and all(isinstance(row,dict) for row in report.values()):
                        item['stage1'] = {case:row.get('status','unknown') for case,row in report.items()}
                except (OSError, ValueError):
                    pass  # An unreadable summary remains in the run list without a verdict.
            elif (r['path']/'preflight.json').is_file():
                item['preflight'] = True
        return items

    def catalog(self, rid, run=None):
        run = run or next((r for r in self.runs() if r['id']==rid), None)
        if run is None: raise KeyError(rid)
        p = run['path']
        groups = {}
        def add(stage,title,path,kind,case='',status=''):
            if path.resolve()!=path or not self.is_file(path): return
            g = Group(stage,title,path,kind,case,status)
            groups[uid((str(path.relative_to(self.root)),kind))] = g

        def exam(base, case=''):
            for path in sorted(self.glob(base,'*/*/coding/session.json') if case else self.glob(base,'*/*/*/coding.json')):
                parts = path.relative_to(base).parts
                add(4,' / '.join(parts[:-2] if case else parts[:-1])+' · Coding',path,'session',case or parts[1])
            for path in sorted(self.glob(base,'**/writes.jsonl')):
                add(4,' / '.join(path.relative_to(base).parts[:-1])+' · 实采写入',path,'writes',case)
            for path in sorted(self.glob(base,'**/result.json')):
                parts = path.relative_to(base).parts
                add(4,' / '.join(parts[:-1])+' · 判分',path,'result',case or parts[1])
            for path in sorted(self.glob(base,'**/qa_calls.json')):
                add(4,' / '.join(path.relative_to(base).parts[:-1])+' · QA',path,'calls')
            add(4,'本次模型调用',base/'model_calls.json','calls',case)
            add(4,'评测汇总',base/'summary.json','summary')
            add(4,'榜单',base/'leaderboard.json','summary',case)

        summary = ''
        if run['kind']=='legacy':
            case = p.name
            for q in sorted(self.glob(p,'qa_calibration_runs/*.json')):
                add(1,'QA 校准 · '+q.stem,q,'qa',case)
            add(2,'底座关键帧',p/'coding_evidence.json','frames',case)
            for q in sorted(self.glob(p,'coding_calibration_runs/*.json')):
                add(2,'校准批次 · '+q.stem,q,'calibration',case)
            for q in sorted(self.glob(p,'coding_calibration_runs/*_writes/*.jsonl')):
                add(2,q.parent.name+' / '+q.stem+' · 实采写入',q,'writes',case)
            for pattern in ('coding_pilots/*/session.json','coding_trials/*/*/session.json'):
                for q in sorted(self.glob(p,pattern)):
                    add(2,' / '.join(q.relative_to(p).parts[:-1]),q,'session',case)
            lockfile = p/'LOCKED.json'
            lock = self.read(lockfile) if self.is_file(lockfile) else {}
            for d in sorted(self.glob(p,'stage3_runs/*')):
                prefix = '尝试 '+d.name+' · '
                stream = d/'raw_stream.jsonl'
                gen = d/'generation.json'
                status = ''
                if (lock.get('status')=='LOCKED' and lock.get('stream')==str(stream.relative_to(p)) and
                    self.is_file(stream) and lock.get('frozen_hashes',{}).get(str(stream))==self.file_hash(stream)):
                    status='已人工锁定'
                elif self.is_file(d/'report.json'):
                    status=self.read(d/'report.json').get('status','')
                add(3,prefix+'沟通记录',stream if self.is_file(stream) else gen,'stream',case,status)
                add(3,prefix+'驳回记录',gen,'rejections',case)
                add(3,prefix+'生成与校验调用',d/'model_calls.json','calls',case)
                add(3,prefix+'验真结论',d/'report.json','report',case)
            add(3,'人工锁定记录',p/'LOCKED.json','lock',case)
            for d in sorted(self.glob(p,'stage4_runs/*')):
                old = set(groups)
                exam(d,case)
                for key in groups.keys()-old:
                    groups[key] = replace(groups[key],title=d.name+' · '+groups[key].title)
            last = max((g.stage for g in groups.values()),default=0)
            summary = f'单题历史归档 · 已有第 {last} 阶段产物'
        elif run['kind']=='exam':
            exam(p)
            summary = '第 4 阶段 · 已保存的评测记录'
        else:
            version = p.parent.parent
            # Mutable version-level outputs cannot be assigned across repeated batches.
            def exclusive(marker):
                others = list(self.glob(p.parent,'*/'+marker))
                return len(others)==1 and others[0].parent==p
            for marker,stage in [('stage1.json',1),('stage2.json',2),('preflight.json',2),
                                 ('history.json',3),('verify.json',3)]:
                path = p/marker
                if not self.is_file(path): continue
                add(stage,'准入自检' if marker=='preflight.json' else '批次结果 · '+path.stem,path,'batch')
                result = self.read(path)
                if not isinstance(result,dict): raise ValueError('invalid batch')
                passed = sum(r.get('status')=='ok' for r in result.values())
                summary = (f'停在第 {stage} 阶段' if passed<len(result) else f'第 {stage} 阶段已有结果')
                if marker=='preflight.json':
                    summary='Docker 准入自检 · '+f'{passed} / {len(result)} 题通过'
                if marker.startswith('stage'):
                    summary += f' · {len(result)} 道题，{passed} 道通过'
                for case,r in result.items():
                    if not re.fullmatch(r'[A-Za-z0-9_-]+',case): continue
                    base = version/'cases'/case
                    files = {'stage1.json':[('qa.json','QA 校准','qa')],
                             'stage2.json':[('preparation.json','底座自检','prep'),('coding.json','Coding 校准','calibration')],
                             'verify.json':[('verification.json','验真结果','report')]}.get(marker,[])
                    for file,title,kind in files:
                        bound = p/case/file
                        if not self.exists(bound) and exclusive(marker):
                            bound = base/file
                        add(stage,case+' · '+title,bound,kind,case,OUTCOMES.get(r.get('status'),r.get('status','')))
            for file,title,stage,kind in [('qa.json','QA 校准',1,'qa'),('coding.json','Coding 校准',2,'calibration'),
                                          ('preparation.json','底座自检',2,'prep')]:
                for q in sorted(self.glob(p,'*/'+file)):
                    if not any(g.path==q for g in groups.values()):
                        add(stage,q.parent.name+' · '+title,q,kind,q.parent.name)
            for q in sorted(self.glob(p,'*/coding_writes/*.jsonl')):
                add(2,q.stem+' · 实采写入',q,'writes',q.parents[1].name)
            add(3,'生成与校验调用',p/'generation.json','calls')
            if self.exists(p/'public_stream.jsonl') or exclusive('history.json') or (
                    self.exists(p/'generation.json') and len(list(self.glob(p.parent,'*/generation.json')))==1):
                stream = p/'public_stream.jsonl'
                if not self.exists(stream): stream = version/'public_stream.jsonl'
                if self.is_file(stream): add(3,'共同沟通记录',stream,'stream')
                else:
                    for q in sorted(self.glob(version,'acts/*.json')): add(3,'已落盘幕 '+q.stem,q,'stream')
                lock = version/'PROJECT_LOCKED.json'
                if self.is_file(stream) and self.is_file(lock) and (
                        self.read(lock).get('evidence',{}).get('public_sha256')==self.file_hash(stream)):
                    add(3,'项目人工锁定',lock,'lock')
            for q in sorted(self.glob(p,'*/qa_calls.json')): add(3,q.parent.name+' · 验真调用',q,'calls',q.parent.name)
        return run, groups, summary or '等待批次结果'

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
        if g.kind=='rejections': return v.get('rejections',[])
        if g.kind=='frames': return v.get('keyframes',[])
        if g.kind=='writes': return v
        if g.kind=='session': return v.get('log',[])
        if g.kind in ('qa','calls','calibration'): return v if isinstance(v,list) else v.get('records',[])
        if g.kind=='batch': return [dict(case=k,**r) for k,r in v.items()]
        return [v]

    def entries(self,g,rows=None,start=0):
        rows = self.rows(g) if rows is None else rows
        labels = {}
        if g.kind=='stream' and g.path.name=='public_stream.jsonl' and (g.path.parent/'sources.json').is_file():
            labels = {s['event_id']:s.get('case_id','') for s in self.read(g.path.parent/'sources.json')}
        elif g.kind=='stream' and g.path.parent.name=='acts':
            labels = {s['event_id']:s.get('case_id','') for s in self.read(g.path).get('sources',[])}
        entries = []
        for i,r in enumerate(rows,start):
            item = self.describe(g,r,i)
            item['case'] = labels.get(r.get('event_id'),g.case)
            entries.append(item)
        if g.kind=='session' and (g.path.parent/'candidate.patch').is_file():
            entries.append(dict(id='final',title='整个尝试 · 最终补丁',kind='最终补丁',case=g.case))
        return entries

    def describe(self,g,r,i):
        kind = g.kind
        title = g.title
        attrs = pick(r,('anchor','context','repeat','outcome','turn','role','act'))
        if kind in ('qa','calibration'):
            title = f"{ANCHORS.get(r.get('anchor'),r.get('anchor',''))} · 环境 {r.get('context','?')} · 第 {r.get('repeat','?')} 次"
        elif kind in ('session','writes'):
            tool = action(r).get('tool','未知操作')
            title = f"第 {r.get('turn',i+1)} 轮 · {tool}"
        elif kind=='stream':
            kind = r.get('kind','沟通')
            title = ' · '.join(filter(None,[f"第 {r['act']} 幕" if 'act' in r else '',r.get('role'),kind]))
        elif kind=='calls':
            prompt = r.get('prompt','')
            try: inp = json.loads(prompt)
            except (TypeError, ValueError): inp = {}
            view = (inp.get('view') or inp) if isinstance(inp,dict) else {}
            kind = '校验调用' if r.get('phase')=='verification' or isinstance(inp,dict) and 'statement' in inp and 'message' in inp else r.get('phase','调用')
            if kind=='generation':
                kind = '重新生成' if ('retry_feedback' in view or 'retry' in view) else '生成候选'
            title = f'调用 {i+1} · {kind}'
        elif kind=='rejections': title = f"第 {r.get('act','?')} 幕 · {r.get('speaker','')} · 驳回 {r.get('attempt',i+1)}"
        elif kind=='batch': title = r['case']+' · '+OUTCOMES.get(r.get('status'),r.get('status',''))
        elif kind=='frames': title = r.get('name','代码关键帧')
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
        if source_only:
            if turn is not None:
                if g.kind!='calibration' or not turn.isdecimal() or int(turn)>=len(r.get('log',[])): raise KeyError(turn)
                r=r['log'][int(turn)]
            # Allow only this row; reports containing other rounds are never passed through.
            fields=pick(r,(*CALL_FIELDS,'tool_result','tool_call_id','write_evidence','turn','kind','sequence',
                           'role','act','text','phase','name','git_diff','pytest','public_symbols','source',
                           'source_sha256','reason','speaker','attempt','status','passed','commit','error',
                           'approved_utc','approval','stream','rule','hits','case','accounted_tokens','value'))
            if g.kind=='result': fields.update(qa=pick(r.get('qa',{}),CALL_FIELDS),coding=pick(r.get('coding',{}),('outcome','reason','judge')))
            if g.kind=='summary': fields=r
            return dict(source=source,position=entry,turn=turn,record=fields)
        result = dict(source=source,position=entry,**self.describe(g,r,i))
        if g.kind in ('qa','calls'):
            result['fields'] = pick(r,(*CALL_FIELDS,'text','phase','provider_called','method'))
        elif g.kind=='calibration' and turn is None:
            result.update(fields=pick(r,('anchor','context','repeat','outcome','reason','error')),
                          turns=[self.describe(Group(g.stage,'',g.path,'session'),x,j) for j,x in enumerate(r.get('log',[]))])
        elif g.kind in ('calibration','session','writes'):
            sess = r if g.kind=='calibration' else {'log':rows} if g.kind=='writes' else self.read(g.path)
            if g.kind=='calibration':
                if not turn.isdecimal() or int(turn)>=len(sess.get('log',[])): raise KeyError(turn)
                r = sess['log'][int(turn)]
            if g.kind=='calibration':
                result.update(self.describe(Group(g.stage,'',g.path,'session'),r,int(turn)))
            result['fields'] = pick(r,(*CALL_FIELDS,'turn','tool_result','tool_call_id','progress','test_command'))
            a = action(r)
            result['tool'] = a.get('tool')
            if result['tool']=='write':
                folder=g.path.parent
                if g.kind=='calibration' and run['kind']=='legacy' and isinstance(sess.get('artifacts'),str):
                    candidate=Path(sess['artifacts'])
                    other=candidate/'session.json'
                    if (candidate.is_relative_to(run['path']) and other.is_file() and
                            self.read(other).get('log')==sess.get('log')):
                        folder=candidate
                result['diff'] = edit_evidence(r,sess,folder,run['path'],self.safe)
            if r is sess['log'][-1]:
                result['fields'].update(pick(sess,('judge','outcome','reason','smoke','error')))
        elif g.kind=='stream':
            result['fields'] = pick(r,('kind','act','sequence','role','text','event_id','source','source_sha256'))
            result['history'] = [pick(x,('role','kind','text')) for x in rows[:i] if x.get('kind')=='dialogue']
            if r.get('kind')=='git_diff': result['diff'] = dict(label='原始采集',patch=r.get('text',''))
            # Match only one identical utterance from the same speaker and act.
            calls = g.path.parent/'model_calls.json'
            if run['kind']=='project': calls=run['path']/'generation.json'
            if r.get('kind')=='dialogue' and calls.is_file():
                matches=[]
                for c in self.read(calls).get('records',[]):
                    try:
                        request=json.loads(c['prompt'])
                        if run['kind']=='project':
                            history=request.get('public_history',[])
                            if (c.get('phase')=='generation' and c.get('text')==r.get('text')
                                and request.get('speaker')==r.get('role') and len(history)==r.get('sequence')):
                                matches.append(c)
                            continue
                        message=json.loads(c.get('text',''))
                        view=json.loads(c['prompt']).get('view',{})
                        if (isinstance(message,dict) and message.get('text')==r.get('text') and
                            message.get('role')==r.get('role')==view.get('speaker') and view.get('act')==r.get('act')):
                            matches.append(c)
                    except (ValueError,TypeError,AttributeError,KeyError): continue
                if len(matches)==1:
                    result['fields'].update(prompt=matches[0]['prompt'],raw_answer=matches[0]['text'])
                    result['prompt_source']=str(calls.relative_to(self.root))
        elif g.kind=='frames':
            result['fields']=pick(r,('name','commit','pytest','tool_log'))
            if r.get('git_diff'): result['diff']=dict(label='关键帧原始补丁',patch=r['git_diff'])
        elif g.kind=='lock':
            result['fields']=pick(r,('status','approval','approved_utc','stream','review_digest'))
        elif g.kind=='result':
            result['fields']=dict(qa=pick(r.get('qa',{}),CALL_FIELDS),coding=pick(r.get('coding',{}),('outcome','reason','judge')),**pick(r,('context','repeat')))
            # A Stage 4 QA result can have a separate request log. Require a unique matching response.
            if run['kind']=='exam':
                calls=g.path.parent/'qa_calls.json'
            else:
                calls=g.path.parents[2]/'model_calls.json'
            if calls.is_file():
                data=self.read(calls)
                records=data if isinstance(data,list) else data.get('records',[])
                matches=[c for c in records if c.get('text')==r.get('qa',{}).get('raw_answer')
                         and 'prompt' in c and (run['kind']=='exam' or
                         (c.get('phase')=='qa' and c.get('method')==g.path.parents[1].name and
                          c.get('context')==r.get('context') and c.get('repeat')==r.get('repeat')))]
                if len(matches)==1:
                    result['fields'].update(prompt=matches[0]['prompt'],raw_answer=matches[0]['text'])
                    result['prompt_source']=str(calls.relative_to(self.root))
        elif g.kind=='report':
            result['fields']=pick(r,('status','passed','complete','stop_reason','regenerations','usage','groups'))
        elif g.kind=='prep':
            result['fields']=pick(r,('passed','checks','writable_paths','project_version'))
        else:
            result['fields']=r
        return result
