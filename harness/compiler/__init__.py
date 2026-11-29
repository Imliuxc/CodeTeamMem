"""Offline V2 design compiler."""
import hashlib
import importlib.util
import json
from pathlib import Path

import yaml

from . import model
from .checks import check
from .emit import implementations
from .instances import generate

ROOT = Path(__file__).resolve().parents[2]


def read_yaml(path):
    return yaml.safe_load(Path(path).read_text())


def load_kernel(path):
    spec = importlib.util.spec_from_file_location('_v2_kernel', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.evaluate


def load_inputs(project_path, case, construction=None, root=ROOT):
    project_path = Path(project_path).resolve()
    config_path = Path(construction or root / 'harness/construction.yaml').resolve()
    project = read_yaml(project_path)
    if case not in project['cases']:
        raise ValueError(f'Case not in project: {case}')
    domain_dir = root / 'domains' / project['domain']
    recipe = read_yaml(project_path.parent / 'recipes' / f'{case}.yaml')
    for name, spec in recipe['contexts'].items():
        if name.startswith('C'):
            spec.setdefault('kind', model.context_kind(spec))
    slot = read_yaml(domain_dir / 'slots' / f"{recipe['slot']}.yaml")
    slot['_kernel_path'] = str(domain_dir / slot['kernel'])
    return dict(project=project, domain=read_yaml(domain_dir / 'domain.yaml'), recipe=recipe, slot=slot,
                config=read_yaml(config_path), issue=read_yaml(domain_dir / 'issues' / f"{recipe['issue_template']}.yaml"))


def validate_inputs(project, domain, recipe, slot, config):
    maximum = config.get('history', {}).get('max_memory_points_per_event', 1)
    if type(maximum) is not int or maximum < 1:
        raise ValueError('history.max_memory_points_per_event must be a positive integer')
    forbidden = config.get('neutrality', {}).get('field_description_forbidden_terms', [])
    if not isinstance(forbidden, list) or any(not isinstance(term, str) or not term for term in forbidden):
        raise ValueError('neutrality.field_description_forbidden_terms must be a list of non-empty strings')
    noise = domain.get('history_noise')
    if (not isinstance(noise, list) or len(noise) < 2 or
            any(not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k] for k in ('topic', 'role', 'text'))
                or item['role'] not in domain.get('roles', []) or type(item.get('similar_to_memory_point')) is not bool
                for item in noise)):
        raise ValueError('domain.history_noise must contain at least two valid topic/role/text entries')
    chain = recipe['evolution_chain']
    if not chain or not any(e['op'] == 'decide' for e in chain):
        raise ValueError('At least one effective version is required')
    if len({e['id'] for e in chain}) != len(chain):
        raise ValueError('Duplicate evolution event IDs')
    if [e['week'] for e in chain] != sorted(e['week'] for e in chain):
        raise ValueError('Evolution chain must be chronological')
    seen_proposals = set()
    for e in chain:
        if e['op'] not in ('decide', 'propose', 'reject', 'dissent'):
            raise ValueError(f"Unsupported operation: {e['op']}")
        if e['op'] == 'propose':
            seen_proposals.add(e['id'])
        if e['op'] == 'reject' and e['target'] not in seen_proposals:
            raise ValueError('Reject must target an earlier proposal')
        for a, value in e.get('set', {}).items():
            if a not in slot['attributes'] or value not in slot['attributes'][a]['values']:
                raise ValueError(f'Invalid attribute selection: {a}={value}')
    for key in ('qa_count', 'coding_count', 'history_count', 'validation_count', 'min_discriminating_per_wrong', 'id_bytes'):
        if not isinstance(config['instances'][key], int) or config['instances'][key] <= 0:
            raise ValueError(f'instances.{key} must be a positive integer')
    minimum = config['instances'].get('min_answer_space', 4)
    probability = config['instances'].get('max_context_guess_prob', .05)
    if type(minimum) is not int or minimum < 1:
        raise ValueError('instances.min_answer_space must be a positive integer')
    if type(probability) not in (int, float) or not 0 < probability <= 1:
        raise ValueError('instances.max_context_guess_prob must be in (0, 1]')
    if not config['instances']['amount_offsets'] or not config['instances']['frozen_values']:
        raise ValueError('Instance candidate universe must not be empty')
    for name, spec in recipe['contexts'].items():
        if name.startswith('C') and spec.get('kind', model.context_kind(spec)) != model.context_kind(spec):
            raise ValueError(f'Context kind contradicts invalidate: {name}')
    if not {'A', 'B'} <= recipe['contexts'].keys():
        raise ValueError('Contexts A and B are required')


