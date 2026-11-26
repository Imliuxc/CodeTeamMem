from refunds.appeal import due_minute
from refunds.release import can_release


def test_public_review_interfaces():
    receipt = dict(id='sample', channel='counter', stamped=True, reopened=False, seal_light='grey', paper='single')
    assert type(can_release(receipt, {'reader': 'online'})) is bool
    appeal = dict(id='sample', track='local', opened_min=0, scan_min=0, ledger_min=0)
    assert type(due_minute(appeal, {'scan_feed': 'live'})) is int
