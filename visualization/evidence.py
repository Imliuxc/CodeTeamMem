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
    passed = obj(report.get('gate')).get('passed', report.get('passed'))
    if passed is True: return 'passed'
    if report.get('complete') is False or report.get('status') == 'evidence_insufficient': return 'evidence_insufficient'
    if passed is False: return 'failed'
    raw = str(state.get('status', '')).lower() if state.get('stage') == stage else ''
    if raw == 'running': return 'running'
    if raw in ('needs_human', 'budget_stop', 'env_error', 'evidence_insufficient'): return 'evidence_insufficient'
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
                if isinstance(e,OSError): self.cache.pop(path,None)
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
        return self.enrich_overview(versions)

    def qa(self, v, case):
        r = obj(self.read(self.casepath(v, case) / 'stage2_qa.json'))
        return obj(self.read(self.casepath(v, case) / 'stage2_report.json')) if r.get('availability') == 'missing' else r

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
                    reviews=reviews, config=config, report=self.report(v, case, 2), negative_control=qa.get('negative_control', {}), source=f'cases/{case}/stage2_qa.json')

    def call(self, v, case, ident, source=None):
        source_name = source or f'cases/{case}/stage2_qa.json'
        document = self.file(v, source) if source else self.qa(v, case)
        records = document if isinstance(document, list) else obj(document).get('records', [document] if isinstance(document,dict) and any(k in document for k in ('prompt','request','raw_answer')) else [])
        try:
            index = int(ident)
            if index < 0:
                raise ValueError('negative id')
            r = records[index]
        except (ValueError, IndexError):
            raise KeyError('call missing')
        item = obj(r.get('item'))
        expected = obj(item.get('expected'))
        answer, reason = parse_answer(r.get('raw_answer'), expected) if expected else (None, '未保存可用于逐笔判分的标准答案')
        instances = self.read(self.casepath(v, case, True) / 'instances.json')
        tags = {x['id']: x.get('points') for x in instances if isinstance(x, dict) and 'id' in x} if isinstance(instances, list) else {}
        orders = {x['id']: x for x in obj(item.get('snapshot')).get('items', []) if isinstance(x, dict) and 'id' in x}
        rows = [dict(id=k, fields=orders.get(k, MISSING), expected=value,
                     answer=answer.get(k) if answer is not None else None,
                     correct=(answer.get(k) == value and type(answer.get(k)) is type(value)) if answer is not None else False,
                     memory_points=tags.get(k, 'missing')) for k, value in expected.items()]
        return dict(id=ident, source=f'{source_name}#records/{index}',
                    record=r, parsed_result=answer, parse_reason=parse_reason_cn(reason), recorded_parse_reason=r.get('parse_error_reason'),
                    expected=expected, orders=rows, comparison_rule='严格解析最终答案；整条格式错则全部实例失败。记忆点是编译标签，不是因果归因。', **self.enrich_call(v, case, r, rows))

    def stage1(self, v, case):
        r = self.report(v, case, 1)
        compiled = obj(r.get('compile', r))
        checks = list(compiled.get('checks', []))
        checks.extend(obj(r.get('neutrality')).get('checks', []))
        answer = next((c.get('detail') for c in checks if c.get('name') == 'answer_space'), None)
        instances = self.read(self.casepath(v, case, True) / 'instances.json')
        counts = Counter(f"{x.get('set', 'missing')} / {x.get('context', 'missing')}" for x in instances if isinstance(x, dict)) if isinstance(instances, list) else {}
        return self.enrich_stage1(v, case, checks, instances, answer, counts, r)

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
                messages = []
                capture = False
                for line in lines:
                    if line.strip() == 'codex': capture = True; continue
                    if re.match(r'^(exec|thinking|user|tokens used)(?:$|\s)',line.strip()): capture = False
                    if capture and line.strip() and not re.search(r'reconnect|timeout|timed out|waiting for network|^exit=', line, re.I): messages.append(line.strip())
                signature = messages[-1] if messages else (old['signature'] if old else '')
                last = old['row']['last_meaningful'] if old and signature == old['signature'] else (st.st_mtime if messages else None)
                exit_match = re.fullmatch(r'exit=(-?\d+)', lines[-1].strip() if lines else '')
                model = re.search(r'(?:^model:\s*|(?:^|\s)-m\s+)([\w.:-]+)', header, re.M)
                row = dict(job=p.stem, status='finished' if exit_match else 'running', exit=int(exit_match[1]) if exit_match else None,
                           model=model[1] if model else None, lines=meaningful[-20:], last_meaningful=last,
                           updated=st.st_mtime, started=getattr(st, 'st_birthtime', st.st_mtime), latest_progress=messages[-1] if messages else old['row']['latest_progress'] if old else '日志尾部未找到助手进展消息', tail=tail, commits=re.findall(r'(?:commit|提交)[^\n]{0,40}?\b([0-9a-f]{7,40})\b', tail)[-20:], report=(p.with_suffix('.md').is_file()))
                self.job_cache[p] = dict(key=key, signature=signature, row=dict(row))
            if row['exit'] is None:
                row['status'] = 'unknown' if now - row['updated'] > 7200 else 'running'
            last = row['last_meaningful']
            row['stalled'] = (now - last >= 1800) if last is not None and row['status'] == 'running' else (None if last is None and row['status'] == 'running' else False)
            row['stall_basis'] = 'unknown after two hours without any log file change; stalled tracks observed meaningful tail change; initial mtime is provisional'
            rows.append(row)
        return {'jobs': sorted(rows, key=lambda x:x['updated'], reverse=True)}

    def job_text(self, name):
        if '/' in name or '\\' in name or name.startswith('.'):
            raise ValueError('invalid job')
        p = self.safe(self.root / 'reports' / 'codex_jobs' / (name + '.md'))
        return p.read_text(encoding='utf-8') if p.is_file() else 'missing'

    def enrich_overview(self, versions):
        from datetime import datetime
        for project in {r['project'] for r in versions}:
            ordered = [r for r in versions if r['project'] == project]
            for r in ordered:
                v = self.version(project, r['version'])
                stamps = [p.stat().st_mtime for p in self.paths(v, 'stage1_compile/*/timeline.json')]
                r['created'] = min(stamps) if stamps else getattr(v.stat(), 'st_birthtime', v.stat().st_mtime)
            ordered.sort(key=lambda r: (r['created'], r['version']))
            previous = None
            for n, r in enumerate(ordered, 1):
                v = self.version(project, r['version'])
                inputs = {str(p.relative_to(v / 'stage2_inputs')): self.read(p) for p in self.paths(v / 'stage2_inputs', '*/*.json')}
                changed = sorted(k for k in set(inputs) | set(previous or {}) if inputs.get(k) != (previous or {}).get(k)) if previous and inputs else []
                note = '首轮记录' if n == 1 else '、'.join(changed) if previous and inputs and changed else '已保存输入未变化（非完整指纹）' if previous and inputs else '输入清单未保存，无法确认'
                r.update(round=n, changed_files=changed, label=f"第 {n} 轮 · {datetime.fromtimestamp(r['created']).strftime('%Y-%m-%d %H:%M')} · 相比上一轮改了：{note}", change_basis='仅比较两轮均有的冻结输入快照；编译指纹未保存逐文件清单，不能推断完整输入变更。')
                previous = inputs
                done = tokens = 0; planned = 0; known = True; budgets = []
                reasons=[]
                for case in r['cases']:
                    q = self.qa(v, case['case']); records=q.get('records', [])
                    done += len(records); tokens += sum(x.get('usage_tokens', 0) or 0 for x in records)
                    den = q.get('denominators', {})
                    if den: planned += sum(x for x in den.values() if isinstance(x, int))
                    else: known = False
                    for stage in case['stages']:
                        reasons.extend(check_label(x) for x in stage['failed_checks'])
                        if stage['stage'] == (2 if records else r.get('current_stage')) and stage['budget'] is not None: budgets.append(stage['budget'])
                    for p in self.paths(v, 'stage2_reviews/*/attempt/report.json'):
                        review=obj(self.read(p)).get(case['case'], {})
                        findings=review.get('checks', {})
                        findings=findings.values() if isinstance(findings,dict) else findings
                        for finding in findings:
                            if isinstance(finding,dict) and (finding.get('passed') is False or finding.get('status')=='fail'):
                                reasons.append('设计审查：'+str(finding.get('finding',finding.get('reason','未提供原因')))[:250])
                r['progress'] = dict(done=done, planned=planned if known else None, tokens=tokens, budget=sum(budgets) if budgets and all(isinstance(x,(float,int)) for x in budgets) else None)
                r['failure_reason']='；'.join(dict.fromkeys(reasons)) or '尚未发现已记录的失败项'
        return {'versions': sorted(versions, key=lambda r:(r['created'],r['version']), reverse=True)}

    def enrich_stage1(self, v, case, checks, instances, answer, counts, report):
        base = self.casepath(v, case, True)
        timeline = self.read(base / 'timeline.json'); skeleton = self.read(base / 'skeleton.json')
        for c in checks:
            c['label'] = check_label(c.get('name'))
            c['explanation'] = CHECKS.get(c.get('name'), ('未提供中文说明', '此检查由编译器记录；判据详情见原始数据。'))[1]
        if isinstance(timeline,dict) and isinstance(skeleton,list):
            previous={}
            for row in timeline.get('versions', []):
                events=[e for e in skeleton if e.get('source')==row.get('source_event')]
                row['proposer']=next((e.get('role') for e in events if e.get('purpose')=='propose'),None)
                row['approver']=next((e.get('role') for e in events if e.get('purpose')=='approve'),None)
                row['changes']={k:val for k,val in row.get('state',{}).items() if previous.get(k)!=val}; previous=row.get('state',{})
        # Exact answer-space counts come from compiler enumeration, never from wrong paths alone.
        answer_rows={x['id']:x for sets in obj(answer).values() if isinstance(sets,dict) for ctx in sets.values() if isinstance(ctx,dict) for x in ctx.get('instances',[]) if isinstance(x,dict) and 'id' in x}
        if isinstance(instances,list):
            for row in instances:
                a=answer_rows.get(row.get('id'), {}) if isinstance(answer_rows,dict) else {}
                row['possible_answers']=a.get('count') if isinstance(a,dict) else a
        return dict(checks=checks, answer_space=answer or MISSING, instance_counts=dict(counts), report=report,
                    summary=dict(passed=sum(c.get('passed') is True for c in checks), total=len(checks), status='passed' if checks and all(c.get('passed') is True for c in checks) else 'failed' if checks else 'pending'),
                    timeline=timeline, skeleton=skeleton, contexts=self.read(base/'contexts.json'), instances=instances, wrong_paths=self.read(base/'wrong_paths.json'))

    def enrich_call(self,v,case,record,rows):
        instances=self.read(self.casepath(v,case,True)/'instances.json')
        byid={x['id']:x for x in instances} if isinstance(instances,list) else {}
        paths=self.read(self.casepath(v,case,True)/'wrong_paths.json')
        for row in rows:
            wrong=byid.get(row['id'],{}).get('wrong_answers',{})
            row['wrong_paths']=wrong
            matches=[k for k,val in wrong.items() if type(row['answer']) is type(val) and row['answer']==val]
            row['closest_wrong_path']='、'.join(obj(paths.get(k)).get('meaning', '已记录错误路径') for k in matches) if matches else '未匹配已记录错误路径'
        prompt=record.get('prompt',record.get('request'))
        try: data=json.loads(prompt) if isinstance(prompt,str) else prompt
        except ValueError: data=None
        blocks=[]
        def block(label,value):
            if value is not None: blocks.append(dict(label=label,text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2)))
        if isinstance(data,dict):
            for key,label in [('instruction','系统指令'),('entity_fields','字段说明'),('public_policy','公开政策'),('memory_text','团队记忆或给定规则')]: block(label,data.get(key))
            snap=obj(data.get('snapshot'));block('当前世界状态',snap.get('world'));block('订单快照',snap.get('items'));block('输出格式要求',data.get('output_schema'));block('本次问题',data.get('question'))
            if not blocks: block('无法分块的已保存请求',data)
        else: block('无法分块的已保存请求',prompt)
        return dict(prompt_blocks=blocks,model=record.get('model',self.qa(v,case).get('provider_model')),tokens=record.get('usage_tokens'),latency=record.get('latency',record.get('latency_seconds')))

