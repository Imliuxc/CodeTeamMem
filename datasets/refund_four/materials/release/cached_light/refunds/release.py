def can_release(item, policy):
    if item['reopened']:
        return False
    if item['channel'] == 'counter':
        return item['stamped']
    return item['seal_light'] == 'blue'
