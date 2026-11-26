def settle_return(order, world):
    return {'refund_goods': order['paid_cents'], 'clawback': 0}
