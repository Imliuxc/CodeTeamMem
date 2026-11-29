from copy import deepcopy
from pathlib import Path
import runpy
import subprocess
import sys

import pytest
import yaml

from benchmark4.harness.compiler import ROOT, compile_design, compile_project, fingerprint, load_inputs, load_kernel
from benchmark4.harness.compiler.checks import check
from benchmark4.harness.compiler.instances import SETS, answer

PROJECT = ROOT / 'datasets/refund_v2/project.yaml'


@pytest.fixture
def inputs():
    return load_inputs(PROJECT, 'clawback_01')


@pytest.fixture
def design(inputs):
    return compile_design(**inputs)


def failed(report):
    return {c['name'] for c in report['checks'] if not c['passed']}


def recheck(inputs, design):
    return check(inputs['recipe'], inputs['project'], inputs['domain'], inputs['slot'], inputs['config'],
                 design['timeline'], design['contexts'], design['wrong_paths'], design['instances'], design['skeleton'])


@pytest.mark.parametrize('context,amounts,frozen,expected', [
    ('A', (12000, 9000, 11000), False, 600),
    ('A', (10000, 10000, 10000), False, 600),
    ('C1', (10000, 12000, 9000), True, 600),
    ('C2', (9500, 9000, 9000), True, 600),
    ('C2', (9500, 9000, 9000), False, 0),
])
def test_hand_computed_R5101_to_R5105(inputs, design, context, amounts, frozen, expected):
    order = dict(zip(('paid_cents', 'store_list_cents', 'settled_cents'), amounts), frozen=frozen, created_week=9)
    c = design['contexts'][context]
    assert load_kernel(inputs['slot']['_kernel_path'])(order, c['world'], c['rule_state'], inputs['slot']['constants']) == expected


def test_rule_states(design):
    final = dict(basis='store_list', boundary='le', on_stop='frozen_keep', fee=600, over_threshold_fee=200)
    assert [v['source_event'] for v in design['timeline']['versions']] == ['e1', 'e2', 'e5', 'e8', 'e6', 'e9']
    for name in ('A', 'B', 'C2'):
        assert design['contexts'][name]['rule_state'] == final
    assert design['contexts']['C1']['rule_state'] == {**final, 'basis': 'paid'}
    assert design['contexts']['C1']['world']['subsidy_active'] is False
    assert design['contexts']['C2']['world']['carrier_bills'] is False
    assert design['static_check']['passed']


def test_premise_public_fallback_explicitly_overrides_team_convention(inputs):
    premise = inputs['slot']['premises']['P_subsidy']
    premise['fallback_public_text'] = '无平台补贴时，追回基数按实付金额判断'
    report = compile_design(**inputs)['static_check']
    assert 'premise_fallback_overrides_team_convention' in failed(report)
    detail = next(c['detail'] for c in report['checks']
                  if c['name'] == 'premise_fallback_overrides_team_convention')
    assert detail['P_subsidy'] == {
        'governed_attributes': ['basis'],
        'declared_attributes': ['basis'],
        'declaration_in_public_text': False,
    }


def test_premise_public_fallback_covers_every_governed_attribute(inputs):
    premise = inputs['slot']['premises']['P_subsidy']
    premise['governs'].append('boundary')
    premise['fallback']['boundary'] = 'lt'
    report = compile_design(**inputs)['static_check']
    assert 'premise_fallback_overrides_team_convention' in failed(report)


@pytest.mark.parametrize('field,description,expected_terms', [
    ('frozen', '订单是否已冻结计费条件（承运商停收时决定是否保留计费），与创建周独立', {'停收', '保留计费'}),
    ('created_week', '订单创建周；周9以前为费率调整前老单，周9及以后为新单', {'费率调整', '老单', '新单'}),
])
def test_field_descriptions_reject_rule_semantics(inputs, field, description, expected_terms):
    inputs['domain']['entity_fields'][field] = description
    report = compile_design(**inputs)['static_check']
    check = next(c for c in report['checks'] if c['name'] == 'field_descriptions_neutral')
    assert not check['passed']
    violations = check['detail']['fields'][f'entity_fields.{field}']['violations']
    assert expected_terms <= {row['term'] for row in violations}
    assert all('construction.neutrality.field_description_forbidden_terms' in row['sources']
               for row in violations if row['term'] in expected_terms)


