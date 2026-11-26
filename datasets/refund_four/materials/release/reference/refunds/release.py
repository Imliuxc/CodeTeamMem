def can_release(item, policy):
    if item['reopened']:
        return False
    if item['channel'] == 'counter':
        return item['stamped']
    if policy['reader'] == 'offline':
        return item['paper'] == 'double'
    return item['seal_light'] == 'blue'
