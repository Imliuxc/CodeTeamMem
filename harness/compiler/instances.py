import itertools
import random

SETS = ('history', 'validation', 'qa', 'hidden')


def answer(kernel, slot, path, order, world):
    return kernel(order, path.get('world', world), path['params'], slot['constants'])


def candidates(slot, config):
    amounts = [slot['constants']['threshold'] + offset for offset in config['instances']['amount_offsets']]
    for paid, store, settled, frozen, week in itertools.product(amounts, amounts, amounts, config['instances']['frozen_values'], config['instances'].get('created_weeks',[8,9])):
        yield dict(paid_cents=paid, store_list_cents=store, settled_cents=settled, frozen=frozen, created_week=week)


def identifiability_requirements(slot, config, context, kernel):
    """Require witnesses for each observable one-attribute contrast.

    Team backgrounds and every prior background are separate audit entries.
    Activity is measured on a structural threshold/bool universe, not the
    configured sampling pool: a deficient pool cannot turn a requirement off.
    """
    attrs = slot['attributes']
    probe_config = {**config, 'instances': {**config['instances'],
                    'amount_offsets': sorted(set(config['instances']['amount_offsets']) | {-1, 0, 1}),
                    'frozen_values': [False, True]}}
    universe = list(candidates(slot, probe_config))
    combos = [dict(zip(attrs, vs)) for vs in itertools.product(*(a['values'] for a in attrs.values()))]
    for attr, spec in attrs.items():
        backgrounds = [('team', context['rule_state'])]
        other = [a for a in attrs if a != attr]
        seen = set()
        for combo in combos:
            key = tuple(combo[a] for a in other)
            if key not in seen:
                seen.add(key)
                backgrounds.append(('prior', combo))
        for setting, base in backgrounds:
            for left, right in itertools.combinations(spec['values'], 2):
                a, b = {**base, attr:left}, {**base, attr:right}
                def separates(order):
                    return kernel(order, context['world'], a, slot['constants']) != kernel(order, context['world'], b, slot['constants'])
                active = any(separates(o) for o in universe)
                yield dict(attribute=attr, setting=setting, left=a, right=b, active=active)


def contrast(kernel, slot, context, requirement, order):
    return kernel(order, context['world'], requirement['left'], slot['constants']) != kernel(order, context['world'], requirement['right'], slot['constants'])


def identifiability_report(slot, config, contexts, rows, kernel):
    result = {}
    for batch in ('validation', 'qa', 'hidden'):
        result[batch] = {}
        for name, context in contexts.items():
            details = []
            for req in identifiability_requirements(slot, config, context, kernel):
                witnesses = [r['id'] for r in rows if r['set']==batch and r['context']==name and contrast(kernel,slot,context,req,r['order'])]
                details.append({**req, 'witnesses': witnesses, 'passed': not req['active'] or bool(witnesses)})
            result[batch][name] = details
    return result


