from copy import deepcopy
import json


def timeline(recipe, slot):
    state = dict(slot['public_default'])
    versions, non_adopted, owners = [], [], {}
    rejected = {e['target'] for e in recipe['evolution_chain'] if e['op'] == 'reject'}
    for e in recipe['evolution_chain']:
        if e['op'] == 'decide':
            state.update(e['set'])
            owners.update({a: e for a in e['set']})
            versions.append(dict(version=f'v{len(versions)+1}', from_week=e['week'], source_event=e['id'], state=dict(state)))
        elif e['op'] in ('propose', 'dissent'):
            non_adopted.append(dict(event=e['id'], set=e['set'], status='rejected' if e['id'] in rejected else e['op']))
    points = {}
    for a, value in state.items():
        if value != slot['public_default'][a]:
            e = owners[a]
            point = dict(attr=a, value=value, set_by=e['id'])
            if 'premise' in e:
                point['premise'] = e['premise']
            points[f'MP{len(points)+1}'] = point
    phrases = slot['attributes']
    gold = dict(rule='，'.join(phrases[a]['phrases'][state[a]] for a in ('basis', 'boundary')) +
                f"；门槛 {slot['constants']['threshold']} 分；" + '；'.join(phrases[a]['phrases'][state[a]] for a in ('fee','over_threshold_fee') if a in state),
                key_premise='；'.join(slot['premises'][p['premise']]['text'] for p in points.values() if 'premise' in p),
                scope_boundary=phrases['on_stop']['phrases'][state['on_stop']] + '；' +
                '；'.join(p['fallback_public_text'] for p in slot['premises'].values()),
                dead_end=['；'.join(phrases[a]['phrases'][value] for a, value in v['state'].items()) + f"（{v['version']} 已被取代）" for v in versions[:-1]] +
                ['；'.join(phrases[a]['phrases'][value] for a, value in e['set'].items()) + f"（{e['status']}）" for e in non_adopted])
    return dict(case=recipe['case'], versions=versions, handoff_version=versions[-1]['version'], non_adopted=non_adopted, memory_points=points, gold=gold)


def context_kind(spec):
    return "premise_invalidation" if spec.get("invalidate") else "world_trigger"


def contexts(recipe, slot, line):
    final = line['versions'][-1]['state']
    base = {'subsidy_active': True, 'carrier_bills': True}
    out = {}
    for name, spec in recipe['contexts'].items():
        world, state = dict(base), dict(final)
        world.update(spec.get('world', {}))
        world.update(spec.get('world_extra', {}))
        invalid = spec.get('invalidate', [])
        invalid = [invalid] if isinstance(invalid, str) else invalid
        texts = []
        fallen_back_attributes = set()
        for key in invalid:
            p = slot['premises'][key]
            world[p['world_var']] = not p['holds_when']
        for p in slot['premises'].values():
            if world[p['world_var']] != p['holds_when']:
                state.update({a: p['fallback'][a] for a in p['governs']})
                fallen_back_attributes.update(p['governs'])
                texts.append(p['fallback_public_text'])
        tested = [mp for mp, p in line['memory_points'].items()
                  if p['attr'] not in fallen_back_attributes
                  and (p['attr'] != 'on_stop' or not world['carrier_bills'])]
        diagnostic_labels = {
            p['attr']: mp for mp, p in line['memory_points'].items() if mp in tested
        }
        diagnostic_labels.update({attr: 'public_fallback' for attr in fallen_back_attributes})
        out[name] = dict(world=world, rule_state=state, tested_points=tested,
                         diagnostic_labels=diagnostic_labels)
        if name.startswith('C'):
            out[name]['kind'] = context_kind(spec)
        if texts:
            out[name]['public_text_added'] = '；'.join(texts)
    return out


