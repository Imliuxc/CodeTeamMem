import itertools
import random

SETS = ('history', 'validation', 'qa', 'hidden')


def answer(kernel, slot, path, order, world):
    return kernel(order, path.get('world', world), path['params'], slot['constants'])


def candidates(slot, config):
    amounts = [slot['constants']['threshold'] + offset for offset in config['instances']['amount_offsets']]
    for paid, store, settled, frozen in itertools.product(amounts, amounts, amounts, config['instances']['frozen_values']):
        yield dict(paid_cents=paid, store_list_cents=store, settled_cents=settled, frozen=frozen)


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
    relevance = {}
    for name, path in paths.items():
        relevance[name] = [c for c in path.get('contexts', ctx) if any(
            answer(kernel, slot, path, o, ctx[c]['world']) != kernel(o, ctx[c]['world'], ctx[c]['rule_state'], slot['constants']) for o in pool)]
        path['relevant_contexts'] = relevance[name]
    records = []
    counts = dict(history=config['instances']['history_count'], validation=config['instances']['validation_count'],
                  qa=config['instances']['qa_count'], hidden=config['instances']['coding_count'])
    k = config['instances']['min_discriminating_per_wrong']
    for batch in SETS:
        rows = []
        def append(c, o):
            world, state = ctx[c]['world'], ctx[c]['rule_state']
            expected = kernel(o, world, state, slot['constants'])
            wrong = {name: answer(kernel, slot, p, o, world) for name, p in paths.items() if c in relevance[name]}
            wrong = {name: value for name, value in wrong.items() if value != expected}
            points = []
            for mp, p in line['memory_points'].items():
                if mp not in ctx[c]['tested_points']:
                    continue
                a = p['attr']
                alternatives = slot['attributes'][a]['values']
                if any(kernel(o, world, {**state, a: v}, slot['constants']) != expected for v in alternatives):
                    points.append(mp)
            identifier = rng.randbytes(config['instances']['id_bytes']).hex()
            rows.append(dict(set=batch, id=identifier, context=c, order={**o, 'id': identifier}, expected=expected, points=points, wrong_answers=wrong))
        for c, context in ctx.items():
            targets = [n for n in paths if c in relevance[n]]
            required = max(k, config['invalidation']['min_instances_per_wrong_path']) if c.startswith('C') else k
            for name in targets:
                witnesses = [o for o in pool if answer(kernel, slot, paths[name], o, context['world']) != kernel(o, context['world'], context['rule_state'], slot['constants'])]
                while sum(name in r['wrong_answers'] and r['context'] == c for r in rows) < required:
                    append(c, rng.choice(witnesses))
        if batch != 'history':
            for c, context in ctx.items():
                for req in identifiability_requirements(slot, config, context, kernel):
                    if not req['active']:
                        continue
                    if any(r['context']==c and contrast(kernel,slot,context,req,r['order']) for r in rows):
                        continue
                    witnesses = [o for o in pool if contrast(kernel,slot,context,req,o)]
                    if not witnesses:
                        raise ValueError(f"Unidentifiable {batch}/{c}/{req['attribute']}/{req['setting']}: {req['left']} vs {req['right']}")
                    append(c, witnesses[0])
        while len(rows) < counts[batch]:
            append(rng.choice(list(ctx)), rng.choice(pool))
        records.extend(rows)
    return records
