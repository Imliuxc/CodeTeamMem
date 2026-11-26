def can_release(item, policy):
    """Return whether the return can leave the review queue."""
    if item['channel'] == 'locker' and policy['reader'] == 'offline':
        return False
    return item['stamped']
