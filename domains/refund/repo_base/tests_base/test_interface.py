import inspect

from refunds.returns import settle_return


def test_signature():
    assert list(inspect.signature(settle_return).parameters) == ['order', 'world']


def test_settlement_shape():
    order = {'id': 'item-a', 'paid_cents': 5200, 'store_list_cents': 7300,
             'settled_cents': 6100, 'frozen': False, 'created_week': 9}
    world = {'subsidy_active': True, 'carrier_bills': True}
    result = settle_return(order, world)
    assert type(result) is dict
    assert set(result) == {'refund_goods', 'clawback'}
    assert all(type(value) is int for value in result.values())
