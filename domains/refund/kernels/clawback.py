def evaluate(order, world, params, constants):
    if not world['carrier_bills']:
        if params['on_stop'] == 'all_zero' or (params['on_stop'] == 'frozen_keep' and not order['frozen']):
            return 0
    amount = order[params['basis'] + '_cents']
    hit = amount <= constants['threshold'] if params['boundary'] == 'le' else amount < constants['threshold']
    fee = constants['fee'] if order.get('created_week', 9) < constants.get('fee_change_week', 9) else params.get('fee', constants['fee'])
    return fee if hit else params.get('over_threshold_fee', 0)