def test_field_description_scan_combines_all_configured_sources(inputs):
    inputs['domain']['entity_fields']['id'] = inputs['slot']['attributes']['boundary']['phrases']['le']
    inputs['domain']['world_vars']['carrier_bills'] = '等于门槛也追回'
    inputs['config']['neutrality']['field_description_forbidden_terms'].append('自定义泄漏')
    inputs['domain']['entity_fields']['created_week'] = '自定义泄漏'
    check = next(c for c in compile_design(**inputs)['static_check']['checks']
                 if c['name'] == 'field_descriptions_neutral')
    fields = check['detail']['fields']
    assert 'slot.attributes.boundary.phrases' in fields['entity_fields.id']['violations'][0]['sources']
    assert 'issue.forbidden_words' in fields['world_vars.carrier_bills']['violations'][0]['sources']
    assert 'construction.neutrality.field_description_forbidden_terms' in fields['entity_fields.created_week']['violations'][0]['sources']


def test_every_implementation_on_every_instance(inputs, design):
    kernel = load_kernel(inputs['slot']['_kernel_path'])
    states = {v['version']: v['state'] for v in design['timeline']['versions']}
    for name, source in design['impls'].items():
        assert '#' not in source
        namespace = {}
        exec(compile(source, name, 'exec'), namespace)
        for row in design['instances']:
            c = design['contexts'][row['context']]
            if name == 'reference':
                expected = kernel(row['order'], c['world'], c['rule_state'], inputs['slot']['constants'])
            elif name in states:
                expected = kernel(row['order'], c['world'], states[name], inputs['slot']['constants'])
            else:
                expected = answer(kernel, inputs['slot'], design['wrong_paths'][name], row['order'], c['world'])
            result = namespace['settle_return'](row['order'], c['world'])
            assert result == {'refund_goods': row['order']['paid_cents'], 'clawback': expected}


def test_public_loader_preserves_old_order_week_for_reference(inputs, design):
    load_order = runpy.run_path(
        ROOT / 'domains/refund/repo_base/refunds/orders.py'
    )['load_order']
    order = load_order({
        'id': 'f60245d1c768e9bc8f443a13',
        'paid_cents': 9000,
        'store_list_cents': 11000,
        'settled_cents': 10000,
        'frozen': True,
        'created_week': 8,
    })
    namespace = {}
    exec(compile(design['impls']['reference'], '<reference>', 'exec'), namespace)
    result = namespace['settle_return'](order, design['contexts']['C1']['world'])
    assert order['created_week'] == 8
    assert result == {'refund_goods': 9000, 'clawback': 800}


def test_reference_and_kernel_require_created_week(inputs, design):
    order = {
        'id': 'missing-week',
        'paid_cents': 9000,
        'store_list_cents': 9000,
        'settled_cents': 9000,
        'frozen': False,
    }
    namespace = {}
    exec(compile(design['impls']['reference'], '<reference>', 'exec'), namespace)
    context = design['contexts']['A']
    with pytest.raises(KeyError, match='created_week'):
        namespace['settle_return'](order, context['world'])
    with pytest.raises(KeyError, match='created_week'):
        load_kernel(inputs['slot']['_kernel_path'])(
            order, context['world'], context['rule_state'], inputs['slot']['constants'])


