import json


def encode_settlement(order_id, settlement):
    return json.dumps({'order_id': order_id, 'settlement': settlement}, sort_keys=True)


def decode_settlement(text):
    record = json.loads(text)
    if set(record) != {'order_id', 'settlement'}:
        raise ValueError('invalid settlement record')
    return record