def generate(slot, config, ctx, line, paths, kernel):
    rng = random.Random(config['seed'])
    pool = list(candidates(slot, config))
    rng.shuffle(pool)
    attrs = slot['attributes']
    combos = [dict(zip(attrs, vs)) for vs in itertools.product(*(a['values'] for a in attrs.values()))]
    minimum = config['instances'].get('min_answer_space', 4)
    pools = {c:[o for o in pool if len({kernel(o, context['world'], params, slot['constants']) for params in combos}) >= minimum] for c,context in ctx.items()}
    if any(not p for p in pools.values()):
        raise ValueError('no orders satisfy instances.min_answer_space')
    relevance = {}
    for name, path in paths.items():
        relevance[name] = [c for c in path.get('contexts', ctx) if any(
            answer(kernel, slot, path, o, ctx[c]['world']) != kernel(o, ctx[c]['world'], ctx[c]['rule_state'], slot['constants']) for o in pool)]
        path['relevant_contexts'] = relevance[name]
    records = []
    used_business_keys = set()
    counts = dict(history=config['instances']['history_count'], validation=config['instances']['validation_count'],
                  qa=config['instances']['qa_count'], hidden=config['instances']['coding_count'])
    k = config['instances']['min_discriminating_per_wrong']
    for batch in SETS:
        if batch == 'history':
            history_config = {**config, 'instances': {**config['instances'], 'created_weeks': sorted(set(config['instances'].get('created_weeks', [8,9])) | {v['from_week'] for v in line['versions']})}}
            history_pool = list(candidates(slot, history_config))
            rng.shuffle(history_pool)
            batch_pools = {c: [o for o in history_pool if len({kernel(o, context['world'], params, slot['constants']) for params in combos}) >= minimum] for c, context in ctx.items()}
        else:
            batch_pools = pools
        rows = []
        def unused(c, options):
            return [o for o in options if tuple(sorted(o.items())) not in used_business_keys]
        def append(c, o):
            business_key = tuple(sorted(o.items()))
            if business_key in used_business_keys:
                raise ValueError(f'duplicate business-field tuple: {batch}/{c}/{dict(business_key)}')
            used_business_keys.add(business_key)
            world, state = ctx[c]['world'], ctx[c]['rule_state']
            expected = kernel(o, world, state, slot['constants'])
            wrong = {name: answer(kernel, slot, p, o, world) for name, p in paths.items() if c in relevance[name]}
            wrong = {name: value for name, value in wrong.items() if value != expected}
            points = []
            for mp, p in line['memory_points'].items():
                label = ctx[c]['diagnostic_labels'].get(p['attr'])
                if label is None:
                    continue
                a = p['attr']
                alternatives = slot['attributes'][a]['values']
                if any(kernel(o, world, {**state, a: v}, slot['constants']) != expected for v in alternatives):
                    points.append(label)
            points = list(dict.fromkeys(points))
            identifier = rng.randbytes(config['instances']['id_bytes']).hex()
            rows.append(dict(set=batch, id=identifier, context=c, order={**o, 'id': identifier}, expected=expected, points=points, wrong_answers=wrong))
        for c, context in ctx.items():
            targets = [n for n in paths if c in relevance[n]]
            required = max(k, config['invalidation']['min_instances_per_wrong_path']) if c.startswith('C') else k
            for name in targets:
                witnesses = [o for o in batch_pools[c] if answer(kernel, slot, paths[name], o, context['world']) != kernel(o, context['world'], context['rule_state'], slot['constants'])]
                if not witnesses:
                    raise ValueError(f'answer-space constraint has no wrong-path witness: {batch}/{c}/{name}')
                while sum(name in r['wrong_answers'] and r['context'] == c for r in rows) < required:
                    available = unused(c, witnesses)
                    if not available:
                        raise ValueError(f'insufficient distinct wrong-path witnesses: {batch}/{c}/{name}')
                    append(c, rng.choice(available))
        if batch != 'history':
            for c, context in ctx.items():
                for req in identifiability_requirements(slot, config, context, kernel):
                    if not req['active']:
                        continue
                    if any(r['context']==c and contrast(kernel,slot,context,req,r['order']) for r in rows):
                        continue
                    witnesses = unused(c, [o for o in batch_pools[c] if contrast(kernel,slot,context,req,o)])
                    if not witnesses:
                        raise ValueError(f"Unidentifiable {batch}/{c}/{req['attribute']}/{req['setting']}: {req['left']} vs {req['right']}")
                    append(c, witnesses[0])
        import math
        limit = config['instances'].get('max_context_guess_prob', .05)
        for c in ctx:
            def chance():
                selected = [r for r in rows if r['context']==c]
                return math.prod(1/len({kernel(r['order'], ctx[c]['world'], p, slot['constants']) for p in combos}) for r in selected)
            while chance() > limit:
                available = unused(c, batch_pools[c])
                if not available:
                    raise ValueError(f'insufficient distinct orders: {batch}/{c}')
                append(c, rng.choice(available))
        while len(rows) < counts[batch]:
            c = rng.choice(list(ctx))
            available = unused(c, batch_pools[c])
            if not available:
                available_contexts = [(name, unused(name, batch_pools[name])) for name in ctx]
                available_contexts = [(name, options) for name, options in available_contexts if options]
                if not available_contexts:
                    raise ValueError(f'insufficient cross-set distinct orders for {batch}')
                c, available = rng.choice(available_contexts)
            append(c, rng.choice(available))
        records.extend(rows)
    return records


def answer_space_report(slot, config, contexts, rows, kernel):
    """Uniform independent distinct-output guessing; all rows included, no exclusions."""
    import math
    attrs = slot['attributes']
    combos = [dict(zip(attrs, values)) for values in itertools.product(*(a['values'] for a in attrs.values()))]
    minimum = config['instances'].get('min_answer_space', 4)
    limit = config['instances'].get('max_context_guess_prob', .05)
    if type(minimum) is not int or minimum < 1 or not 0 < limit <= 1:
        raise ValueError('invalid answer-space limits')
    result = {}
    for batch in SETS:
        result[batch] = {}
        for name, ctx in contexts.items():
            selected = [r for r in rows if r['set']==batch and r['context']==name]
            details = []
            for row in selected:
                outputs = sorted({kernel(row['order'],ctx['world'],params,slot['constants']) for params in combos})
                details.append(dict(id=row['id'],outputs=outputs,count=len(outputs),passed=len(outputs)>=minimum))
            chance = math.prod(1/r['count'] for r in details)
            result[batch][name] = dict(instances=details,uniform_guess_probability=chance,passed=bool(details) and all(r['passed'] for r in details) and chance<=limit)
    return result
