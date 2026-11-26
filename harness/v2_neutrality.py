"""Offline public surface checks; generated implementations are trusted compiler code."""
import ast
import io
import itertools
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tokenize

from .compiler.emit import implementation


def candidate_sources(inputs, design):
    slot = inputs['slot']
    attributes = list(slot['attributes'])
    sources = dict(design['impls'])
    for index, values in enumerate(itertools.product(*(slot['attributes'][a]['values'] for a in attributes))):
        sources[f'candidate_{index}'] = implementation(slot, dict(zip(attributes, values)))
    return sources


def check_neutrality(repo, issue, sources):
    repo = Path(repo)
    violations = []
    words = [*issue['forbidden_words'], 'default', '默认']
    surfaces = {'issue': issue['issue'] + issue.get('hint', '')}
    for path in sorted(repo.rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts:
            relative = path.relative_to(repo).as_posix()
            text = path.read_text()
            surfaces[relative] = text
            if path.suffix == '.py':
                try:
                    if any(t.type == tokenize.COMMENT for t in tokenize.generate_tokens(io.StringIO(text).readline)):
                        violations.append(relative + ': comment')
                    tree = ast.parse(text)
                    if any(isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(n) for n in ast.walk(tree)):
                        violations.append(relative + ': docstring')
                except (SyntaxError, tokenize.TokenError):
                    violations.append(relative + ': invalid Python')
    for name, text in surfaces.items():
        for word in words:
            if word.lower() in (name + '\n' + text).lower():
                violations.append(name + ': forbidden word ' + word)
    results = {}
    entry = issue['writable'][0]
    if len(issue['writable']) != 1:
        raise ValueError('one implementation file required')
    with tempfile.TemporaryDirectory(prefix='ctm-v2-neutrality-') as tmp:
        public = Path(tmp) / 'repo'
        shutil.copytree(repo, public, ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache'))
        target = (public / entry).resolve()
        if not target.is_relative_to(public.resolve()) or not target.is_file():
            raise ValueError('implementation path outside public repository')
        for name, source in sources.items():
            target.write_text(source)
            result = subprocess.run([sys.executable, '-B', '-m', 'pytest', 'tests_base', '-q',
                                     '-p', 'no:cacheprovider', '--confcutdir=' + str(public)],
                                    cwd=public, env={**os.environ, 'PYTHONPATH': str(public),
                                                    'PYTHONDONTWRITEBYTECODE': '1',
                                                    'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1'},
                                    capture_output=True, text=True, timeout=60)
            results[name] = {'passed': result.returncode == 0, 'returncode': result.returncode,
                             'output': result.stdout + result.stderr}
    checks = [dict(name='neutrality_scan', passed=not violations, violations=violations),
              dict(name='tests_base_neutral', passed=bool(results) and all(r['passed'] for r in results.values()),
                   denominator=len(results), implementations=results)]
    return {'passed': all(c['passed'] for c in checks), 'checks': checks,
            'criteria': 'Scan only public base and issue/hint. Every supplied compiler implementation must pass interface tests; missing/invalid evidence fails. This is static evidence, not a model bias measurement.'}


def static_check(project, case):
    inputs, design = project.inputs[case], project.compiled[case]
    return check_neutrality(project.repo, inputs['issue'], candidate_sources(inputs, design))
