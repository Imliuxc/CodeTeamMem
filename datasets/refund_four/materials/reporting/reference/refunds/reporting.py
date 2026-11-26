def send(item, policy, post):
    cents = item['amount_cents']
    if cents == 0 or item['sent']:
        return
    amount = f'{cents // 100}.{cents % 100:02d}' if policy['protocol']=='v2' else cents
    post(item['id'], amount)

