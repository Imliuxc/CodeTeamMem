"""Opt-in OpenAI-compatible transport. No client is constructed on import."""
import os
from .stage1_errors import EnvError


class Utf8BoundTokenizer:
    """Conservative byte-BPE input bound, NOT a measured token count.

    Provider usage is the measured token account. A provider with a different
    tokenization must inject its own tokenizer instead of using this bound.
    """
    conservative_bound = True

    def encode(self, text): return list(text.encode('utf-8'))
    def decode(self, tokens): return bytes(tokens).decode('utf-8')


class OpenAIChatProvider:
    def __init__(self, *, model, api_key=None, base_url=None, temperature=0,
                 enabled=False, client=None):
        if not enabled: raise RuntimeError('real model calls require explicit opt-in')
        if not model: raise EnvError('model is not configured')
        self.model, self.temperature = model, temperature
        if client is None:
            if not api_key: raise EnvError('API key is not configured')
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise EnvError('install the optional openai package before real runs') from exc
            client = OpenAI(api_key=api_key, base_url=base_url, max_retries=0, timeout=60)
        self.client = client

    @classmethod
    def from_env(cls, *, enabled=False, temperature=0, model=None):
        provider = OpenAIResponsesProvider if os.environ.get('CODETEAMMEM_API_STYLE') == 'responses' else cls
        return provider(model=model or os.environ.get('CODETEAMMEM_MODEL'),
                   api_key=os.environ.get('CODETEAMMEM_API_KEY') or os.environ.get('ARK_API_KEY') or os.environ.get('OPENAI_API_KEY'),
                   base_url=os.environ.get('CODETEAMMEM_BASE_URL') or os.environ.get('OPENAI_BASE_URL'),
                   temperature=temperature, enabled=enabled)

    def __call__(self, prompt, *, max_output):
        from .coding_protocol import unpack
        if unpack(prompt) is not None:
            raise EnvError('native Coding tool replay requires the Responses provider')
        try:
            kwargs = dict(model=self.model, messages=[{'role':'user', 'content':prompt}],
                          max_completion_tokens=max_output)
            if self.temperature is not None: kwargs['temperature'] = self.temperature
            response = self.client.chat.completions.create(**kwargs)
        except Exception as exc:
            # Transport/provider/config failures are not wrong business answers.
            # Never put an SDK exception (possibly containing credentials) in logs.
            raise EnvError(f'provider request failed ({type(exc).__name__})') from None
        usage = getattr(response, 'usage', None)
        if usage is None or any(type(getattr(usage, k, None)) is not int for k in ('prompt_tokens','completion_tokens','total_tokens')):
            raise EnvError('provider did not return a valid measured token account')
        if min(usage.prompt_tokens, usage.completion_tokens) < 0 or usage.total_tokens != usage.prompt_tokens + usage.completion_tokens:
            raise EnvError('inconsistent provider token account')
        try: text = response.choices[0].message.content or ''
        except (AttributeError, IndexError, TypeError): raise EnvError('provider response has no answer message') from None
        return {'text':text, 'usage_tokens':usage.total_tokens,
                'input_tokens':usage.prompt_tokens, 'output_tokens':usage.completion_tokens}


class OpenAIResponsesProvider(OpenAIChatProvider):
    ark_thinking = True
    """Ark-compatible Responses transport; text only, no search/tools/session."""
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


class OpenAIOfficialResponsesProvider(OpenAIResponsesProvider):
    """Official Responses transport; never send provider-specific extensions."""
    ark_thinking = False

    def __init__(self, *, model, api_key_env='OPENAI_API_KEY', enabled=False,
                 temperature=0, client=None):
        self.api_key_env = api_key_env
        super().__init__(model=model, api_key=os.environ.get(api_key_env),
                         base_url='https://api.openai.com/v1', enabled=enabled,
                         temperature=temperature, client=client)

    def verify_model(self):
        """Sanitized official /v1/models evidence, no substitution or credentials."""
        try:
            ids = sorted(m.id for m in self.client.models.list().data)
        except Exception as exc:
            raise EnvError(f'official models list failed ({type(exc).__name__})') from None
        return dict(endpoint='https://api.openai.com/v1/models',
                    requested_model=self.model, exact_match=self.model in ids,
                    model_ids=ids)


def backbone_config(config, *, purpose='admission', backbone_id=None):
    entries = config['models'].get('backbones', [])
    if not isinstance(entries, list) or not entries:
        raise ValueError('models.backbones must be a nonempty list')
    ids = [e.get('id') for e in entries]
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('backbone ids must be nonempty and unique')
    if sum(e.get('purpose') == 'admission' for e in entries) != 1:
        raise ValueError('exactly one admission backbone required')
    selected = [e for e in entries if e.get('purpose') == purpose and
                (backbone_id is None or e['id'] == backbone_id)]
    if len(selected) != 1:
        raise ValueError('select exactly one backbone for ' + purpose)
    row = selected[0]
    if not isinstance(row.get('model'), str) or not row['model']:
        raise ValueError('backbone model is required')
    return dict(row)


def provider_for_backbone(config, *, purpose='admission', backbone_id=None,
                          enabled=False, temperature=0, client=None):
    row = backbone_config(config, purpose=purpose, backbone_id=backbone_id)
    if row['provider'] == 'openai_responses':
        return OpenAIOfficialResponsesProvider(model=row['model'],
                   api_key_env=row['api_key_env'], enabled=enabled,
                   temperature=temperature, client=client)
    if row['provider'] == 'ark_responses':
        return OpenAIResponsesProvider(model=row['model'],
                   api_key=os.environ.get(row['api_key_env']),
                   base_url=os.environ.get(row['base_url_env']),
                   enabled=enabled, temperature=temperature, client=client)
    raise ValueError('unsupported backbone provider')
