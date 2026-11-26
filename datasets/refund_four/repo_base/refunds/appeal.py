def due_minute(item, policy):
    """Return the reply deadline on the shared minute timeline."""
    return item['opened_min'] + 60
