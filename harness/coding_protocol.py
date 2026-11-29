"""Business-neutral native Responses function calls and complete-pair replay."""
import json

PROTOCOL = 'codeteammem.responses_tools.v1'


def tool_schemas(reasoning_char_limit=400):
    text = lambda description: {'type':'string','description':description}
    specs = {
        'list': ('List repository files relative to workspace_root.', {}),
        'read': ('Read a repository file; results may be paginated.', {'path':text('Path relative to workspace_root.')}),
        'write': ('Replace the ENTIRE allowed file with UTF-8 content; not a diff or append.',
                  {'path':text('Allowed path relative to workspace_root.'),'content':text('Complete replacement file content.')}),
        'snapshot': ('World state is fixed for this trial. settle_return receives this data as world; repeated calls return the same data.', {}),
        'test_base': ('Run the provided public base tests; does not expose hidden tests.', {}),
        'page': ('Read another page of a prior tool output.',
                 {'output_id':text('Output id returned by a prior tool.'),'page':{'type':'integer','minimum':0}}),
        'finish': ('Submit the current files to the hidden judge. An unchanged baseline receives one confirmation prompt. This does not imply a passing grade.', {'reason':text('Optional explanation if no semantic change is needed.')} ),
    }
    for properties in (spec[1] for spec in specs.values()):
        properties['plan'] = dict(type='string', maxLength=reasoning_char_limit,
                                  description='本步计划：要做什么、覆盖哪些分支/条件')
    return [{'type':'function','name':name,'description':description,
             'parameters':{'type':'object','properties':properties,'required':['plan'] if name=='finish' else list(properties),'additionalProperties':False}}
            for name,(description,properties) in specs.items()]


def request(header, history):
    items = [{'role':'user','content':json.dumps(header,ensure_ascii=False)}]
    for i, turn in enumerate(history):
        if turn.get('reasoning_text'):
            items.append({'role':'assistant','content':turn['reasoning_text']})
        call_id = turn.get('call_id') or f'offline_call_{i+1}'
        items.append({'type':'function_call','call_id':call_id,'name':turn['action']['tool'],
                      'arguments':json.dumps(turn['action'].get('arguments',{}),ensure_ascii=False)})
        items.append({'type':'function_call_output','call_id':call_id,
                      'output':json.dumps(turn['result'],ensure_ascii=False)})
    return {'protocol':PROTOCOL,'input':items,'tools':tool_schemas(header.get('reasoning_char_limit', 400))}


def unpack(prompt):
    try: value=json.loads(prompt)
    except (ValueError,TypeError): return None
    return value if isinstance(value,dict) and value.get('protocol')==PROTOCOL else None


from .stage1_provider import OpenAIResponsesProvider
from .stage1_errors import EnvError


class CodingResponsesProvider(OpenAIResponsesProvider):
    """Coding-only text plus tool transport; QA provider remains Stage 2 bound."""
    def __call__(self, prompt, *, max_output):
        from .coding_protocol import unpack
        envelope=unpack(prompt)
        try:
            kwargs = dict(model=self.model, input=[{'role':'user','content':prompt}],
                          max_output_tokens=max_output, store=False)
            if self.ark_thinking:
                kwargs['extra_body'] = {'thinking':{'type':'disabled'}}
            if envelope is not None:
                kwargs.update(input=envelope['input'],tools=envelope['tools'],
                              tool_choice='required',parallel_tool_calls=False)
            if self.temperature is not None: kwargs['temperature'] = self.temperature
            response = self.client.responses.create(**kwargs)
        except Exception as exc:
            raise EnvError(f'provider request failed ({type(exc).__name__})') from None
        usage = getattr(response, 'usage', None)
        if usage is None or any(type(getattr(usage,k,None)) is not int for k in ('input_tokens','output_tokens','total_tokens')):
            raise EnvError('provider did not return a valid measured token account')
        if min(usage.input_tokens,usage.output_tokens) < 0 or usage.total_tokens != usage.input_tokens + usage.output_tokens:
            raise EnvError('inconsistent provider token account')
        cached=getattr(getattr(usage,'input_tokens_details',None),'cached_tokens',None)
        result={'text':response.output_text or '', 'usage_tokens':usage.total_tokens,
                'input_tokens':usage.input_tokens,'output_tokens':usage.output_tokens,
                'cached_input_tokens':cached,
                'provider_usage':usage.model_dump() if hasattr(usage,'model_dump') else None,
                'response_id':response.id,'response_status':response.status}
        if envelope is not None:
            result['reasoning_text'] = response.output_text or ''
            import json
            calls=[item for item in getattr(response,'output',[]) if getattr(item,'type',None)=='function_call']
            if len(calls)!=1:
                result['protocol_error']='expected exactly one native function call'
            else:
                call=calls[0]
                result['provider_output']={'type':'function_call','name':call.name,
                    'arguments':call.arguments,'call_id':call.call_id}
                result['tool_call_id']=call.call_id
                try:
                    result['text']=json.dumps({'tool':call.name,'arguments':json.loads(call.arguments)},ensure_ascii=False)
                except (ValueError,TypeError): result['protocol_error']='invalid function arguments JSON'
        return result


def for_coding(provider, temperature=0.7):
    from copy import copy
    result = copy(provider)
    if isinstance(provider, OpenAIResponsesProvider):
        result = CodingResponsesProvider.__new__(CodingResponsesProvider)
        result.__dict__.update(provider.__dict__)
        result.ark_thinking = provider.ark_thinking
    if hasattr(result, 'temperature'): result.temperature = temperature
    return result


def session_config(project):
    return dict(project.execution['stage2'], reasoning_char_limit=project.config['coding'].get('reasoning_char_limit',400))


def submission_metrics(records):
    submitted = sum('judge' in r for r in records)
    resolved = sum(r.get('outcome') == 'pass' for r in records)
    return dict(planned=len(records), submitted=submitted, resolved=resolved,
                submission_rate=submitted/len(records) if records else None,
                resolved_given_submitted=resolved/submitted if submitted else None)