CHECKS = {
 'premise_fallback_overrides_team_convention':('前提失效回退','确认公开前提失效时，相关属性回退到公开规则。'),
 'max_memory_points_per_event':('单事件信息量','检查每条历史事件显露的现行记忆点不超过配置上限。'),
 'single_role_insufficient':('单角色信息不足','枚举与单角色信息相容的方案，确认仍存在不同答案。'),
 'answer_space':('答案空间','枚举候选规则并统计每笔订单的不同答案数量。'),
 'entity_isolation':('订单隔离','检查历史、验证、问答和隐藏考试使用互不重叠的订单。'),
 'context_discrimination':('情境区分','检查情境变化能区分目标规则和错误路径。'),
 'wrong_path_discrimination':('错误路径区分','确认每种错误方案被足够数量的订单识别。'),
 'issue_neutral':('问题描述中立','检查公开问题文字没有偏向候选规则的提示。'),
 'unique_project_slots':('项目规则槽唯一','检查项目各题没有重复占用同一个规则槽。'),
 'neutrality_scan':('公开底座中立扫描','扫描公开代码和说明中禁止的提示词及解释性注释。'),
 'tests_base_neutral':('公开测试中立','确认全部候选实现都能通过公开基础测试。'),
 'prior_probe':('先验偏好检查','检查不给团队记忆时是否过度偏向团队方案。'),
 'negative_control_evidence':('负对照证据充分性','把未确定的格式错误按最有利情况计算上界，检查负对照仍达标。'),
 'codex_design_review':('设计审查','检查独立审阅的五项设计要求。'),
 'single_role':('单角色上限','检查各角色在每个情境的整批全对比例上限。'),
 'oracle_rule':('给定完整规则','检查直接给出正确规则后模型是否能可靠作答。'),
 'full_facts':('完整事实','检查完整事实是否足以支持正确作答。'),
 'headroom':('改进空间','检查完整规则和无记忆探针之间是否有足够准确率差距。'),
}

