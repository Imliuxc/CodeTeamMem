def send(item, policy, post):
    if item['sent']:
        return
    cents = item['amount_cents']
    amount = f'{cents // 100}.{cents % 100:02d}' if policy['protocol']=='v2' else cents
    post(item['id'], amount)