def compile_design(project, domain, recipe, slot, config, issue):
    from ..stage_binding import ConfigView, declarations
    config = ConfigView(config, declarations(1))
    validate_inputs(project, domain, recipe, slot, config)
    line = model.timeline(recipe, slot)
    ctx = model.contexts(recipe, slot, line)
    paths = model.wrong_paths(recipe, slot, line, ctx)
    rows = generate(slot, config, ctx, line, paths, load_kernel(slot['_kernel_path']))
    events = model.skeleton(recipe, project, domain, slot, line, rows)
    sources = implementations(slot, line, paths, events)
    report = check(recipe, project, domain, slot, config, line, ctx, paths, rows, events)
    description_check = check_field_descriptions(domain, slot, issue, config)
    report['checks'].append(description_check)
    report['passed'] = report['passed'] and description_check['passed']
    from .public_text import scan_public_text
    public_scan = scan_public_text(domain, slot, issue, config, ctx, events)
    report['checks'].append(public_scan)
    report['passed'] &= public_scan['passed']
    neutral = not any(word in issue['issue'].format(entry=slot['entry_point']) + issue.get('hint', '') for word in issue['forbidden_words'])
    report['checks'].append(dict(name='issue_neutral', passed=neutral))
    report['passed'] = report['passed'] and neutral
    return dict(timeline=line, skeleton=events, contexts=ctx, instances=rows, wrong_paths=paths, static_check=report, impls=sources)


def check_field_descriptions(domain, slot, issue, config):
    terms = {}

    def add(term, source):
        if isinstance(term, str) and term:
            terms.setdefault(term, set()).add(source)

    for attribute, spec in slot.get('attributes', {}).items():
        for candidate in spec.get('values', []):
            if isinstance(candidate, str) and len(candidate) > 2 and candidate != slot.get('public_default', {}).get(attribute):
                add(candidate, f'slot.attributes.{attribute}.values')
        for candidate, phrase in spec.get('phrases', {}).items():
            if candidate == slot.get('public_default', {}).get(attribute):
                continue
            add(phrase, f'slot.attributes.{attribute}.phrases')
        for phrases in spec.get('exposure_phrases', {}).values():
            for phrase in phrases if isinstance(phrases, list) else [phrases]:
                add(phrase, f'slot.attributes.{attribute}.exposure_phrases')
    for term in issue.get('forbidden_words', []):
        add(str(term), 'issue.forbidden_words')
    for term in config.get('neutrality', {}).get('field_description_forbidden_terms', []):
        add(term, 'construction.neutrality.field_description_forbidden_terms')

    for term in config.get('neutrality', {}).get('extra_terms', []):
        add(term, 'construction.neutrality.extra_terms')

    fields = {}
    for group in ('entity_fields', 'world_vars'):
        descriptions = domain.get(group, {})
        if not isinstance(descriptions, dict):
            fields[group] = {'description': descriptions, 'violations': [{'term': None, 'sources': ['invalid_mapping']}]}
            continue
        for name, description in descriptions.items():
            violations = []
            if not isinstance(description, str) or not description:
                violations.append({'term': None, 'sources': ['description_must_be_non_empty_string']})
            else:
                lowered = description.lower()
                for term, sources in sorted(terms.items()):
                    if term.lower() in lowered:
                        violations.append({'term': term, 'sources': sorted(sources)})
            fields[f'{group}.{name}'] = {'description': description, 'violations': violations}
    return {
        'name': 'field_descriptions_neutral',
        'passed': bool(fields) and all(not row['violations'] for row in fields.values()),
        'detail': {
            'denominator': len(fields),
            'included': ['domain.entity_fields', 'domain.world_vars'],
            'term_sources': {term: sorted(sources) for term, sources in sorted(terms.items())},
            'fields': fields,
            'boundary': '子串机械扫描；不证明语义中立，未命中不等于没有隐含规则。',
        },
    }


