def due_minute(item, policy):
    if item['track'] == 'local':
        return item['opened_min'] + 45
    return item['scan_min'] + 90
