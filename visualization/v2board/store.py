"""Read-only evidence projections; all caches are process-local."""
import json
import re
import threading
import time
from collections import Counter
from pathlib import Path

LABELS = ['设计编译', 'QA 设计验证', 'Coding 可判性', '历史生成与验真', '正式测量']
MISSING = {'availability': 'missing'}


def obj(value):
    return value if isinstance(value, dict) else {}


def parse_answer(raw, expected):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError('duplicate key: ' + k)
            result[k] = v
        return result
    try:
        if not isinstance(raw, str) or raw.count('<FINAL>') != 1 or raw.count('</FINAL>') != 1:
            raise ValueError('exactly one FINAL block required')
        if '```' in raw:
            raise ValueError('code fences forbidden')
        _, rest = raw.split('<FINAL>')
        final, after = rest.split('</FINAL>')
        if after.strip():
            raise ValueError('text after FINAL block')
        data = json.loads(final, object_pairs_hook=pairs)
        if not isinstance(data, dict) or set(data) != {'result'} or not isinstance(data['result'], dict):
            raise ValueError('exact result object required')
        answer = data['result']
        if set(answer) != set(expected):
            raise ValueError('exact instance IDs required')
        if any(type(v) is not int for v in answer.values()):
            raise ValueError('integer values required')
        return answer, None
    except (ValueError, TypeError) as e:
        return None, str(e)


