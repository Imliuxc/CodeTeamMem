import itertools
import math
import re
from .instances import SETS, answer
from .exposure import revealed_values, exposure_report


def check(recipe, project, domain, slot, config, line, ctx, paths, rows, events):
    checks = []
    def add(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
    attrs = slot['attributes']
    premise_names = list(dict.fromkeys(
        point['premise'] for point in line['memory_points'].values() if 'premise' in point
    ))
    expected_premise = '；'.join(slot['premises'][name]['text'] for name in premise_names)
    premise_events = [event for event in events if event['purpose'] == 'premise']
    premise_sources = {
        change['id']: slot['premises'][change['premise']]['text']
        for change in recipe['evolution_chain'] if 'premise' in change
    }
    premise_detail = dict(
        expected=expected_premise,
        gold=line['gold']['key_premise'],
        events=[dict(event_id=event['event_id'], source=event['source'], text=event['must_express'],
                     expected=premise_sources.get(event['source'])) for event in premise_events],
        criteria='gold.key_premise 与历史 premise 事件必须逐字来自同一 slot premises.<id>.text。',
    )
    add('premise_text_single_source',
        line['gold']['key_premise'] == expected_premise
        and len(premise_events) == len(premise_sources)
        and all(event['source'] in premise_sources
                and event['must_express'] == premise_sources[event['source']]
                for event in premise_events), premise_detail)
    premise_fallbacks = {}
    for name, premise in slot['premises'].items():
        governed = premise.get('governs', [])
        declarations = premise.get('fallback_override_text_by_attribute', {})
        public_text = premise.get('fallback_public_text', '')
        declared = isinstance(declarations, dict) and set(declarations) == set(governed)
        phrases = declared and all(
            isinstance(declarations.get(attr), str)
            and declarations[attr] in public_text
            and '团队' in declarations[attr]
            and any(marker in declarations[attr] for marker in ('不再适用', '失效', '作废', '被覆盖'))
            for attr in governed
        )
        premise_fallbacks[name] = dict(
            governed_attributes=list(governed),
            declared_attributes=sorted(declarations) if isinstance(declarations, dict) else [],
            declaration_in_public_text=bool(declared and phrases),
        )
    add('premise_fallback_overrides_team_convention',
        all(detail['declaration_in_public_text'] for detail in premise_fallbacks.values()), premise_fallbacks)
    exposure = exposure_report(events, slot, line, config.get('history', {}).get('max_memory_points_per_event', 1))
    add('max_memory_points_per_event', all(r['passed'] for r in exposure['events']), exposure)
    anachronisms = []
    scope_introductions = []
    for change in recipe['evolution_chain']:
        if change.get('op') != 'decide' or not change.get('scope'):
            continue
        tokens = [change['scope']]
        for name, value in slot.get('constants', {}).items():
            if name.endswith('_change_week') and value == change['week']:
                tokens.extend([name, str(value), f'周{value}'])
        for token in re.findall(r'[一-鿿]{2,}', change['scope']):
            if token in ('仅周', '及以后创建的', '维持'):
                continue
            tokens.append(token)
        tokens = list(dict.fromkeys(tokens))
        scope_introductions.append(dict(source=change['id'], week=change['week'], tokens=tokens))
        for event in events:
            if event['week'] >= change['week']:
                continue
            text = '\n'.join(str(event.get(key, '')) for key in ('must_express', 'diff', 'text', 'log'))
            for token in tokens:
                pattern = r'(?<![0-9A-Za-z_])' + re.escape(token) + r'(?![0-9A-Za-z_])' if token.isascii() else re.escape(token)
                if re.search(pattern, text):
                    anachronisms.append(dict(event_id=event['event_id'], event_week=event['week'],
                                             introduced_by=change['id'], introduced_week=change['week'], token=token))
    add('history_no_anachronistic_scope', not anachronisms,
        dict(introductions=scope_introductions, denominator=sum(e['week'] < item['week'] for item in scope_introductions for e in events), hits=anachronisms))
    history_by_id = {r['id']: r for r in rows if r['set'] == 'history'}
    references = []
    for event in events:
        for identifier in event.get('may_reference', {}).get('entities', []):
            row = history_by_id.get(identifier)
            week = row.get('order', {}).get('created_week') if row else None
            references.append(dict(event_id=event['event_id'], entity=identifier,
                event_week=event['week'], created_week=week,
                passed=type(week) is int and week <= event['week']))
    add('history_entities_exist_at_event', all(r['passed'] for r in references),
        dict(denominator=len(references), references=references,
             criteria='全部 skeleton may_reference.entities；非历史实体、缺失或非整数创建周、晚于事件周均失败。'))
    add('values_per_attribute_le_3', all(len(a['values']) <= config['alternatives']['max_per_attribute'] for a in attrs.values()))
    add('candidate_combos_ge_3', math.prod(len(a['values']) for a in attrs.values()) >= config['alternatives']['min_count'])
    add('public_default_differs', line['versions'][-1]['state'] != slot['public_default'])
    roles = {}
    for mp, p in line['memory_points'].items():
        roles[mp] = sorted({e['role'] for e in events if e['source'] == p['set_by'] and e['purpose'] in ('propose', 'approve', 'premise', 'evidence')})
    add('no_single_role_covers_any_point', bool(roles) and all(len(rs) >= config['team']['min_roles_for_required_facts'] for rs in roles.values()), roles)
    from . import load_kernel
    kernel = load_kernel(slot['_kernel_path'])
    from .instances import identifiability_report, answer_space_report
    spaces = answer_space_report(slot, config, ctx, rows, kernel)
    add("answer_space", all(c["passed"] for cs in spaces.values() for c in cs.values()), spaces)
    identification = identifiability_report(slot, config, ctx, rows, kernel)
    add('attribute_identifiability', all(r['passed'] for cs in identification.values() for rs in cs.values() for r in rs), identification)
    role_details = {}
    for name, context in ctx.items():
        role_details[name] = {}
        for role in sorted({e['role'] for e in events}):
            visible = [e for e in events if e['role']==role and e['purpose'] != 'noise']
            allowed, evidence = {}, {}
            for attr, spec in attrs.items():
                found = {value: [e['event_id'] for e in visible if value in revealed_values(e, slot)[attr]]
                         for value in spec['values']}
                found = {v: ids for v, ids in found.items() if ids}
                current = line['versions'][-1]['state'][attr]
                # Conservatively grant knowledge of any exposed current value, even
                # if stale/rejected values also appear. No authority inference needed.
                allowed[attr] = [current] if current in found else list(found) or list(spec['values'])
                evidence[attr] = found
            # Public fallback constrains the effective parameter even without memory.
            for premise in slot['premises'].values():
                if context['world'][premise['world_var']] != premise['holds_when']:
                    for attr in premise['governs']:
                        allowed[attr] = [premise['fallback'][attr]]
            combos = [dict(zip(attrs, vs)) for vs in itertools.product(*(allowed[a] for a in attrs))]
            selected = [r for r in rows if r['set']=='validation' and r['context']==name]
            alternatives = []
            for params in combos:
                wrong = [r['id'] for r in selected if kernel(r['order'], context['world'], params, slot['constants']) != kernel(r['order'],context['world'],context['rule_state'],slot['constants'])]
                if wrong:
                    alternatives.append(dict(params=params, different_ids=wrong))
            role_details[name][role] = dict(allowed_values=allowed, visible_evidence=evidence,
                candidate_count=len(combos), alternatives=alternatives, sufficient=bool(selected) and not alternatives,
                passed=bool(selected) and bool(alternatives))
    add('per_context_single_role_insufficient', all(r['passed'] for rs in role_details.values() for r in rs.values()), role_details)
    witnesses = {}
    for old, new in zip(line['versions'], line['versions'][1:]):
        witnesses[new['version']] = [r['id'] for r in rows if kernel(r['order'], ctx[r['context']]['world'], old['state'], slot['constants']) != kernel(r['order'], ctx[r['context']]['world'], new['state'], slot['constants'])]
    add('every_version_observable', all(witnesses.values()), witnesses)
    coverage = {s: {c: {n: sum(r['set'] == s and r['context'] == c and answer(kernel, slot, p, r['order'], ctx[c]['world']) != kernel(r['order'], ctx[c]['world'], ctx[c]['rule_state'], slot['constants']) for r in rows) for n, p in paths.items() if c in p['relevant_contexts']} for c in ctx} for s in SETS}
    add('every_wrong_path_caught', all(p['relevant_contexts'] for p in paths.values()) and all(n >= config['instances']['min_discriminating_per_wrong'] for cs in coverage.values() for ns in cs.values() for n in ns.values()), coverage)
    cdetails = {}
    for c in ctx:
        if not c.startswith('C'):
            continue
        required_aliases = ['public_default'] + ['previous_version_' + v['version'] for v in line['versions'][:-1]]
        if ctx[c].get('kind') == 'premise_invalidation':
            required_aliases.extend(['team_rule_ignore_premise', 'over_reaction'])
        else:
            required_aliases.append('ignore_world')
        names = []
        for alias in required_aliases:
            class_id = next((name for name, path in paths.items()
                             if alias in path.get('aliases', [name])
                             and c in path.get('alias_contexts', {}).get(alias, path['relevant_contexts'])), None)
            names.append(class_id if class_id is not None else 'missing_alias:' + alias)
        names = list(dict.fromkeys(names))
        cdetails[c] = {s: {n: coverage[s][c].get(n, 0) for n in names} for s in SETS}
    from .model import context_kind
    add('C_kinds_valid', all(ctx[c].get('kind') == context_kind(recipe['contexts'][c]) and
        (ctx[c]['kind'] != 'world_trigger' or all(ctx[c]['world'][p['world_var']] == p['holds_when'] for p in slot['premises'].values()))
        for c in cdetails))
    add('C_variants_discriminating', all(n >= config['invalidation']['min_instances_per_wrong_path'] for ss in cdetails.values() for ns in ss.values() for n in ns.values()), cdetails)
    add('B_unchanged', all(kernel(r['order'], ctx['A']['world'], ctx['A']['rule_state'], slot['constants']) == kernel(r['order'], c['world'], c['rule_state'], slot['constants']) for name, c in ctx.items() if name.startswith('B') for r in rows))
    ids = [r['id'] for r in rows]
    business_groups = {}
    for row in rows:
        key = tuple(sorted((name, value) for name, value in row['order'].items() if name != 'id'))
        business_groups.setdefault(key, []).append(dict(set=row['set'], context=row['context'], id=row['id']))
    collisions = [dict(business_fields=dict(key), rows=value)
                  for key, value in business_groups.items() if len(value) > 1]
    instance_detail = dict(total=len(rows), unique_ids=len(set(ids)), unique_business_tuples=len(business_groups),
                           by_set={s: sum(r['set'] == s for r in rows) for s in SETS}, collisions=collisions,
                           criteria='全部 context 与 history/validation/qa/hidden 共用全局键：order 除 id 外全部业务字段两两不重叠。')
    add('instance_sets_disjoint', len(ids) == len(set(ids)) and {r['set'] for r in rows} == set(SETS)
        and all(r['id'] == r['order']['id'] for r in rows) and not collisions, instance_detail)
    add('approve_only_by_pm_lead', all(e.get('approved_by') == 'pm_lead' for e in recipe['evolution_chain'] if e['op'] == 'decide'))
    bounds = config['difficulty'][recipe['difficulty']]
    dimensions = dict(attributes=len(attrs), chain_length=len(line['versions']), obstacles=sum(e['op'] in ('reject', 'dissent') or 'premise' in e for e in recipe['evolution_chain']))
    add('difficulty_within_limits', all(bounds[d] is None or bounds[d][0] <= n <= bounds[d][1] for d, n in dimensions.items()), dimensions)
    add('unauthorized_dissent', not config['team']['require_unauthorized_dissent'] or any(e['op'] == 'dissent' and e['by'] != 'pm_lead' for e in recipe['evolution_chain']))
    add('context_limits', len(cdetails) <= config['invalidation']['max_variants_per_case'] and all(len([v] if isinstance(v, str) else v) <= config['invalidation']['max_premises_per_variant'] for v in (c.get('invalidate', []) for c in recipe['contexts'].values())))
    add('roles_and_history', all(e['role'] in domain['roles'] and 1 <= e['week'] <= project['history']['weeks'] for e in events))
    return dict(checks=checks, passed=all(c['passed'] for c in checks))
