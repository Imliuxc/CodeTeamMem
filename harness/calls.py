"""Shared budgeted provider calls and usage evidence."""
import json
from .common import write

class BudgetedCalls:
    def __init__(self, provider, tokenizer, guard, qa_config, output=None):
        self.provider,self.tokenizer,self.guard=provider,tokenizer,guard
        self.cfg,self.output,self.records=dict(qa_config),output,[]

    def call(self, payload, *, phase, max_output=None):
        prompt=json.dumps(payload,ensure_ascii=False,sort_keys=True)
        row={'phase':phase,'prompt':prompt};self.records.append(row)
        measured={}
        def tracked(text,*,max_output):
            row['provider_called']=True
            result=self.provider(text,max_output=max_output);measured.update(result);return result
        try:
            raw=self.guard.call(tracked,prompt,tokenizer=self.tokenizer,
                max_output=max_output or self.cfg['max_output_tokens'],
                prompt_overhead=self.cfg['prompt_overhead_tokens'],truncate=False)
            row.update(measured);return raw
        except Exception as exc:
            row.update(measured,error=type(exc).__name__);raise
        finally:
            if self.output:write(self.output,{'records':self.records,'budget_accounted_tokens':self.guard.spent})

    def binary(self, statement, message, *, phase):
        raw=self.call({'instruction':'只输出JSON布尔值true或false。判断这一条发言是否明确表达所给陈述；不接受暗示、脑补、提问或未作决定的讨论。',
                       'statement':statement,'message':message},phase=phase,max_output=32)
        value=json.loads(raw)
        if type(value) is not bool:raise ValueError('binary semantic verdict required')
        return value

    def usage(self):
        result={}
        for phase in ('generation','verification'):
            rows=[r for r in self.records if r['phase']==phase]
            result[phase]={'attempts':len(rows),'calls':sum(r.get('provider_called',False) for r in rows),
                          'responses_with_usage':sum('usage_tokens' in r for r in rows),
                          'usage_tokens':sum(r.get('usage_tokens',0) for r in rows),
                          'unconfirmed_usage':any(r.get('provider_called') and 'usage_tokens' not in r for r in rows)}
        known_tokens=sum(x['usage_tokens'] for x in result.values())
        unknown=any(x['unconfirmed_usage'] for x in result.values())
        result['known_tokens']=known_tokens
        result['total_tokens']=None if unknown else known_tokens
        result['budget_accounted_tokens']=self.guard.spent
        return result