def status(report, state=None, stage=None):
    report, state = obj(report), obj(state)
    raw = str(state.get('status', '')).lower() if state.get('stage') == stage else ''
    # Explicit active state takes precedence; never infer successful earlier stages.
    if raw in ('running', 'failed', 'evidence_insufficient'):
        return raw
    if raw in ('needs_human', 'budget_stop', 'env_error'):
        return 'evidence_insufficient'
    if raw in ('awaiting_review', 'gate'):
        return 'gate'
    if report.get('complete') is False or report.get('status') == 'evidence_insufficient':
        return 'evidence_insufficient'
    passed = obj(report.get('gate')).get('passed', report.get('passed'))
    if passed is False:
        return 'failed'
    if passed is True:
        return 'gate' if state.get('stage') == stage and state.get('gate') else 'passed'
    if raw in ('passed', 'locked', 'completed'):
        return 'passed'
    return 'pending'


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.cache = {}
        self.job_cache = {}
        self.lock = threading.RLock()
        self.reads = 0

    def safe(self, path):
        path = Path(path)
        try:
            rel = path.relative_to(self.root)
        except ValueError:
            raise ValueError('outside repository')
        if any(p.startswith('.') for p in rel.parts):
            raise ValueError('hidden paths forbidden')
        current = self.root
        for part in rel.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError('symlinks forbidden')
        if not path.resolve().is_relative_to(self.root):
            raise ValueError('outside repository')
        return path

    def read(self, path):
        path = self.safe(path)
        with self.lock:
            try:
                st = path.stat()
                key = (st.st_mtime_ns, st.st_size)
                if path in self.cache and self.cache[path][0] == key:
                    return self.cache[path][1]
                self.reads += 1
                value = json.loads(path.read_text(encoding='utf-8'))
                self.cache[path] = (key, value)
                return value
            except (OSError, ValueError) as e:
                value = dict(MISSING, reason=type(e).__name__)
                if 'key' in locals():
                    self.cache[path] = (key, value)
                return value

    def paths(self, base, pattern):
        result = []
        for p in base.glob(pattern):
            try:
                self.safe(p)
                result.append(p)
            except (ValueError, OSError):
                pass
        return result

    def version(self, project, version):
        if any(not v or v in ('.', '..') or '/' in v or '\\' in v for v in (project, version)):
            raise ValueError('invalid identifier')
        return self.safe(self.root / 'datasets' / project / 'artifacts' / version)

    def casepath(self, v, case, compiled=False):
        if not case or '/' in case or '\\' in case or case.startswith('.'):
            raise ValueError('invalid case')
        return self.safe(v / ('stage1_compile' if compiled else 'cases') / case)

    def report(self, v, case, n):
        if n == 1:
            project = obj(self.read(v / 'stage1_report.json'))
            r = obj(project.get(case))
            return r or obj(self.read(self.casepath(v, case, True) / 'static_check.json'))
        r = self.read(self.casepath(v, case) / f'stage{n}_report.json')
        if obj(r).get('availability') == 'missing':
            r = obj(self.read(v / f'stage{n}_report.json'))
            r = r.get(case, r)
        return obj(r)

    def overview(self):
        versions = []
        for v in self.paths(self.root / 'datasets', '*/artifacts/*'):
            if not v.is_dir() or not (v / 'stage1_compile').is_dir():
                continue
            state = obj(self.read(v / 'state.json'))
            cases = sorted({p.name for folder in ('stage1_compile', 'cases')
                            for p in self.paths(v / folder, '*') if p.is_dir()})
            rows, updated = [], v.stat().st_mtime
            for case in cases:
                stages = []
                config = obj(self.read(v / 'stage2_inputs' / case / 'config.json'))
                for n, label in enumerate(LABELS, 1):
                    r = self.report(v, case, n)
                    if n == 1 and 'compile' in r:
                        r = dict(r, passed=all(obj(x).get('passed') is True for x in r.values() if isinstance(x, dict)))
                    stages.append(dict(stage=n, label=label, status=status(r, state, n),
                                       availability=r.get('availability', 'present'),
                                       failed_checks=obj(r.get('gate')).get('failed_checks', [c.get('name') for c in r.get('checks', []) if isinstance(c, dict) and c.get('passed') is False]),
                                       tokens=r.get('budget_accounted_tokens'),
                                       budget=r.get('budget', r.get('token_budget', obj(config.get('budgets')).get(f'stage{n}'))),
                                       budget_basis='recorded limit or frozen config; CLI cap may be unknown',
                                       source=(f'stage1_report.json or stage1_compile/{case}/static_check.json' if n == 1 else f'cases/{case}/stage{n}_report.json or stage{n}_report.json')))
                rows.append(dict(case=case, stages=stages))
            # stat only: never load QA records on overview polling.
            for p in self.paths(v, '**/*.json'):
                try:
                    updated = max(updated, p.stat().st_mtime)
                except OSError:
                    pass
            versions.append(dict(project=v.parent.parent.name, version=v.name, updated=updated,
                                 current_stage=state.get('stage'), state=state, cases=rows))
        return {'versions': sorted(versions, key=lambda r: (r['updated'], r['version']), reverse=True)}

    def qa(self, v, case):
        return obj(self.read(self.casepath(v, case) / 'stage2_qa.json'))

    def stage2(self, v, case):
        qa = self.qa(v, case)
        cells = []
        for i, r in enumerate(qa.get('records', [])):
            item = obj(r.get('item'))
            cells.append(dict(id=str(i), item_id=item.get('item_id'), regime=item.get('regime', 'missing'),
                              context=item.get('context', 'missing'), repeat=item.get('repeat'),
                              outcome=r.get('outcome', 'missing')))
        config = obj(self.read(v / 'stage2_inputs' / case / 'config.json'))
        contexts = obj(self.read(self.casepath(v, case, True) / 'contexts.json'))
        skeleton = self.read(self.casepath(v, case, True) / 'skeleton.json')
        roles = sorted({x.get('role') for x in skeleton if isinstance(x, dict) and x.get('role')}) if isinstance(skeleton, list) else []
        planned = {'prior_probe': obj(config.get('prior_probe')).get('runs'),
                   'full_facts': obj(config.get('qa')).get('repeats'),
                   'oracle_rule': obj(config.get('qa')).get('repeats')}
        planned.update({f'single_role:{role}': obj(config.get('stage2')).get('single_role_repeats') for role in roles})
        observed = {(c['regime'], c['context'], c['repeat']) for c in cells}
        if 'availability' not in contexts:
            for regime, repeats in planned.items():
                if type(repeats) is int and 0 <= repeats <= 10000:
                    for context in contexts:
                        for repeat in range(repeats):
                            if (regime, context, repeat) not in observed:
                                cells.append(dict(id=None, regime=regime, context=context, repeat=repeat, outcome='missing'))
        reviews = []
        for p in sorted(self.paths(v, 'stage2_reviews/*/attempt/report.json'), key=lambda p:p.stat().st_mtime, reverse=True):
            review = obj(self.read(p)).get(case)
            if review:
                reviews.append({'source': str(p.relative_to(v)), 'review': review})
        return dict(availability=qa.get('availability', 'present'), cells=cells,
                    metrics=qa.get('metrics', MISSING), denominators=qa.get('denominators', MISSING),
                    per_context_metrics=qa.get('per_context_metrics', MISSING),
                    prior={k: val for k, val in obj(qa.get('prior_probe')).items() if k != 'answers'},
                    gate=qa.get('gate', MISSING), qa_gate=qa.get('qa_gate', MISSING),
                    reviews=reviews, source=f'cases/{case}/stage2_qa.json')

    def call(self, v, case, ident):
        records = self.qa(v, case).get('records', [])
        try:
            index = int(ident)
            if index < 0:
                raise ValueError('negative id')
            r = records[index]
        except (ValueError, IndexError):
            raise KeyError('call missing')
        item = obj(r.get('item'))
        expected = obj(item.get('expected'))
        answer, reason = parse_answer(r.get('raw_answer'), expected)
        instances = self.read(self.casepath(v, case, True) / 'instances.json')
        tags = {x['id']: x.get('points') for x in instances if isinstance(x, dict) and 'id' in x} if isinstance(instances, list) else {}
        orders = {x['id']: x for x in obj(item.get('snapshot')).get('items', []) if isinstance(x, dict) and 'id' in x}
        rows = [dict(id=k, fields=orders.get(k, MISSING), expected=value,
                     answer=answer.get(k) if answer is not None else None,
                     correct=(answer.get(k) == value and type(answer.get(k)) is type(value)) if answer is not None else False,
                     memory_points=tags.get(k, 'missing')) for k, value in expected.items()]
        return dict(id=ident, source=f'cases/{case}/stage2_qa.json#records/{index}',
                    record=r, parsed_result=answer, parse_reason=reason, recorded_parse_reason=r.get('parse_error_reason'),
                    expected=expected, orders=rows, comparison_rule='严格 FINAL 解析；整条格式错则全部实例失败。points 为编译标签，非因果归因。')

    def stage1(self, v, case):
        r = self.report(v, case, 1)
        compiled = obj(r.get('compile', r))
        checks = list(compiled.get('checks', []))
        checks.extend(obj(r.get('neutrality')).get('checks', []))
        answer = next((c.get('detail') for c in checks if c.get('name') == 'answer_space'), None)
        instances = self.read(self.casepath(v, case, True) / 'instances.json')
        counts = Counter(f"{x.get('set', 'missing')} / {x.get('context', 'missing')}" for x in instances if isinstance(x, dict)) if isinstance(instances, list) else {}
        return dict(checks=checks, answer_space=answer or MISSING, instance_counts=dict(counts), report=r)

    def files(self, v):
        result = []
        for p in self.paths(v, '**/*'):
            if p.is_file():
                st = p.stat()
                result.append(dict(name=str(p.relative_to(v)), size=st.st_size, mtime=st.st_mtime))
        return {'files': sorted(result, key=lambda x:x['name'])}

    def file(self, v, name):
        p = self.safe(v / name)
        if not p.is_relative_to(v) or p.suffix != '.json':
            raise ValueError('only artifact JSON allowed')
        return self.read(p)

    def jobs(self, now=None):
        now = time.time() if now is None else now
        rows = []
        for p in self.paths(self.root / 'reports' / 'codex_jobs', '*.log'):
            st = p.stat()
            key = (st.st_mtime_ns, st.st_size)
            old = self.job_cache.get(p)
            if old and old['key'] == key:
                row = dict(old['row'])
            else:
                with p.open('rb') as f:
                    header = f.read(4096).decode('utf-8', errors='replace')
                    f.seek(max(0, st.st_size - 32768))
                    tail = f.read(32768).decode('utf-8', errors='replace')
                lines = tail.splitlines()
                if st.st_size > 32768:
                    lines = lines[1:]
                meaningful = [line for line in lines if line.strip() and not re.search(r'Reconnecting|waiting for network|timed out', line, re.I)]
                signature = meaningful[-1] if meaningful else (old['signature'] if old else '')
                last = old['row']['last_meaningful'] if old and signature == old['signature'] else (st.st_mtime if meaningful else None)
                exit_match = re.fullmatch(r'exit=(-?\d+)', next((x.strip() for x in reversed(lines) if x.strip()), ''))
                model = re.search(r'(?:^model:\s*|(?:^|\s)-m\s+)([\w.:-]+)', header, re.M)
                row = dict(job=p.stem, status='finished' if exit_match else 'running', exit=int(exit_match[1]) if exit_match else None,
                           model=model[1] if model else None, lines=meaningful[-20:], last_meaningful=last,
                           updated=st.st_mtime, report=(p.with_suffix('.md').is_file()))
                self.job_cache[p] = dict(key=key, signature=signature, row=dict(row))
            last = row['last_meaningful']
            row['stalled'] = (now - last >= 1800) if last is not None and row['status'] == 'running' else (None if last is None and row['status'] == 'running' else False)
            row['stall_basis'] = 'observed meaningful tail change; initial mtime is provisional; unseen history unknown'
            rows.append(row)
        return {'jobs': sorted(rows, key=lambda x:x['updated'], reverse=True)}

    def job_text(self, name):
        if '/' in name or '\\' in name or name.startswith('.'):
            raise ValueError('invalid job')
        p = self.safe(self.root / 'reports' / 'codex_jobs' / (name + '.md'))
        return p.read_text(encoding='utf-8') if p.is_file() else 'missing'
