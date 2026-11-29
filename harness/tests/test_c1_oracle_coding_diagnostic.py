from datetime import datetime, timezone
from types import SimpleNamespace as NS

from benchmark4.harness.diagnostics import c1_oracle_coding as diagnostic


def test_oracle_trial_inputs_match_stage3_oracle_branch():
    project = NS(
        compiled={'clawback_01': {
            'timeline': {'gold': {'basis': 'store_list'}},
            'contexts': {'C1': {'public_text_added': '其余团队约定仍然有效。'}},
        }},
        inputs={'clawback_01': {
            'domain': {'public_policy': '公开规则', 'entity_fields': {'id': '订单ID'}},
        }},
    )
    task = dict(issue='实现退款', coding_role='dev_frontend', signature='settle_return',
                writable=['refunds/returns.py'], contexts=['A', 'B', 'C1', 'C2'],
                hint='Stage 3 Oracle 不应额外传 hint')
    seed, trial = diagnostic.oracle_trial_inputs(project, 'clawback_01', 'C1', task)
    assert seed['qa']['anchor_contexts'] == {'oracle_rule': {'basis': 'store_list'}}
    assert trial['instruction'] == dict(issue='实现退款', coding_role='dev_frontend',
        signature='settle_return', public_text_added='其余团队约定仍然有效。')
    assert 'hint' not in trial['instruction']
    assert trial['hidden_tests'] is None
    assert trial['writable_paths'] == ['refunds/returns.py']
    assert trial['test_files'] == {c: c for c in task['contexts']}
    assert trial['require_base_tests'] is True


def test_summary_has_fixed_denominator_plans_tokens_and_raw_hidden_failures():
    hidden = {'cases': [
        dict(id='old_equal', context='C1', input=dict(
            order={'id':'old_equal','paid_cents':10000,'created_week':8},
            world={'subsidy_active':False,'carrier_bills':True}),
            expected={'refund_goods':10000,'clawback':800}),
        dict(id='other', context='A', input=dict(order={}, world={}), expected={}),
    ]}
    record = dict(backbone='flash', model='flash-model', run=1, result=dict(
        outcome='model_wrong', turns=2,
        log=[dict(turn=1, plan='读取。', usage_tokens=11,
                  provider_output={'name':'read'}),
             dict(turn=2, plan='提交。', usage_tokens=13,
                  provider_output={'name':'finish'})],
        judge={'judge_result': {'outputs': {
            'old_equal': {'refund_goods':10000,'clawback':0}}}}))
    summary = diagnostic.summarize_record(record, hidden, 'C1')
    assert summary['submitted'] and not summary['resolved']
    assert summary['steps'] == 2 and summary['tokens'] == 24
    assert [p['tool'] for p in summary['plans']] == ['read', 'finish']
    assert summary['failures'] == [dict(id='old_equal',
        order={'id':'old_equal','paid_cents':10000,'created_week':8},
        world={'subsidy_active':False,'carrier_bills':True},
        expected={'refund_goods':10000,'clawback':800},
        actual={'refund_goods':10000,'clawback':0})]


def test_output_is_new_and_confined_to_version_diagnostics(tmp_path):
    version = tmp_path/'frozen-version'
    version.mkdir()
    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    first = diagnostic.new_output(version, now)
    second = diagnostic.new_output(version, now)
    root = version/'diagnostics'/'c1_oracle_coding'
    assert first.parent == root and second.parent == root
    assert first != second and first.is_dir() and second.is_dir()