def fingerprint(project_path, construction=None, root=ROOT):
    project_path = Path(project_path).resolve()
    config_path = Path(construction or root / 'harness/construction.yaml').resolve()
    project = read_yaml(project_path)
    files = {'project.yaml': project_path, 'construction.yaml': config_path}
    for case in project['cases']:
        recipe_path = project_path.parent / 'recipes' / f'{case}.yaml'
        files[f'recipes/{case}.yaml'] = recipe_path
        recipe = read_yaml(recipe_path)
        domain = root / 'domains' / project['domain']
        slot_path = domain / 'slots' / f"{recipe['slot']}.yaml"
        slot = read_yaml(slot_path)
        for relative in ('domain.yaml', f"slots/{recipe['slot']}.yaml", slot['kernel'], f"issues/{recipe['issue_template']}.yaml"):
            files[f'domain/{relative}'] = domain / relative
    domain = root / 'domains' / project['domain']
    for path in (domain / 'repo_base').rglob('*'):
        if path.is_file() and not {'__pycache__', '.pytest_cache'}.intersection(path.parts):
            files['repo_base/' + path.relative_to(domain / 'repo_base').as_posix()] = path
    for path in (root / 'harness').glob('*.py'):
        files['harness/' + path.name] = path
    for path in (root / 'harness/memory_adapters').glob('*.py'):
        files['harness/memory_adapters/' + path.name] = path
    files['execution.yaml'] = root / 'harness/config.yaml'
    for name in ('SPEC.md', 'DESIGN_V2.md', 'harness/V2_NOTES.md'):
        files['standards/' + name] = root / name
    for path in Path(__file__).parent.rglob('*'):
        if path.is_file() and '__pycache__' not in path.parts:
            files['compiler/' + path.relative_to(Path(__file__).parent).as_posix()] = path
    digest = hashlib.sha256()
    for name, path in sorted(files.items()):
        data = path.read_bytes()
        digest.update(name.encode() + b'\0' + str(len(data)).encode() + b'\0' + data)
    return digest.hexdigest()


def compile_project(project_path, case=None, construction=None):
    project_path = Path(project_path).resolve()
    project = read_yaml(project_path)
    version = fingerprint(project_path, construction)
    results = []
    slots = [read_yaml(project_path.parent / 'recipes' / f'{c}.yaml')['slot'] for c in project['cases']]
    for selected in ([case] if case else project['cases']):
        data = compile_design(**load_inputs(project_path, selected, construction))
        report = data['static_check']
        unique = len(slots) == len(set(slots))
        report['checks'].append(dict(name='unique_project_slots', passed=unique))
        report['passed'] &= unique
        dest = project_path.parent / 'artifacts' / version / 'stage1_compile' / selected
        dest.mkdir(parents=True, exist_ok=True)
        files = {f'{name}.json': json.dumps(value, ensure_ascii=False, indent=2) + '\n' for name, value in data.items() if name != 'impls'}
        files.update({f'impls/{name}.py': text for name, text in data['impls'].items()})
        for relative, text in files.items():
            path = dest / relative
            if path.exists():
                if path.read_text() != text:
                    raise ValueError(f'Refusing to overwrite differing artifact: {path}')
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        results.append(dict(case=selected, path=str(dest), files=sorted(files), passed=report['passed'],
                            checks_passed=sum(c['passed'] for c in report['checks']), checks_total=len(report['checks']),
                            failed_checks=[c['name'] for c in report['checks'] if not c['passed']], instances=len(data['instances'])))
    return results