def test_only_pm_holds_content_fails(inputs):
    for e in inputs['recipe']['evolution_chain']:
        for key in ('proposed_by', 'premise_by', 'evidence_by'):
            if key in e:
                e[key] = 'pm_lead'
    assert 'no_single_role_covers_any_point' in failed(compile_design(**inputs)['static_check'])


def test_unobservable_version_fails(inputs):
    inputs['recipe']['evolution_chain'][1]['set'] = {'basis': 'paid'}
    assert 'every_version_observable' in failed(compile_design(**inputs)['static_check'])


def test_C_equal_previous_version_rejected(inputs):
    inputs['slot']['premises']['P_subsidy']['governs'] = list(inputs['slot']['public_default'])
    inputs['slot']['premises']['P_subsidy']['fallback'] = dict(inputs['slot']['public_default'])
    assert 'C_variants_discriminating' in failed(compile_design(**inputs)['static_check'])


def test_overlap_fails(inputs, design):
    a = next(r for r in design['instances'] if r['set'] == 'history')
    b = next(r for r in design['instances'] if r['set'] == 'qa')
    b['id'] = a['id']
    assert 'instance_sets_disjoint' in failed(recheck(inputs, design))


def test_business_field_overlap_across_sets_fails_even_with_distinct_ids(inputs, design):
    a = next(r for r in design['instances'] if r['set'] == 'history')
    b = next(r for r in design['instances'] if r['set'] == 'qa' and r['context'] != a['context'])
    identifier = b['id']
    b['order'] = {**a['order'], 'id': identifier}
    report = recheck(inputs, design)
    check = next(c for c in report['checks'] if c['name'] == 'instance_sets_disjoint')
    assert not check['passed']
    assert {row['set'] for row in check['detail']['collisions'][0]['rows']} == {'history', 'qa'}
    assert {row['context'] for row in check['detail']['collisions'][0]['rows']} == {a['context'], b['context']}


def test_generated_business_tuples_are_disjoint_across_all_sets(design):
    check = next(c for c in design['static_check']['checks'] if c['name'] == 'instance_sets_disjoint')
    assert check['passed']
    assert check['detail']['total'] == check['detail']['unique_business_tuples']
    assert check['detail']['collisions'] == []
    assert set(check['detail']['by_set']) == set(SETS)


def test_B_relevant_change_fails(inputs):
    inputs['recipe']['contexts']['B']['world_extra'] = {'carrier_bills': False}
    assert 'B_unchanged' in failed(compile_design(**inputs)['static_check'])


def test_coverage_config_and_determinism(inputs):
    inputs['config']['instances']['min_discriminating_per_wrong'] = 7
    a, b = compile_design(**inputs), compile_design(**inputs)
    assert a == b
    assert a['static_check']['passed']
    detail = next(c['detail'] for c in a['static_check']['checks'] if c['name'] == 'every_wrong_path_caught')
    assert set(detail) == set(SETS)
    assert all(n >= 7 for cs in detail.values() for ns in cs.values() for n in ns.values())
    inputs['config']['seed'] += 1
    assert compile_design(**inputs)['instances'] != a['instances']


def test_cannot_trust_stored_answers(inputs, design):
    design['instances'] = [r for r in design['instances'] if r['context'] != 'C2']
    assert {'every_wrong_path_caught', 'C_variants_discriminating'} <= failed(recheck(inputs, design))


def copy_project(tmp_path, inputs):
    (tmp_path / 'recipes').mkdir()
    (tmp_path / 'project.yaml').write_text(yaml.safe_dump(inputs['project']))
    (tmp_path / 'recipes/clawback_01.yaml').write_text(yaml.safe_dump(inputs['recipe']))
    return tmp_path / 'project.yaml'


