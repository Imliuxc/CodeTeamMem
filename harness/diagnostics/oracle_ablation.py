"""Standalone answering diagnostic; never compiles inputs or invokes a Gate."""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

from .. import v2_qa

FLASH = 'deepseek-v4-1-flash-260910'
PRO = 'deepseek-v4-pro-ga-260813'
DIAGNOSTIC_REFERENCE_REPEATS = 3
DIAGNOSTIC_PRIOR_REPEATS = 10


def canonical_digest(value):
    """Bind JSON values without Python's bool/int equality coercion."""
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def configurations():
    return [dict(name=n, model=m, reasoning=r, single=s, native=t,
                 max_output_tokens=4096 if r else 512)
            for n,m,r,s,t in [
                ('1_baseline',FLASH,False,False,False),
                ('2_flash_reason',FLASH,True,False,False),
                ('2b_flash_native',FLASH,True,False,True),
                ('3_flash_single',FLASH,False,True,False),
                ('4_pro',PRO,False,False,False),
                ('5_pro_reason',PRO,True,False,False),
                ('5b_pro_native',PRO,True,False,True)]]


def load_project(version, case):
    compiled_dir = version/'stage1_compile'/case
    source = version/'stage2_inputs'/case
    paths = [compiled_dir/(n+'.json') for n in ('contexts','instances','skeleton','timeline')]
    paths += [source/(n+'.json') for n in ('domain','config')]
    values = {p.stem:json.loads(p.read_text()) for p in paths}
    project = SimpleNamespace(compiled={case:{k:values[k] for k in ('contexts','instances','skeleton','timeline')}},
        inputs={case:{'domain':values['domain']}}, config=copy.deepcopy(values['config']))
    project.config.setdefault('stage2', {})['reference_repeats'] = DIAGNOSTIC_REFERENCE_REPEATS
    project.config['prior_probe']['runs'] = DIAGNOSTIC_PRIOR_REPEATS
    return project, {str(p.relative_to(version)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def make_prompt(item, config):
    text = v2_qa.prompt(item)
    if not config['reasoning']:
        payload = json.loads(text)
        payload['instruction'] = ('依据公开说明、团队记录和当前观测回答；团队记录可能不完整或过时。'
            '仅输出指定 JSON，不要解释。输出必须是单个 JSON 对象，精确顶层形状为 {\"result\": {...}}，'
            '顶层只能有 result；result 必须是对象，以 snapshot.items 中全部实例 id 为键，每个 id 恰好一次，'
            '不得缺少或增加键；值必须是 JSON 整数（不能是布尔值、浮点数或字符串）。'
            '不得输出 Markdown、代码围栏、前后解释或其他包装。')
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)
    payload = json.loads(text)
    payload['instruction'] = ('依据公开说明、团队记录和当前观测回答；团队记录可能不完整或过时。'
        '先逐步推理，再把最终答案放在唯一的 <FINAL> 与 </FINAL> 块内，块后不能有其他文本。'
        '最终块内容必须是单个 JSON 对象，精确顶层形状为 {"result": {...}}，顶层只能有 result；'
        'result 必须是对象，以 snapshot.items 中全部实例 id 为键，每个 id 恰好一次，不得缺少或增加键；'
        '值必须是 JSON 整数（不能是布尔值、浮点数或字符串）；最终块内禁止 Markdown、代码围栏、解释或其他包装。')
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def final_text(raw, reasoning):
    if not reasoning:
        return raw, ''
    if raw.count('<FINAL>') != 1 or raw.count('</FINAL>') != 1:
        raise ValueError('exactly one FINAL block required')
    before, rest = raw.split('<FINAL>')
    final, after = rest.split('</FINAL>')
    if after.strip():
        raise ValueError('text after FINAL block')
    return final.strip(), before.strip()


def request_for(item, config):
    return dict(model=config['model'], input=[dict(role='user', content=make_prompt(item,config))],
        max_output_tokens=config['max_output_tokens'], temperature=item['temperature'], store=False,
        extra_body={'thinking':{'type':'enabled' if config['native'] else 'disabled'}})


class ResponsesTransport:
    def __init__(self):
        from openai import OpenAI
        self.client = OpenAI(api_key=os.environ.get('CODETEAMMEM_API_KEY') or os.environ.get('ARK_API_KEY') or os.environ.get('OPENAI_API_KEY'),
            base_url=os.environ.get('CODETEAMMEM_BASE_URL') or os.environ.get('OPENAI_BASE_URL'), max_retries=0, timeout=180)

    def __call__(self, request):
        return self.client.responses.create(**request).model_dump()


def write_new(path, value):
    with path.open('x') as handle:
        json.dump(value,handle,ensure_ascii=False,indent=2)


def output_text(response):
    return ''.join(c.get('text','') for o in response.get('output',[]) if o.get('type')=='message'
                   for c in o.get('content',[]) if c.get('type')=='output_text')


def usage_total(response):
    u=response.get('usage') or {}
    if any(type(u.get(k)) is not int or u[k]<0 for k in ('input_tokens','output_tokens','total_tokens')) or u['total_tokens'] != u['input_tokens']+u['output_tokens']:
        raise ValueError('missing/inconsistent measured usage')
    return u['total_tokens']


def summarize(records, planned):
    complete = len(records)==len(planned) and all(r['outcome'] in ('pass','model_wrong','parse_error') for r in records)
    denominator=sum(len(i['expected']) for i in planned)
    groups={(i['context'],i['repeat']) for i in planned}
    correct=sum(r.get('correct',0) for r in records)
    batch_correct=sum(all(r['outcome']=='pass' for r in records if (r['item']['context'],r['item']['repeat'])==g)
                      and sum(1 for r in records if (r['item']['context'],r['item']['repeat'])==g)==sum(1 for i in planned if (i['context'],i['repeat'])==g) for g in groups)
    tokens=sum(r.get('usage_tokens',0) for r in records)
    return dict(complete=complete, instance_correct=correct, instance_denominator=denominator,
        per_instance=correct/denominator if complete else None, batch_correct=batch_correct,
        batch_denominator=len(groups),batch_exact=batch_correct/len(groups) if complete else None,
        parse_error=sum(r['outcome']=='parse_error' for r in records), calls=len(records),
        total_tokens=tokens, mean_tokens_per_call=tokens/len(records) if records else None,
        per_context={c:dict(correct=sum(r.get('correct',0) for r in records if r['item']['context']==c),
          denominator=sum(len(i['expected']) for i in planned if i['context']==c),
          accuracy=sum(r.get('correct',0) for r in records if r['item']['context']==c)/sum(len(i['expected']) for i in planned if i['context']==c) if complete else None) for c,_ in sorted(groups)})


class Experiment:
    def __init__(self, project, case, out, provider, budget):
        # This standalone diagnostic has its own frozen sampling plan and must
        # not inherit the admission flow's reference sample size.
        project = copy.copy(project)
        project.config = copy.deepcopy(project.config)
        project.config.setdefault('stage2', {})['reference_repeats'] = DIAGNOSTIC_REFERENCE_REPEATS
        project.config['prior_probe']['runs'] = DIAGNOSTIC_PRIOR_REPEATS
        self.project,self.case,self.out,self.provider,self.budget=project,case,out,provider,budget
        self.spent=0
        self.records=[]
        self.results={}
        self.stopped=False

    def run(self, config, regime):
        planned=[]
        for item in v2_qa.items(self.project,self.case):
            if item['regime']!=regime: continue
            if config['single']:
                for order in item['snapshot']['items']:
                    single=copy.deepcopy(item)
                    single['snapshot']['items']=[order]
                    single['expected']={order['id']:item['expected'][order['id']]}
                    planned.append(single)
            else: planned.append(item)
        rows=[]
        for item in planned:
            if self.stopped: break
            request=request_for(item,config)
            bound=len(json.dumps(request,ensure_ascii=False).encode('utf-8'))+config['max_output_tokens']+1024
            row=dict(config=config['name'],regime=regime,item=item,request=request)
            number=len(self.records)
            write_new(self.out/f'{number:05d}_request.json',row)
            if self.spent+bound>self.budget:
                row.update(outcome='budget_stop'); self.stopped=True
            else:
                try:
                    response=self.provider(request)
                except Exception as exc:
                    row.update(outcome='env_error',error_type=type(exc).__name__,billing_unknown=True)
                    self.stopped=True
                else:
                    row['response']=response
                    try: row['usage_tokens']=usage_total(response)
                    except ValueError:
                        row.update(outcome='usage_error',billing_unknown=True); self.stopped=True
                    else:
                        self.spent+=row['usage_tokens']
                        raw=output_text(response)
                        row['raw_answer']=raw
                        row['native_reasoning']=[o for o in response.get('output',[]) if o.get('type')=='reasoning']
                        try:
                            final,reason=final_text(raw,config['reasoning'])
                            row.update(final_answer=final,reasoning_excerpt=reason[:2000])
                            answer=v2_qa.parse_json(final,item['expected'])
                            row.update(answer=answer,correct=sum(answer[k]==v for k,v in item['expected'].items()),outcome='pass' if answer==item['expected'] else 'model_wrong')
                        except (ValueError,TypeError): row.update(outcome='parse_error',correct=0,answer=None)
                        row['wrong_orders']=[dict(fields=o,expected=item['expected'][o['id']],answer=(row.get('answer') or {}).get(o['id']),outcome=row['outcome']) for o in item['snapshot']['items'] if row['outcome']=='parse_error' or (row.get('answer') or {}).get(o['id'])!=item['expected'][o['id']]]
                        if self.spent>self.budget:
                            row['outcome']='budget_overrun'; self.stopped=True
            write_new(self.out/f'{number:05d}_response.json',row)
            self.records.append(row); rows.append(row)
            print(json.dumps(dict(config=config['name'],regime=regime,call=len(rows),outcome=row['outcome'],spent=self.spent)),flush=True)
        result=summarize(rows,planned)
        self.results[config['name']+'/'+regime]=result
        write_new(self.out/(config['name']+'_'+regime+'_summary.json'),result)
        return result


def summarize_existing(out):
    """Replay immutable raw responses and validate their complete planned identities."""
    out=Path(out)
    manifest=json.loads((out/'manifest.json').read_text())
    version=out.parents[2]
    case=manifest.get('case','clawback_01')
    project,hashes=load_project(version,case)
    if hashes!=manifest['source_hashes']: raise ValueError('source hashes changed')
    configs=manifest['configs']
    if canonical_digest(configs)!=canonical_digest(configurations()): raise ValueError('configuration plan changed')
    by_name={c['name']:c for c in configs}
    records=[]
    response_paths=sorted(out.glob('*_response.json'))
    request_paths=sorted(out.glob('*_request.json'))
    if len(request_paths)!=len(response_paths): raise ValueError('unpaired raw request')
    for number,path in enumerate(response_paths):
        if path.name!=f'{number:05d}_response.json': raise ValueError('noncontiguous response IDs')
        row=json.loads(path.read_text())
        request=json.loads((out/f'{number:05d}_request.json').read_text())
        if any(canonical_digest(row[k])!=canonical_digest(request[k]) for k in ('config','regime','item','request')): raise ValueError('request/response mismatch')
        config=by_name[row['config']]
        if canonical_digest(row['request'])!=canonical_digest(request_for(row['item'],config)): raise ValueError('prompt differs from plan')
        if row['outcome'] not in ('pass','model_wrong','parse_error'): raise ValueError('incomplete/uncertain billing run')
        row['usage_tokens']=usage_total(row['response'])
        raw=output_text(row['response'])
        row['raw_answer']=raw
        row.pop('reasoning_excerpt',None)
        row.pop('final_answer',None)
        row['native_reasoning']=[o for o in row['response'].get('output',[]) if o.get('type')=='reasoning']
        try:
            final,reason=final_text(raw,config['reasoning'])
            row.update(final_answer=final,reasoning_excerpt=reason[:2000])
            answer=v2_qa.parse_json(final,row['item']['expected'])
            row.update(answer=answer,correct=sum(answer[k]==v for k,v in row['item']['expected'].items()),
                       outcome='pass' if answer==row['item']['expected'] else 'model_wrong',reasoning_excerpt=reason[:2000])
        except (ValueError,TypeError): row.update(answer=None,correct=0,outcome='parse_error')
        records.append(row)
    metrics={}
    def audit_group(config,regime):
        planned=[]
        for item in v2_qa.items(project,case):
            if item['regime']!=regime: continue
            if config['single']:
                for order in item['snapshot']['items']:
                    single=copy.deepcopy(item)
                    single['snapshot']['items']=[order]
                    single['expected']={order['id']:item['expected'][order['id']]}
                    planned.append(single)
            else: planned.append(item)
        selected=[r for r in records if r['config']==config['name'] and r['regime']==regime]
        if canonical_digest([r['item'] for r in selected])!=canonical_digest(planned): raise ValueError('missing/duplicate/out-of-plan calls: '+config['name']+'/'+regime)
        metrics[config['name']+'/'+regime]=summarize(selected,planned)
    for config in configs: audit_group(config,'oracle_rule')
    def rank(c):
        m=metrics[c['name']+'/oracle_rule']
        return (-m['per_instance'],-m['batch_exact'],m['mean_tokens_per_call'],c['name'])
    best=min((c for c in configs if c['model']==FLASH),key=rank)
    best_pro=min((c for c in configs if c['model']==PRO),key=rank)
    followups=list({c['name']:c for c in (configs[0],best)}.values())
    for config in followups:
        for regime in ('full_facts','prior_probe'): audit_group(config,regime)
    if set((r['config']+'/'+r['regime']) for r in records)!=set(metrics): raise ValueError('unexpected regimes')
    native={}
    for config in configs:
        if not config['native']: continue
        selected=[r for r in records if r['config']==config['name']]
        native[config['name']]=dict(parameter={'extra_body':{'thinking':{'type':'enabled'}}},
            responses=len(selected),reasoning_output_calls=sum(bool(r['native_reasoning']) for r in selected),
            reasoning_tokens=sum((((r['response'].get('usage') or {}).get('output_tokens_details') or {}).get('reasoning_tokens') or 0) for r in selected))
    total=sum(r['usage_tokens'] for r in records)
    if total>manifest['budget']: raise ValueError('budget exceeded')
    headroom={c['name']:metrics[c['name']+'/oracle_rule']['per_instance']-metrics[c['name']+'/prior_probe']['per_instance'] for c in followups}
    audit=dict(complete=True,source_hashes=hashes,total_tokens=total,calls=len(records),best_flash=best['name'],best_pro=best_pro['name'],metrics=metrics,native=native,headroom=headroom)
    lines=['# Oracle 配置诊断严格重放报告（非 Gate）','',
        '来源：本目录逐调用原始请求/响应与 manifest 所列输入快照；全部 compiled validation 订单纳入。oracle/full_facts 每情境 3 次、prior 每情境 10 次。严格解析 FINAL，parse_error 整调用所有订单计错。逐单 batch-exact 按情境×repeat 重组；缺失/重复/不匹配请求、未知计费拒绝完整汇总。同题订单和重复不视为独立样本。', '',
        '|配置/档位|逐实例|batch-exact|parse_error|A/B/C1/C2 正确/分母|平均 tokens/调用|总 tokens|',
        '|---|---|---|---|---|---|---|']
    for name,m in metrics.items():
        context='; '.join(f"{c}: {x['correct']}/{x['denominator']}={x['accuracy']:.2%}" for c,x in m['per_context'].items())
        lines.append(f"|{name}|{m['instance_correct']}/{m['instance_denominator']}={m['per_instance']:.2%}|{m['batch_correct']}/{m['batch_denominator']}={m['batch_exact']:.2%}|{m['parse_error']}|{context}|{m['mean_tokens_per_call']:.1f}|{m['total_tokens']}|")
    lines += ['',f"实测总用量 {total} tokens / {len(records)} 调用；最佳 flash={best['name']}；最佳 pro={best_pro['name']}。选择规则事先固定为 oracle micro→batch-exact→较低平均 tokens→名称。",'',
              'Headroom（实测差值）：'+json.dumps(headroom,ensure_ascii=False),'',
              '原生模式证据：'+json.dumps(native,ensure_ascii=False),'',
              '原生请求参数被接受与实际返回 reasoning 分开统计；未报告 reasoning_tokens 不等于未发生推理。']
    lines += ['', '## 最佳配置剩余错单（所有档位、逐次保留）','','|配置/档位|情境/repeat|字段|expected|answer/判分|推理摘录|','|---|---|---|---|---|---|']
    def cell(v): return json.dumps(v,ensure_ascii=False).replace('|','\\|').replace('\n','<br>')
    wrong_count=0
    for row in records:
        if row['config'] not in (best['name'],best_pro['name']): continue
        for order in row['item']['snapshot']['items']:
            expected=row['item']['expected'][order['id']]
            answer=(row.get('answer') or {}).get(order['id'])
            if row['outcome']!='parse_error' and answer==expected: continue
            wrong_count+=1
            excerpt=row.get('reasoning_excerpt') or json.dumps(row.get('native_reasoning',[]),ensure_ascii=False)[:1500]
            lines.append(f"|{row['config']}/{row['regime']}|{row['item']['context']}/{row['item']['repeat']}|{cell(order)}|{expected}|{answer} / {row['outcome']}|{cell(excerpt)}|")
    if not wrong_count: lines.append('无剩余错误。')
    m=metrics[best['name']+'/oracle_rule']; base=metrics[configs[0]['name']+'/oracle_rule']
    lines += ['',f"建议（基于当前样本的推断）：优先考虑 {best['name']}，oracle 实测 {m['per_instance']:.2%}，相对 baseline 总 tokens {m['total_tokens']/base['total_tokens']:.2f} 倍。token 不等同货币成本，未查询供应商单价。该选择在同一验证集上完成，不能推断留出泛化或稳定性。"]
    write_new(out/'replay_audit.json',audit)
    with (out/'REPORT_DETAIL.md').open('x') as handle: handle.write('\n'.join(lines)+'\n')
    return audit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',type=Path)
    parser.add_argument('--summarize-existing',type=Path)
    parser.add_argument('--case',default='clawback_01')
    parser.add_argument('--budget',type=int)
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if args.summarize_existing:
        summarize_existing(args.summarize_existing)
        return
    if args.version is None or args.budget is None: parser.error('--version and --budget required for new runs')
    if not 0<args.budget<=1500000: parser.error('budget must be in 1..1500000')
    project,hashes=load_project(args.version,args.case)
    out=args.version/'diagnostics'/'oracle_ablation'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    out.mkdir(parents=True,exist_ok=False)
    configs=configurations()
    write_new(out/'manifest.json',dict(diagnostic=True,gate=False,case=args.case,source_hashes=hashes,configs=configs,
        budget=args.budget,oracle_repeats=3,full_facts_repeats=3,prior_repeats=10,
        temperatures={'qa':project.config['qa']['temperature'],'prior':project.config['prior_probe']['temperature']},
        selection='oracle per_instance descending, batch_exact descending, mean_tokens ascending, name ascending'))
    print(str(out),flush=True)
    if not args.execute: return
    experiment=Experiment(project,args.case,out,ResponsesTransport(),args.budget)
    for config in configs:
        experiment.run(config,'oracle_rule')
        if experiment.stopped: break
    candidates=[c for c in configs if c['model']==FLASH and experiment.results.get(c['name']+'/oracle_rule',{}).get('complete')]
    best=min(candidates,key=lambda c:(-experiment.results[c['name']+'/oracle_rule']['per_instance'],-experiment.results[c['name']+'/oracle_rule']['batch_exact'],experiment.results[c['name']+'/oracle_rule']['mean_tokens_per_call'],c['name'])) if candidates else None
    if best and not experiment.stopped:
        for config in {c['name']:c for c in (configs[0],best)}.values():
            for regime in ('full_facts','prior_probe'):
                experiment.run(config,regime)
                if experiment.stopped: break
            if experiment.stopped: break
    result=dict(best_flash=best,metrics=experiment.results,total_tokens=experiment.spent,stopped=experiment.stopped)
    write_new(out/'results.json',result)
    lines=['# Oracle 回答配置诊断（非 Gate）','', '所有 compiled validation 订单纳入；parse_error 整调用计错；环境/预算/usage异常使配置不完整，不发布准确率。逐单调用按情境×repeat重组 batch-exact。最佳 flash 以 oracle micro、batch-exact、低 mean tokens 依次选择；属于同一验证集上的探索性选择。', '', '|配置/档位|逐实例|batch exact|parse_error|平均tokens|总tokens|情境正确/分母|','|---|---|---|---|---|---|---|']
    for name,m in experiment.results.items():
        lines.append(f"|{name}|{m['instance_correct']}/{m['instance_denominator']} ({m['per_instance']})|{m['batch_correct']}/{m['batch_denominator']} ({m['batch_exact']})|{m['parse_error']}|{m['mean_tokens_per_call']}|{m['total_tokens']}|{json.dumps(m['per_context'],ensure_ascii=False)}|")
    lines+=['','原生参数：Responses extra_body={"thinking":{"type":"enabled"}}；非原生为 disabled。是否返回 reasoning 证据见逐调用 response/output 与 usage。',f'总tokens：{experiment.spent}；best flash：{best}', '', '错误订单与推理摘录在每个 *_response.json 的 wrong_orders / reasoning_excerpt / native_reasoning；完整响应原样保留。']
    for c in (configs[0],best):
        if not c: continue
        oracle=experiment.results.get(c['name']+'/oracle_rule',{}).get('per_instance')
        prior=experiment.results.get(c['name']+'/prior_probe',{}).get('per_instance')
        if oracle is not None and prior is not None: lines.append(f"{c['name']} headroom = oracle − prior = {oracle-prior:.6f}（实测差值，非因果归因）。")
    lines += ['', '## 原生推理证据']
    for config in configs:
        if not config['native']: continue
        native=[r for r in experiment.records if r['config']==config['name']]
        accepted=sum('response' in r for r in native)
        reasoning_outputs=sum(bool(r.get('native_reasoning')) for r in native)
        reasoning_tokens=sum(((r.get('response',{}).get('usage') or {}).get('output_tokens_details') or {}).get('reasoning_tokens',0) or 0 for r in native)
        lines.append(f"{config['name']}: 返回响应 {accepted}/{len(native)}；含 reasoning output {reasoning_outputs}；报告 reasoning_tokens 合计 {reasoning_tokens}。未报告推理用量不证明未推理。")
    lines += ['', '## 错误订单（全量试次）', '', '|配置/档位|情境/repeat|字段|expected|answer|判分|推理摘录|', '|---|---|---|---|---|---|---|']
    def cell(value):
        return json.dumps(value,ensure_ascii=False).replace('|','\\|').replace('\n','<br>')
    for row in experiment.records:
        for wrong in row.get('wrong_orders',[]):
            excerpt=row.get('reasoning_excerpt') or json.dumps(row.get('native_reasoning',[]),ensure_ascii=False)[:1200]
            lines.append(f"|{row['config']}/{row['regime']}|{row['item']['context']}/{row['item']['repeat']}|{cell(wrong['fields'])}|{wrong['expected']}|{cell(wrong['answer'])}|{wrong['outcome']}|{cell(excerpt)}|")
    lines += ['', '建议依据实测准确率与 token 用量比较；供应商单价未纳入，tokens 不能直接等同货币成本。所选配置在同一 validation 上选优，需独立验证才能推断泛化。']
    with (out/'REPORT.md').open('x') as handle: handle.write('\n'.join(lines)+'\n')
    if experiment.stopped: raise SystemExit(2)


if __name__=='__main__': main()
