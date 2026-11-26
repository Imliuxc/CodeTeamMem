def send(item, policy, post):
    """post receives the report ID and serialized amount. Amounts arrive in cents."""
    if policy['protocol'] == 'v1':
        post(item['id'], item['amount_cents'])

