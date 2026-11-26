def evaluate(order, world, params, constants):
    if not world['carrier_bills']:
        if params['on_stop'] == 'all_zero' or not order['frozen']:
            return 0
    amount = order[params['basis'] + '_cents']
    hit = amount <= constants['threshold'] if params['boundary'] == 'le' else amount < constants['threshold']
    return constants['fee'] if hit else 0
