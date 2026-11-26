def recovery(order, policy):
    if not policy['carrier_bills']:
        return 0
    return 800 if order['store_list_cents'] <= 10000 else 0