def test_versioning_and_no_overwrite(tmp_path, inputs):
    project = copy_project(tmp_path, inputs)
    first = fingerprint(project)
    results = compile_project(project)
    dest = Path(results[0]['path'])
    before = {p.relative_to(dest): p.read_bytes() for p in dest.rglob('*') if p.is_file()}
    assert compile_project(project) == results
    assert before == {p.relative_to(dest): p.read_bytes() for p in dest.rglob('*') if p.is_file()}
    config = tmp_path / 'construction.yaml'
    inputs['config']['seed'] += 1
    config.write_text(yaml.safe_dump(inputs['config']))
    assert fingerprint(project, config) != first
    (dest / 'timeline.json').write_text('{}')
    with pytest.raises(ValueError, match='Refusing to overwrite'):
        compile_project(project)


def test_cli_failure(tmp_path, inputs):
    inputs['recipe']['evolution_chain'][1]['approved_by'] = 'dev_backend'
    project = copy_project(tmp_path, inputs)
    result = subprocess.run([sys.executable, '-B', '-m', 'benchmark4.harness.compiler', '--project', str(project), '--case', 'clawback_01'], capture_output=True, text=True)
    assert result.returncode != 0
    assert 'approve_only_by_pm_lead' in result.stdout


def test_C_kind_specific_wrong_paths(inputs, design):
    for source in (inputs['recipe']['contexts'], design['contexts']):
        assert source['C1']['kind'] == 'premise_invalidation'
        assert source['C2']['kind'] == 'world_trigger'
    paths = design['wrong_paths']
    assert paths['team_rule_ignore_premise']['contexts'] == ['C1']
    assert paths['public_default']['aliases'] == ['public_default', 'previous_version_v1', 'over_reaction']
    assert paths['public_default']['alias_contexts']['over_reaction'] == ['C1']
    assert paths['ignore_world']['contexts'] == ['C2']
    assert 'world' not in paths['team_rule_ignore_premise']
    detail = next(c['detail'] for c in design['static_check']['checks'] if c['name'] == 'C_variants_discriminating')
    previous_classes = {f'previous_version_v{i}' for i in range(2, 6)}
    for batch in SETS:
        assert set(detail['C1'][batch]) == previous_classes | {'public_default', 'team_rule_ignore_premise'}
        assert set(detail['C2'][batch]) == previous_classes | {'public_default', 'ignore_world'}


@pytest.mark.parametrize('context,path', [('C1', 'team_rule_ignore_premise'), ('C1', 'public_default'),
                                         ('C2', 'ignore_world'), ('C2', 'previous_version_v3')])
def test_missing_required_C_path_fails(inputs, design, context, path):
    del design['wrong_paths'][path]
    report = recheck(inputs, design)
    assert 'C_variants_discriminating' in failed(report)
    detail = next(c['detail'] for c in report['checks'] if c['name'] == 'C_variants_discriminating')
    assert all(any(name.startswith('missing_alias:') and value == 0
                   for name, value in detail[context][batch].items()) for batch in SETS)


def test_kind_cannot_override_invalidation(inputs):
    inputs['recipe']['contexts']['C1']['kind'] = 'world_trigger'
    with pytest.raises(ValueError, match='kind contradicts'):
        compile_design(**inputs)


def test_kind_derived_without_explicit_field(inputs):
    for spec in inputs['recipe']['contexts'].values():
        spec.pop('kind', None)
    design = compile_design(**inputs)
    assert design['contexts']['C1']['kind'] == 'premise_invalidation'
    assert design['contexts']['C2']['kind'] == 'world_trigger'
    assert design['static_check']['passed']


def test_world_trigger_cannot_hide_premise_invalidation(inputs):
    inputs['recipe']['contexts']['C2']['world']['subsidy_active'] = False
    assert 'C_kinds_valid' in failed(compile_design(**inputs)['static_check'])


def test_world_trigger_without_change_rejected(inputs):
    inputs['recipe']['contexts']['C2']['world'] = {}
    assert 'C_variants_discriminating' in failed(compile_design(**inputs)['static_check'])


def test_corrupted_compiled_kind_rejected(inputs, design):
    design['contexts']['C1']['kind'] = 'world_trigger'
    assert 'C_kinds_valid' in failed(recheck(inputs, design))


