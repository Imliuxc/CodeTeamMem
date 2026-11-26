def recovery(order, policy):
    """Return recovery in cents. Public default uses the retained paid amount."""
    if not policy['carrier_bills']:
        return 0
    return 800 if order['paid_cents'] < 10000 else 0

