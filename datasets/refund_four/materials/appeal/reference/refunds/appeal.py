def due_minute(item, policy):
    if item['track'] == 'local':
        return item['opened_min'] + 45
    start = item['ledger_min'] if policy['scan_feed'] == 'cached' else item['scan_min']
    return start + 90
