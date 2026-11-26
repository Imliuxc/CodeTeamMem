"""One observer for the service. SQLite publishes complete scan transactions to all tabs."""
from contextlib import closing
from dataclasses import asdict
from fnmatch import fnmatchcase
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
import threading
import time
from uuid import uuid4

from .recordings import Recordings
from .review import Group, Reviews, pick, uid

DEFAULT_INTERVAL = 10


def scan_interval(value):
    seconds = float(value)
    if not math.isfinite(seconds) or not 0 < seconds <= threading.TIMEOUT_MAX:
        raise ValueError('scan interval must be positive, finite and within the system timer range')
    return seconds


def stamp(path):
    try:
        s = path.lstat()
        return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    except (FileNotFoundError, NotADirectoryError):
        return None


def dump(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'))


class Discovery(Reviews):
    """Cache catalog calculations with their actual directory and report dependencies."""
    def __init__(self, root):
        super().__init__(root)
        self.cache = {}
        self.stats = {}
        self.deps = {}
        self.hashes = {}

    def version(self,path):
        if path not in self.stats:
            self.stats[path] = stamp(path)
        return self.stats[path]

    def watch(self,path):
        self.deps[path] = self.version(path)

    def cached(self,key,fn):
        cached = self.cache.get(key)
        if cached and all(self.version(p)==v for p,v in cached[0].items()):
            return cached[1]
        self.deps = {}
        value = fn()
        self.cache[key] = self.deps.copy(),value
        return value

    def glob(self,base,pattern):
        def walk(path,parts):
            self.watch(path)
            if not path.is_dir() or path.is_symlink(): return
            head,*tail = parts
            if head=='**':
                yield from walk(path,tail)
                for child in path.iterdir():
                    if not child.is_symlink() and child.is_dir():
                        yield from walk(child,parts)
            else:
                children = (path/head,) if '*' not in head else (
                    p for p in path.iterdir() if fnmatchcase(p.name,head))
                for child in children:
                    if child.is_symlink(): continue
                    if tail: yield from walk(child,tail)
                    elif child.exists(): yield child
        return walk(base,pattern.split('/'))

    def exists(self,path):
        self.watch(path.parent)
        return path.exists()

    def is_file(self,path):
        self.watch(path.parent)
        return path.is_file()

    def is_dir(self,path):
        self.watch(path)
        return path.is_dir()

    def read(self,path):
        self.watch(path)
        return super().read(path)

    def file_hash(self,path):
        self.watch(path)
        version = self.version(path)
        cached = self.hashes.get(path)
        if cached is None or cached[0]!=version:
            cached = self.hashes[path] = version,super().file_hash(path)
        return cached[1]


class ScanIndex:
    def __init__(self, data_dir, datasets, interval=DEFAULT_INTERVAL):
        self.interval = scan_interval(interval)
        self.db = Path(data_dir)/'review.sqlite3'
        self.discovery = Discovery(datasets)
        self.reviews = Reviews(datasets)
        self.recordings = Recordings(datasets)
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.thread = None
        self.error = None
        self.instance = uuid4().hex
        with closing(self.connect()) as c, c:
            c.execute('PRAGMA journal_mode=WAL')
            c.executescript('''
                CREATE TABLE IF NOT EXISTS info(key TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS groups(id TEXT PRIMARY KEY, spec TEXT, sig TEXT,
                    entries TEXT, n INTEGER, scored INTEGER, offset INTEGER, revision INTEGER);
                CREATE TABLE IF NOT EXISTS lines(gid TEXT, i INTEGER, pos INTEGER, end INTEGER,
                    entry TEXT, digest TEXT, PRIMARY KEY(gid,i));
                CREATE TABLE IF NOT EXISTS recordings(id TEXT PRIMARY KEY, sig TEXT, summary TEXT, calls TEXT);
                CREATE TABLE IF NOT EXISTS changes(target TEXT PRIMARY KEY, seq INTEGER);
            ''')
            root = str(self.reviews.root)
            if self.info(c,'root',None)!=root:
                for table in ('info','groups','lines','recordings','changes'):
                    c.execute('DELETE FROM '+table)
                self.put(c,'root',root)

    def connect(self):
        return sqlite3.connect(self.db,timeout=10)

    @staticmethod
    def info(c,key,default=None):
        row = c.execute('SELECT body FROM info WHERE key=?',(key,)).fetchone()
        return json.loads(row[0]) if row else default

    @staticmethod
    def put(c,key,value):
        body = dump(value)
        return c.execute('''INSERT INTO info VALUES(?,?) ON CONFLICT(key) DO UPDATE SET
            body=excluded.body WHERE info.body!=excluded.body''',(key,body)).rowcount

    def scan(self):
        # Both the periodic worker and an initial/manual scan use this same gate.
        if not self.lock.acquire(blocking=False): return
        try:
            with closing(self.connect()) as c, c:
                self._collect(c)
            self.error = None
        except Exception as exc:
            self.error = f'{type(exc).__name__}: {exc}'
        finally:
            self.lock.release()

    def _collect(self,c):
        d = self.discovery
        d.stats.clear()
        changed, pending = set(), []
        runs = d.cached('runs',d.runs)
        old_groups = {r[0] for r in c.execute('SELECT id FROM groups')}
        latest = self.info(c,'scan',{})
        seq = latest.get('cursor',0)+1
        public = []
        prior_items = {r['id']:r for r in self.info(c,'runs',[])}
        for run in runs:
            rid = run['id']
            item = d.cached(('item',rid),lambda: d.list([run])[0])
            public.append(item)
            try:
                _,groups,summary = d.cached(('catalog',rid),lambda:d.catalog(rid,run))
                items,counts = [],{}
                for gid,g in groups.items():
                    key = rid+'/'+gid
                    old_groups.discard(key)
                    try:
                        rev,n,scored = self._group(c,key,g,seq)
                    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
                        pending.append(f'{g.path.name}: {type(exc).__name__}')
                        prev = c.execute('SELECT revision,n,scored FROM groups WHERE id=?',(key,)).fetchone()
                        if not prev: continue
                        rev,n,scored=prev
                    if rev==seq: changed.add(rid)
                    items.append(dict(id=gid,stage=g.stage,title=g.title,case=g.case,status=g.status,revision=rev))
                    if g.kind=='qa' and run['kind']=='project':
                        counts[g.case]=dict(total=n,scored=scored)
                reasons=[]
                batch=next((g for g in reversed(list(groups.values())) if g.kind=='batch'),None)
                if batch:
                    reasons=d.cached(('reasons',rid),lambda:list(dict.fromkeys(str(r['error'])
                        for r in d.read(batch.path).values() if r.get('error'))))
                if self.put(c,'overview/'+rid,dict(summary=summary,reasons=reasons,counts=counts,groups=items)):
                    changed.add(rid)
                self.put(c,'run/'+rid,{**run,'path':str(run['path'])})
            except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
                pending.append(f'{rid}: {type(exc).__name__}')
                if rid in prior_items:
                    public[-1] = prior_items[rid]
                old_groups={k for k in old_groups if not k.startswith(rid+'/')}
        if self.put(c,'runs',public): changed.add('runs')
        active={r['id'] for r in runs}
        for key, in c.execute("SELECT key FROM info WHERE key LIKE 'run/%'").fetchall():
            rid=key[4:]
            if rid not in active:
                c.execute('DELETE FROM info WHERE key IN (?,?)',(key,'overview/'+rid))
                for scope in ('item','catalog','reasons'):
                    d.cache.pop((scope,rid),None)
                changed.add(rid)
        for k in old_groups:
            c.execute('DELETE FROM groups WHERE id=?',(k,))
            c.execute('DELETE FROM lines WHERE gid=?',(k,))
            changed.add(k.split('/')[0])

        self._scan_recordings(c,changed,pending)
        for target in changed:
            c.execute('INSERT OR REPLACE INTO changes VALUES(?,?)',(target,seq))
        self.put(c,'scan',dict(cursor=seq if changed else seq-1,last_success=time.time() if not pending else
                               latest.get('last_success'),indexed_at=time.time() if changed else latest.get('indexed_at'),
                               pending=len(pending)))

    def _scan_recordings(self,c,changed,pending):
        d=self.discovery
        old_records={r[0] for r in c.execute('SELECT id FROM recordings')}
        paths=d.cached('recording_paths',lambda:sorted(d.glob(d.root,'**/qa_calibration_runs/*.json')))
        listed=[]
        for p in reversed(paths):
            rid=uid(p.relative_to(d.root));old_records.discard(rid)
            sig=dump([d.version(x) for x in (p,p.parents[1]/'run_info.json',p.parents[1]/'factory_state.json')])
            old=c.execute('SELECT sig,summary FROM recordings WHERE id=?',(rid,)).fetchone()
            if not old or old[0]!=sig:
                try:
                    report=self.recordings.report(d.safe(p))
                    summary=self.recordings.describe(rid,p,report)
                    calls=self.recordings.call_rows(report)
                    if stamp(p)!=d.version(p): raise ValueError('recording changed during scan')
                except (OSError,ValueError,TypeError,AttributeError) as exc:
                    pending.append(f'{p.name}: {type(exc).__name__}')
                    if old:
                        summary=json.loads(old[1])
                    else:
                        summary=dict(id=rid,path=str(p.relative_to(d.root)),case_id=p.parents[1].name,
                                     attempt=p.stem,error='Unreadable saved recording')
                        c.execute('INSERT INTO recordings VALUES(?,?,?,?)',(rid,'null',dump(summary),'[]'))
                        changed.add(rid)
                else:
                    c.execute('INSERT OR REPLACE INTO recordings VALUES(?,?,?,?)',(rid,sig,dump(summary),dump(calls)))
                    changed.add(rid)
            else: summary=json.loads(old[1])
            listed.append(pick(summary,('id','path','case_id','attempt','model','call_count','complete','passed','error')))
        for rid in old_records:
            c.execute('DELETE FROM recordings WHERE id=?',(rid,));changed.add(rid)
        if self.put(c,'recordings',listed): changed.add('recordings')

    def _group(self,c,key,g,revision):
        d=self.discovery
        path=g.path
        version=d.version(path)
        if version is None: raise FileNotFoundError(path)
        dep=[]
        if g.kind=='session': dep.append(d.version(path.parent/'candidate.patch'))
        if g.kind=='stream' and path.name=='public_stream.jsonl': dep.append(d.version(path.parent/'sources.json'))
        sig=dump([version,dep])
        prev=c.execute('SELECT sig,n,scored,offset,revision FROM groups WHERE id=?',(key,)).fetchone()
        if prev and sig==prev[0]: return prev[4],prev[1],prev[2]
        d.safe(path)
        spec=dump({**asdict(g),'path':str(path)})
        offset=scored=0
        if path.suffix=='.jsonl':
            old,dependencies=json.loads(prev[0]) if prev else ([],[])
            append=prev and tuple(old[:2])==version[:2] and version[2]>old[2] and dump(dep)==dump(dependencies)
            n,offset=(prev[1],prev[3]) if append else (0,0)
            # A partial line is read again next scan. Preserve prior rows on parse failure.
            with path.open('rb') as f:
                if append and n:
                    pos,end,digest = c.execute('SELECT pos,end,digest FROM lines WHERE gid=? AND i=?',(key,n-1)).fetchone()
                    f.seek(pos)
                    if sha256(f.read(end-pos)).hexdigest()!=digest:
                        append=False
                        n=offset=0
                f.seek(offset)
                rows=[]
                positions=[]
                for line in f:
                    if not line.endswith(b'\n'): break
                    end=offset+len(line)
                    if line.strip():
                        rows.append(json.loads(line));positions.append((offset,end,sha256(line).hexdigest()))
                    offset=end
                entries=d.entries(g,rows,n)
            if stamp(path)!=version: raise ValueError('file changed during scan')
            if not append: c.execute('DELETE FROM lines WHERE gid=?',(key,))
            c.executemany('INSERT INTO lines VALUES(?,?,?,?,?,?)',(
                (key,i+n,pos,end,dump(e),digest) for i,((pos,end,digest),e) in enumerate(zip(positions,entries))))
            n+=len(entries)
            body='[]'
        else:
            entries=d.entries(g)
            n=len(entries);scored=sum(r.get('outcome') in ('pass','model_wrong','parse_error') for r in entries)
            body=dump(entries)
            if stamp(path)!=version: raise ValueError('file changed during scan')
        c.execute('INSERT OR REPLACE INTO groups VALUES(?,?,?,?,?,?,?,?)',
                  (key,spec,sig,body,n,scored,offset,revision))
        return revision,n,scored

    def start(self):
        self.scan()
        def loop():
            while not self.stop_event.wait(self.interval):
                self.scan()
        self.thread=threading.Thread(target=loop,name='review-index',daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread: self.thread.join()

    def status(self,after):
        with closing(self.connect()) as c:
            c.execute('BEGIN')
            state=self.info(c,'scan',{'cursor':0,'last_success':None,'pending':0})
            changed=[r[0] for r in c.execute('SELECT target FROM changes WHERE seq>?',(after,))]
        return dict(state,changed=changed,interval=self.interval,instance=self.instance,error=self.error)

    def document(self,key):
        with closing(self.connect()) as c: value=self.info(c,key)
        if value is None: raise KeyError(key)
        return value

    def recording(self,rid,part=None,filters=None):
        with closing(self.connect()) as c:
            row=c.execute('SELECT sig,summary,calls FROM recordings WHERE id=?',(rid,)).fetchone()
        if not row: raise KeyError(rid)
        summary=json.loads(row[1])
        if summary.get('error'): raise ValueError('unreadable recording')
        if part is None: return summary
        if part=='calls':
            return [r for r in json.loads(row[2]) if all(r.get(k)==v for k,v in (filters or {}).items() if v)]
        path=self.reviews.safe(self.reviews.root/summary['path'])
        if list(stamp(path) or ())!=json.loads(row[0])[0]: raise ValueError('awaiting scan')
        return self.recordings.detail(self.reviews.read(path),int(part))

    def query(self,rid,gid,entry=None,turn=None,*,source_only=False):
        key=rid+'/'+gid
        with closing(self.connect()) as c:
            c.execute('BEGIN')
            row=c.execute('SELECT spec,sig,entries,n FROM groups WHERE id=?',(key,)).fetchone()
            if not row: raise KeyError(key)
            spec=json.loads(row[0]);path=Path(spec.pop('path'));g=Group(path=path,**spec)
            if entry is None:
                if path.suffix=='.jsonl':
                    return [json.loads(r[0]) for r in c.execute('SELECT entry FROM lines WHERE gid=? ORDER BY i',(key,))]
                return json.loads(row[2])
            run=self.info(c,'run/'+rid)
            run['path']=Path(run['path'])
            saved=json.loads(row[1])[0]
            self.reviews.safe(path)
            current=stamp(path)
            rows=None
            if path.suffix=='.jsonl':
                if not entry.isdecimal() or int(entry)>=row[3]: raise KeyError(entry)
                i=int(entry)
                if not current or tuple(saved[:2])!=current[:2] or current[2]<saved[2]:
                    raise ValueError('awaiting scan')
                # Only dialogue details need prior public context.
                start=0 if g.kind=='stream' else i
                rows=[None]*(i+1)
                with path.open('rb') as f:
                    for j,pos,end,digest in c.execute('SELECT i,pos,end,digest FROM lines WHERE gid=? AND i BETWEEN ? AND ? ORDER BY i',(key,start,i)):
                        f.seek(pos)
                        line=f.read(end-pos)
                        if sha256(line).hexdigest()!=digest: raise ValueError('awaiting scan')
                        rows[j]=json.loads(line)
            elif list(current or ())!=saved: raise ValueError('awaiting scan')
            return self.reviews.detail(run,g,entry,turn,source_only=source_only,rows=rows)
