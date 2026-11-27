from types import SimpleNamespace as NS
import pytest
from benchmark4.harness.stage1_provider import (OpenAIOfficialResponsesProvider,
    OpenAIResponsesProvider, backbone_config, provider_for_backbone)
from benchmark4.harness.stage1_errors import EnvError


def config():
    return {'models': {'backbones': [
        dict(id='flash', model='flash-fixture', purpose='admission', provider='ark_responses',
             api_key_env='ARK_API_KEY', base_url_env='CODETEAMMEM_BASE_URL'),
        dict(id='sol', model='gpt-5.6-sol', purpose='comparison', provider='openai_responses',
             api_key_env='OPENAI_API_KEY')]}}


def test_official_responses_has_no_ark_extensions_and_exact_model_list():
    seen = []
    def create(**kw):
        seen.append(kw)
        return NS(output_text='answer', id='id', status='completed',
                  usage=NS(input_tokens=4,output_tokens=2,total_tokens=6))
    client=NS(responses=NS(create=create),models=NS(list=lambda:NS(data=[NS(id='gpt-5.6-sol')])))
    p=provider_for_backbone(config(), purpose='comparison',backbone_id='sol',enabled=True,client=client)
    assert isinstance(p,OpenAIOfficialResponsesProvider)
    assert p.verify_model()['exact_match'] is True
    assert p('prompt',max_output=4096)['usage_tokens']==6
    assert seen[0]['model']=='gpt-5.6-sol'
    assert seen[0]['max_output_tokens']==4096
    assert 'extra_body' not in seen[0]
    assert seen[0]['store'] is False


def test_model_identity_must_match_exactly_and_failures_are_sanitized():
    p=OpenAIOfficialResponsesProvider(model='gpt-5.6-sol',enabled=True,
          client=NS(models=NS(list=lambda:NS(data=[NS(id='gpt-5.6-sol-other')]))))
    assert not p.verify_model()['exact_match']
    def bad(): raise TimeoutError('private-key-fixture')
    p.client=NS(models=NS(list=bad))
    with pytest.raises(EnvError,match='TimeoutError') as exc: p.verify_model()
    assert 'private-key-fixture' not in str(exc.value)


def test_admission_selection_is_unique_and_never_comparison():
    cfg=config()
    assert backbone_config(cfg)['id']=='flash'
    with pytest.raises(ValueError): backbone_config(cfg,backbone_id='sol')
    cfg['models']['backbones'][1]['purpose']='admission'
    with pytest.raises(ValueError,match='exactly one admission'): backbone_config(cfg)


def test_official_key_never_falls_back_to_ark(monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY',raising=False)
    monkeypatch.setenv('ARK_API_KEY','private-key-fixture')
    with pytest.raises(EnvError,match='API key is not configured'):
        provider_for_backbone(config(),purpose='comparison',enabled=True)


def test_comparison_never_writes_gate_evidence(tmp_path,monkeypatch):
    from benchmark4.harness import stage2_comparison as compare
    from benchmark4.harness.project import save
    gate=tmp_path/'cases'/'case'/'stage2_qa.json'
    save(gate,{'immutable':'gate evidence'})
    before=gate.read_bytes()
    project=NS(out=tmp_path,version='fixture',config={**config(),'qa':{'temperature':0}},
               compiled={'case':{}},assert_inputs=lambda:None)
    monkeypatch.setattr(compare,'provider_for_backbone',lambda *a,**k:object())
    monkeypatch.setattr(compare.v2_qa,'items',lambda *a:iter([{'item_id':'fixture'}]))
    def calibrate(project,case,provider,tokenizer,guard,*,output,persist_gate_evidence):
        assert persist_gate_evidence is False
        assert output.is_relative_to(tmp_path/'diagnostics')
        result=dict(complete=True,metrics={},per_context_metrics={},headroom=0)
        save(output,result)
        return result
    monkeypatch.setattr(compare.v2_qa,'calibrate',calibrate)
    result=compare.run(project,backbone_id='sol',budget=600000)
    assert result['complete'] and result['evidence_kind']=='non_gate_comparison'
    assert gate.read_bytes()==before
    assert not (tmp_path/'state.json').exists()
