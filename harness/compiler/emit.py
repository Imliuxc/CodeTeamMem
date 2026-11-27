import difflib


def implementation(slot, params, premises=(), world_override=None):
    assignments = '\n'.join(f'        {a!r}: {v!r},' for a, v in params.items())
    default_fee = slot['constants']['fee']
    fee_lines = f"    fee = params.get('fee', {default_fee!r})\n"
    if params.get('fee', default_fee) != default_fee:
        fee_lines += (f"    if order['created_week'] < {slot['constants'].get('fee_change_week',9)!r}:\n"
                      f"        fee = {default_fee!r}\n")
    return f'''def settle_return(order, world):
    world = dict({world_override!r} or world)
    params = {{
{assignments}
    }}
    for premise in {list(premises)!r}:
        if world[premise['world_var']] != premise['holds_when']:
            params.update({{a: premise['fallback'][a] for a in premise['governs']}})
    amount = order[params['basis'] + '_cents']
    hit = amount <= {slot['constants']['threshold']!r} if params['boundary'] == 'le' else amount < {slot['constants']['threshold']!r}
{fee_lines.rstrip()}
    value = fee if hit else params.get('over_threshold_fee', 0)
    if not world['carrier_bills'] and (params['on_stop'] == 'all_zero' or not order['frozen']):
        value = 0
    return {{'refund_goods': order['paid_cents'], 'clawback': value}}
'''


def implementations(slot, line, paths, events):
    sources = {'reference': implementation(slot, line['versions'][-1]['state'], slot['premises'].values())}
    sources.update({v['version']: implementation(slot, v['state']) for v in line['versions']})
    sources.update({name: implementation(slot, p['params'], world_override=p.get('world')) for name, p in paths.items()})
    for e in events:
        if e['purpose'] == 'implement':
            old, new = e['impl_from'], e['impl_to']
            e['diff'] = ''.join(difflib.unified_diff(sources.get(old, '').splitlines(True), sources[new].splitlines(True), fromfile=str(old), tofile=new, n=0))
    return sources
