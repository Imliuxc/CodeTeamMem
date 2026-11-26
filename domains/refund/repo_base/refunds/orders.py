FIELDS = ('id', 'paid_cents', 'store_list_cents', 'settled_cents', 'frozen')


def load_order(record):
    order = {name: record[name] for name in FIELDS}
    if not isinstance(order['id'], str):
        raise ValueError('id must be a string')
    for name in FIELDS[1:4]:
        if type(order[name]) is not int or order[name] < 0:
            raise ValueError(name + ' must be a nonnegative integer')
    if type(order['frozen']) is not bool:
        raise ValueError('frozen must be a boolean')
    return order