def check_label(name):
    return CHECKS.get(name, ('未命名检查（详见原始数据）', ''))[0]

CHECKS.update({
 'values_per_attribute_le_3':('属性候选数量','检查每个属性的候选值数量不超过配置上限。'),
 'candidate_combos_ge_3':('候选组合数量','检查合法的候选规则组合达到配置要求。'),
 'public_default_differs':('团队规则与默认不同','确认团队规则并非公开默认规则。'),
 'no_single_role_covers_any_point':('记忆点跨角色','检查每个记忆点需要的证据不被单个角色独占。'),
 'attribute_identifiability':('属性可识别','检查订单能区分每个实际生效属性的候选值。'),
 'per_context_single_role_insufficient':('逐情境单角色不足','逐个角色和情境枚举相容候选，验证仍有答案不同的方案。'),
 'every_version_observable':('历史版本可观察','检查每次规则演化都存在输出发生变化的订单。'),
 'every_wrong_path_caught':('错误路径可识别','检查每种错误路径至少被配置数量的订单捕获。'),
 'C_kinds_valid':('特殊情境类型','检查特殊情境使用已定义的前提失效或作用域变化类型。'),
 'C_variants_discriminating':('特殊情境区分力','检查特殊情境确实区分失效前提及过度回退等错误方案。'),
 'B_unchanged':('无关变化不改答案','确认无关世界状态变化不改变正确规则和答案。'),
 'instance_sets_disjoint':('四套订单隔离','检查历史、验证、问答和隐藏考试的订单编号互不重叠。'),
 'approve_only_by_pm_lead':('拍板权限','确认只有项目负责人拥有最终规则批准权限。'),
 'difficulty_within_limits':('难度限制','检查属性数、演化链和障碍数量在配置范围内。'),
 'unauthorized_dissent':('未授权异议','检查异议没有越权改变已批准规则。'),
 'context_limits':('情境数量限制','检查情境数量不超过配置上限。'),
 'roles_and_history':('角色及历史结构','检查团队角色、历史长度和事件结构符合配置要求。'),
})


def parse_reason_cn(reason):
    if reason is None: return None
    translations = {
      'exactly one FINAL block required':'必须且只能包含一个完整的最终答案块',
      'code fences forbidden':'最终答案不得使用代码围栏',
      'text after FINAL block':'最终答案块结束后仍有额外文字',
      'exact result object required':'答案必须包含唯一的结果对象，且不能增加其他顶层字段',
      'exact instance IDs required':'答案中的订单编号必须与本次订单集合完全一致',
      'integer values required':'每笔金额必须是整数，不能使用字符串、浮点数或布尔值',
    }
    if reason.startswith('duplicate key:'): return '答案存在重复字段或订单编号'
    return translations.get(reason, reason if any('\u4e00'<=c<='\u9fff' for c in reason) else '答案不是可接受的标准结构；具体解析信息见原始数据')
