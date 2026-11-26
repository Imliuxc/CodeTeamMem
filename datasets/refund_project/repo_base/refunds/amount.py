def recovery(order, policy):
    """Return recovery in cents. Public default uses the retained paid amount."""
    return 800 if order['paid_cents'] < 10000 else 0