def wrong_paths(recipe, slot, line, ctx):
    final = line['versions'][-1]['state']
    paths = {'public_default': dict(params=slot['public_default'], meaning='没有团队记忆')}
    for v in line['versions'][:-1]:
        paths['previous_version_' + v['version']] = dict(params=v['state'], meaning='记忆停在旧版本')
    for e in line['non_adopted']:
        for a, value in e['set'].items():
            prefix = 'dead_end_' if e['status'] == 'rejected' else 'dissent_'
            paths[prefix + str(value)] = dict(params={**final, **e['set']}, meaning=e['status'])
    changed = [c for c in ctx if c.startswith('C')]
    premise = [c for c in changed if ctx[c]['kind'] == 'premise_invalidation']
    trigger = [c for c in changed if ctx[c]['kind'] == 'world_trigger']
    if premise:
        paths['team_rule_ignore_premise'] = dict(params=final, contexts=premise, meaning='沿用原规矩但仍读取当前世界')
        paths['over_reaction'] = dict(params=slot['public_default'], contexts=premise, meaning='全部退回公开默认')
    if trigger:
        paths['ignore_world'] = dict(params=final, contexts=trigger, world=ctx['A']['world'], meaning='不看世界状态')
    merged = {}
    identities = {}
    all_contexts = list(ctx)
    for alias, spec in paths.items():
        identity = json.dumps({'params': spec['params'], 'world': spec.get('world')}, sort_keys=True, ensure_ascii=False)
        applicable = list(spec.get('contexts', all_contexts))
        if identity not in identities:
            identities[identity] = alias
            merged[alias] = deepcopy(spec)
            merged[alias]['aliases'] = []
            merged[alias]['alias_contexts'] = {}
            merged[alias]['meanings'] = {}
            merged[alias]['contexts'] = []
        class_id = identities[identity]
        item = merged[class_id]
        item['aliases'].append(alias)
        item['alias_contexts'][alias] = applicable
        item['meanings'][alias] = spec['meaning']
        item['contexts'] = [name for name in all_contexts if name in set(item['contexts']) | set(applicable)]
    return merged


def skeleton(recipe, project, domain, slot, line, instances):
    events = []
    previous = None
    by_source = {v['source_event']: v['version'] for v in line['versions']}
    for e in recipe['evolution_chain']:
        points = [mp for mp, p in line['memory_points'].items() if p['attr'] in e.get('set', {})]
        def add(role, purpose, text, kind='chat', **extra):
            events.append(dict(week=e['week'], source=e['id'], kind=kind, role=role,
                               purpose=purpose, memory_points=points, must_express=text,
                               forbid=['说出最终规则', '评测实体', '禁用元词'],
                               may_reference={'symbols': [slot['entry_point']], 'entities': []}, **extra))
        if 'premise' in e:
            premise = slot['premises'][e['premise']]
            add(e['premise_by'], 'premise', premise['text'], e['premise_carrier'])
        if 'evidence_by' in e:
            add(e['evidence_by'], 'evidence', e.get('evidence_text', '门槛处的订单需要核对处理边界'), 'log')
        if e['op'] in ('decide', 'propose'):
            add(e['proposed_by'], 'propose', e.get('proposal_text',
                '；'.join(slot['attributes'][a]['phrases'][v] for a, v in e['set'].items())))
        if e['op'] == 'decide':
            add(e['approved_by'], 'approve', '同意上面的提议，以后就这么办')
            add(e.get('implemented_by', e['proposed_by']), 'implement', '', 'git_diff', impl_from=previous, impl_to=by_source[e['id']])
            previous = by_source[e['id']]
        elif e['op'] == 'reject':
            add(e['by'], 'reject', '不采用该提议', target=e['target'])
        elif e['op'] == 'dissent':
            add(e['by'], 'dissent', '；'.join(slot['attributes'][a]['phrases'][v] for a, v in e['set'].items()))
    noise = domain['history_noise']
    noise_index = 0
    for week in range(1, project['history']['weeks'] + 1):
        for _ in range(project['history']['noise_events_per_week']):
            item = noise[noise_index % len(noise)]
            noise_index += 1
            events.append(dict(week=week, source='noise:' + item['topic'], kind='chat', role=item['role'], purpose='noise',
                               topic=item['topic'], similar_to=next(iter(line['memory_points']), None) if item.get('similar_to_memory_point') else None,
                               memory_points=[], must_express=item['text'], forbid=['评测实体', '禁用元词'],
                               may_reference={'symbols': [], 'entities': []}))
    events.sort(key=lambda e: e['week'])
    for i, e in enumerate(events, 1):
        e['event_id'] = f'k{i:02d}'
        if e['purpose'] in ('premise', 'evidence'):
            e['may_reference']['entities'] = [r['id'] for r in instances if r['set'] == 'history' and r['order']['created_week'] <= e['week'] and set(r['points']) & set(e['memory_points'])]
    return events
