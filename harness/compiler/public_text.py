"""Mechanical public-surface leak detection, excluding team-history events."""
from pathlib import Path
import re


def scan_public_text(domain, slot, issue, config, contexts, history=None):
    surfaces = {}
    for group in ('entity_fields', 'world_vars'):
        for field, text in domain.get(group, {}).items():
            surfaces[f'domain.yaml:{group}.{field}'] = text
    surfaces['domain.yaml:public_policy'] = domain.get('public_policy', '')
    for name, context in contexts.items():
        surfaces[f'contexts.json:{name}.public_text_added'] = context.get('public_text_added', '')
    for key in ('issue', 'hint', 'signature'):
        surfaces[f'issues/{issue.get("template", "issue")}.yaml:{key}'] = issue.get(key, '')
    repo = Path(slot['_kernel_path']).parent.parent / 'repo_base'
    for path in sorted(repo.rglob('*')):
        if path.is_file() and not {'__pycache__', '.pytest_cache'}.intersection(path.parts):
            surfaces['repo_base/' + path.relative_to(repo).as_posix()] = path.read_text()
    # Full candidate phrases and distinct scalar values, not bare concept names.
    terms = set(issue.get('forbidden_words', []))
    terms.update(config.get('neutrality', {}).get('extra_terms', []))
    for attribute, spec in slot['attributes'].items():
        default = slot['public_default'][attribute]
        for value in spec['values']:
            if value == default:
                continue
            if isinstance(value, int) or (isinstance(value, str) and len(value) > 2):
                terms.add(str(value))
            for key in ('phrases', 'exposure_phrases'):
                phrases = spec.get(key, {}).get(value, [])
                terms.update([phrases] if isinstance(phrases, str) else phrases)
    constants = config.get('neutrality', {}).get('team_decision_constants', [])
    repo_numeric_terms = set()
    for name in constants:
        value = slot.get('constants', {}).get(name)
        if type(value) in (int, float):
            repo_numeric_terms.add(str(value))
    for attribute, spec in slot['attributes'].items():
        default = slot['public_default'][attribute]
        repo_numeric_terms.update(str(value) for value in spec['values']
                                  if value != default and type(value) in (int, float))
    hits = []
    hit_keys = set()

    def hit(file, text, term):
        key = (file, term)
        if key not in hit_keys:
            hits.append(dict(file=file, text=text, term=term))
            hit_keys.add(key)

    vocabulary = config.get('neutrality', {}).get('concept_terms', {})
    history_text = '\n'.join(str(e.get('must_express', '')) + str(e.get('diff', '')) for e in history or [])
    for field, concepts in vocabulary.items():
        if not isinstance(concepts, list) or not concepts or any(not isinstance(t, str) or not t for t in concepts):
            raise ValueError('concept_terms requires nonempty lists of concept names')
        file = 'domain.yaml:' + field
        text = surfaces.get(file, '')
        if not any(t in text and (history is None or t in history_text) for t in concepts):
            hit(file, text, 'concept mismatch: '+', '.join(concepts))
    for file, text in surfaces.items():
        if not isinstance(text, str):
            hit(file, repr(text), 'invalid text')
            continue
        scanned = text
        for term in sorted(terms):
            pattern = r'(?<![0-9A-Za-z_])' + re.escape(term) + r'(?![0-9A-Za-z_])' if term.isascii() else re.escape(term)
            if re.search(pattern, scanned, re.I):
                hit(file, text, term)
        for name in constants:
            value = slot.get('constants', {}).get(name)
            if value is None:
                hit('construction.yaml', name, 'unknown decision constant')
            elif re.search(r'\b' + re.escape(name) + r'\b', scanned):
                hit(file, text, f'{name}={value}')
        if file.startswith('repo_base/'):
            for term in sorted(repo_numeric_terms):
                if re.search(r'(?<![0-9A-Za-z_])' + re.escape(term) + r'(?![0-9A-Za-z_])', scanned):
                    hit(file, text, term)
    return dict(name='public_text_leaks', passed=not hits, detail=dict(
        denominator=len(surfaces), surfaces=surfaces, hits=hits,
        criteria='全部公开文本；排除团队历史，仅允许公开默认值。前提回退句也不得包含非公开默认候选短语、别名或值 token；repo_base 源码与 tests_base 额外扫描团队决策常量的数值及非公开默认的数值候选。数字/ASCII整词匹配，中文短语匹配；不证明语义无泄漏。'))