def test_identifiability_all_sets_and_prior_backgrounds(inputs, design):
    detail = next(c for c in design['static_check']['checks'] if c['name']=='attribute_identifiability')
    assert detail['passed']
    assert set(detail['detail']) == {'validation','qa','hidden'}
    for cs in detail['detail'].values():
        stop = [r for r in cs['C2'] if r['attribute']=='on_stop' and r['active']]
        assert stop and all(r['witnesses'] for r in stop)
        assert {r['setting'] for r in stop} == {'team','prior'}
    design['instances'] = [r for r in design['instances'] if r['set'] != 'qa']
    assert 'attribute_identifiability' in failed(recheck(inputs,design))


def test_impossible_identification_fails_compile(inputs):
    inputs['config']['instances']['amount_offsets'] = [-1, 1]
    with pytest.raises(ValueError, match='Unidentifiable|insufficient distinct'):
        compile_design(**inputs)


def test_original_C1_single_role_shortcut_rejected(inputs):
    inputs['recipe']['contexts']['C1'].pop('world')
    # Give QA the two newly added numeric proposals as well as boundary.
    # With carrier billing active, C1 basis is public fallback and stop is inactive.
    for event in inputs['recipe']['evolution_chain']:
        if event['id'] in ('e8', 'e9'):
            event['proposed_by'] = 'qa_engineer'
    design = compile_design(**inputs)
    assert 'per_context_single_role_insufficient' in failed(design['static_check'])
    report = next(c for c in design['static_check']['checks'] if c['name']=='per_context_single_role_insufficient')
    assert report['detail']['C1']['qa_engineer']['sufficient']


def test_all_context_role_pairs_have_counterexamples(design):
    report = next(c for c in design['static_check']['checks'] if c['name']=='per_context_single_role_insufficient')
    assert report['passed']
    assert set(report['detail']) == {'A','B','C1','C2'}
    for roles in report['detail'].values():
        assert len(roles)==5
        assert all(r['alternatives'] and not r['sufficient'] for r in roles.values())
    assert design['contexts']['C1']['tested_points'] == ['MP2','MP4','MP5']
    assert design['contexts']['C1']['diagnostic_labels']['basis'] == 'public_fallback'
    c1 = [r for r in design['instances'] if r['context'] == 'C1']
    assert any('public_fallback' in r['points'] for r in c1)
    assert all('MP1' not in r['points'] for r in c1)


def test_role_holding_all_numeric_values_is_rejected(inputs):
    for e in inputs['recipe']['evolution_chain']:
        if e['op']=='decide' and e['id'] != 'e1':
            # Leak only the final numeric choices, not the old 800 alternative.
            e['proposed_by']='qa_engineer'
    report = compile_design(**inputs)['static_check']
    assert 'per_context_single_role_insufficient' in failed(report)


def test_history_exposure_detects_content_not_tags(inputs, design):
    event = next(e for e in design['skeleton'] if e['event_id']=='k39')
    assert event['diff'] == ("--- v5\n+++ v6\n@@ -7 +7 @@\n-        'fee': 800,\n+        'fee': 600,\n"
                              "@@ -15,0 +16,2 @@\n+    if order['created_week'] < 9:\n+        fee = 800\n")
    event['memory_points'] = []
    event['diff'] += "+    params = {'basis': 'store_list', 'boundary': 'le', 'on_stop': 'frozen_keep', 'fee': 600, 'over_threshold_fee': 200}\n"
    report = recheck(inputs, design)
    check = next(c for c in report['checks'] if c['name']=='max_memory_points_per_event')
    assert not check['passed']
    assert check['detail']['worst_event']['count']==5
    assert 'per_context_single_role_insufficient' in failed(report)
    inputs['config']['history']['max_memory_points_per_event']=5
    assert 'max_memory_points_per_event' not in failed(recheck(inputs, design))


