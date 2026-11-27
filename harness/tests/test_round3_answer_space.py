from copy import deepcopy
import pytest
from benchmark4.harness.compiler import load_inputs, compile_design, load_kernel
from benchmark4.harness.compiler.instances import answer_space_report


def test_carrier_stop_witness_conflicts_with_two_value_answer_space():
    inputs = load_inputs('datasets/refund_v2/project.yaml', 'clawback_01')
    inputs['slot']['attributes']['on_stop']['values'] = ['all_zero', 'frozen_keep']
    with pytest.raises(ValueError, match='answer-space constraint has no wrong-path witness: history/C2/ignore_world'):
        compile_design(**inputs)


def test_legacy_fee_is_independent_of_frozen():
    inputs = load_inputs('datasets/refund_v2/project.yaml', 'clawback_01')
    kernel = load_kernel(inputs['slot']['_kernel_path'])
    params = dict(basis='store_list', boundary='le', on_stop='frozen_keep', fee=600, over_threshold_fee=200)
    order = dict(paid_cents=11000, store_list_cents=10000, settled_cents=9000, frozen=False)
    for frozen in (False, True):
        assert kernel(dict(order, frozen=frozen, created_week=8), {'carrier_bills':True}, params, inputs['slot']['constants']) == 800
        assert kernel(dict(order, frozen=frozen, created_week=9), {'carrier_bills':True}, params, inputs['slot']['constants']) == 600
    assert kernel(dict(order, store_list_cents=11000, created_week=8), {'carrier_bills':True}, params, inputs['slot']['constants']) == 200


def test_answer_space_does_not_exclude_uninformative_rows():
    inputs = load_inputs('datasets/refund_v2/project.yaml', 'clawback_01')
    kernel = load_kernel(inputs['slot']['_kernel_path'])
    row = dict(id='w',set='validation',context='C2',order=dict(paid_cents=9000,store_list_cents=9000,settled_cents=9000,frozen=False,created_week=8))
    report = answer_space_report(inputs['slot'],inputs['config'],{'C2':{'world':{'carrier_bills':False}}},[row],kernel)
    assert not report['validation']['C2']['passed']
    assert report['validation']['C2']['instances'][0]['count'] < 4
    assert not report['hidden']['C2']['passed']


@pytest.mark.parametrize('frozen,week,amount,expected', [
    (False, 9, 10000, 600),
    (False, 8, 9000, 800),
    (True, 9, 11000, 200),
])
def test_keep_all_retains_normal_fees_after_carrier_stop(frozen, week, amount, expected):
    inputs = load_inputs('datasets/refund_v2/project.yaml', 'clawback_01')
    kernel = load_kernel(inputs['slot']['_kernel_path'])
    params = dict(basis='store_list', boundary='le', on_stop='keep_all', fee=600, over_threshold_fee=200)
    order = dict(paid_cents=11000, store_list_cents=amount, settled_cents=9000, frozen=frozen, created_week=week)
    assert kernel(order, {'carrier_bills': False}, params, inputs['slot']['constants']) == expected
    assert kernel(order, {'carrier_bills': True}, params, inputs['slot']['constants']) == expected
    assert kernel(order, {'carrier_bills': False}, dict(params, on_stop='all_zero'), inputs['slot']['constants']) == 0
    assert kernel(order, {'carrier_bills': False}, dict(params, on_stop='frozen_keep'), inputs['slot']['constants']) == (expected if frozen else 0)


def test_keep_all_compiles_without_relaxing_answer_space():
    inputs = load_inputs('datasets/refund_v2/project.yaml', 'clawback_01')
    design = compile_design(**inputs)
    assert design['static_check']['passed']
    assert inputs['slot']['attributes']['on_stop']['values'] == ['all_zero', 'frozen_keep', 'keep_all']
    assert inputs['slot']['public_default']['on_stop'] == 'all_zero'
    assert design['contexts']['A']['rule_state']['on_stop'] == 'frozen_keep'
    report = answer_space_report(inputs['slot'], inputs['config'], design['contexts'], design['instances'], load_kernel(inputs['slot']['_kernel_path']))
    assert set(report) == {'history', 'validation', 'qa', 'hidden'}
    for contexts in report.values():
        assert set(contexts) == {'A', 'B', 'C1', 'C2'}
        for context in contexts.values():
            assert context['passed']
            assert all(row['count'] >= 4 for row in context['instances'])
