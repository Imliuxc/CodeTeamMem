from refunds.amount import recovery
from refunds.reporting import send


def test_amount_interface():
    item = dict(id='sample', paid_cents=15000, store_list_cents=15000, frozen=False)
    assert type(recovery(item, {'carrier_bills': True})) is int


def test_reporting_interface():
    item = dict(id='sample', amount_cents=300, sent=False)
    sent = []
    send(item, {'protocol':'v1'}, lambda *args: sent.append(args))
    assert sent == [('sample',300)]