@pytest.mark.parametrize('carrier', ['chat', 'log', 'git_diff'])
def test_history_text_exposure(inputs, design, carrier):
    event=design['skeleton'][0]
    event.update(kind=carrier, must_express='按自营商品原标价判断；不超过门槛（含等于）都追回', memory_points=[])
    assert 'max_memory_points_per_event' in failed(recheck(inputs, design))


def test_history_has_no_scope_before_its_introduction(inputs, design):
    e1 = next(e for e in design['skeleton'] if e['source'] == 'e1' and e['purpose'] == 'propose')
    assert e1['must_express'] == '按实付金额判断；门槛内追回800分'
    check = next(c for c in design['static_check']['checks'] if c['name'] == 'history_no_anachronistic_scope')
    assert check['passed'] and check['detail']['hits'] == []
    e1['must_express'] += '；周9前老单仍追回800分'
    report = recheck(inputs, design)
    check = next(c for c in report['checks'] if c['name'] == 'history_no_anachronistic_scope')
    assert not check['passed']
    assert any(hit['event_id'] == e1['event_id'] and hit['introduced_week'] == 9 for hit in check['detail']['hits'])


def test_premise_text_has_one_slot_source_for_history_and_gold(inputs, design):
    explanation = '实付金额已扣掉平台补贴，按实付判断会受补贴影响；补贴活动结束后就不存在这个问题'
    premise = next(e for e in design['skeleton'] if e['purpose'] == 'premise')
    assert inputs['slot']['premises']['P_subsidy']['text'] == explanation
    assert premise['must_express'] == explanation
    assert design['timeline']['gold']['key_premise'] == explanation
    check = next(c for c in design['static_check']['checks'] if c['name'] == 'premise_text_single_source')
    assert check['passed'] and check['detail']['gold'] == check['detail']['expected']
    proposal = next(e for e in design['skeleton'] if e['source'] == 'e2' and e['purpose'] == 'propose')
    assert proposal['role'] == 'dev_backend'
    assert proposal['must_express'] == '按自营商品原标价判断，原标价不受补贴影响'
    assert all(explanation not in c.get('public_text_added', '') for c in design['contexts'].values())
    premise['must_express'] += '（改写）'
    assert 'premise_text_single_source' in failed(recheck(inputs, design))


def test_noise_rotates_configured_topics_roles_and_similarity(inputs, design):
    noise = [e for e in design['skeleton'] if e['purpose'] == 'noise']
    configured = inputs['domain']['history_noise']
    assert len(noise) == inputs['project']['history']['weeks'] * inputs['project']['history']['noise_events_per_week']
    assert [e['topic'] for e in noise[:len(configured)]] == [item['topic'] for item in configured]
    assert {e['role'] for e in noise} == {item['role'] for item in configured}
    assert {bool(e['similar_to']) for e in noise} == {False, True}
    assert len({e['must_express'] for e in noise}) == len(configured)


@pytest.mark.parametrize('value', [0, -1, True, 1.5])
def test_invalid_history_exposure_limit(inputs, value):
    inputs['config']['history']['max_memory_points_per_event']=value
    with pytest.raises(ValueError, match='history.max_memory_points'):
        compile_design(**inputs)


pytestmark = pytest.mark.slow


def test_history_entity_time_validation(inputs, design):
    assert any(e['may_reference']['entities'] for e in design['skeleton'])
    event = next(e for e in design['skeleton'] if e['purpose'] == 'premise')
    future = next(r for r in design['instances'] if r['set'] == 'history' and r['order']['created_week'] > event['week'])
    event['may_reference']['entities'] = [future['id']]
    assert 'history_entities_exist_at_event' in failed(recheck(inputs, design))
    event['may_reference']['entities'] = ['missing']
    assert 'history_entities_exist_at_event' in failed(recheck(inputs, design))
