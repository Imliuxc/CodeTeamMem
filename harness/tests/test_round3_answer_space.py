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
