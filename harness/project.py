"""Inputs and content-addressed outputs for independent cases sharing one timeline."""
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from .common import read
from .run_qa_calibration import stage1_config
from .validate_seed import validate
from .symbol_extract import extract
from .stream_vocabulary import file_tokens, identifiers


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def tree(root):
    files = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError(f'symlink in frozen inputs: {path}')
        if path.is_file() and not {'.pytest_cache', '__pycache__'}.intersection(path.parts):
            files[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    if not files:
        raise ValueError(f'empty directory: {root}')
    return files


def safe(root, name):
    path = (root / name).resolve()
    if Path(name).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError(f'path escapes project: {name}')
    return path


def save(path, obj, *, lines=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf8') as tmp:
        if lines:
            for row in obj:
                tmp.write(json.dumps(row, ensure_ascii=False) + '\n')
        else:
            json.dump(obj, tmp, ensure_ascii=False, indent=2)
            tmp.write('\n')
    os.replace(tmp.name, path)


def name_id(name):
    if not isinstance(name, str) or not re.fullmatch('[a-zA-Z0-9_-]+', name):
        raise ValueError('unsafe or missing identifier')
    return name


class Project:
    def __init__(self, path, model=None, config=None):
        path = Path(path).resolve()
        self.path = path
        self.root = path.parent
        self.spec = read(path)
        name_id(self.spec['id'])
        if self.spec.get('depends_on') or len(set(self.spec['people'])) != len(self.spec['people']):
            raise ValueError('expected unique people and independent project cases')
        self.model = model
        self.config = config or stage1_config()
        self.repo = safe(self.root, self.spec['repository'])
        if self.repo == self.root or self.repo.parts[len(self.root.parts)] in {'materials','artifacts','seeds','recipes'}:
            raise ValueError('public repository must be separate from controller inputs')
        self.files = tree(self.repo)
        if any(set(Path(p).parts) & {'.git','__pycache__'} for p in self.files):
            raise ValueError('unclean public repository')
        self.seeds, self.recipes, self.materials = {}, {}, {}
        self.case_errors = {}
        all_entities = set()
        symbols = file_tokens(self.files)
        for relative in self.files:
            if relative.endswith('.py'):
                symbols.update(extract((self.repo/relative).read_text()))
        slots = set()
        expected = []
        for case in self.spec['cases']:
            name_id(case)
            if case in self.seeds:
                raise ValueError('duplicate case')
            seed = read(self.root/'seeds'/f'{case}.yaml')
            recipe = read(self.root/'recipes'/f'{case}.yaml')
            if seed['id'] != case or seed.get('depends_on') or recipe.get('depends_on'):
                raise ValueError('independent cases required')
            paths = recipe['writable_paths']
            if not paths or not set(paths) <= self.files.keys() or slots.intersection(paths):
                raise ValueError('missing or overlapping writable paths')
            slots.update(paths)
            if not set(seed['roles']) <= set(self.spec['people']):
                raise ValueError('unknown project participant')
            material = self.root/'materials'/case
            self.materials[case] = tree(material)
            for overlay in ['reference', *recipe['wrong_solutions']]:
                name_id(overlay)
                if set(tree(material/overlay)) - set(paths):
                    raise ValueError('solution writes outside its case')
            if not recipe['wrong_solutions']:
                raise ValueError('at least one named wrong solution required')
            pairing = recipe['pairing']
            if set(pairing['columns']) != set(seed['qa']['output_schema']):
                raise ValueError('pairing columns must cover the QA answer')
            entities = {str(item[k]) for profile in seed['external_profiles'].values()
                        for item in profile['default'][pairing['items_key']]
                        for k in seed['entity_partition']['id_fields'] if k in item}
            if all_entities & entities:
                raise ValueError('business entity reused across independent cases')
            all_entities.update(entities)
            self.seeds[case], self.recipes[case] = seed, recipe
            for act in seed['acts']:
                expected.append((case, act['id']))
                definition = recipe['acts'][str(act['id'])]
                if not set(definition.get('public_symbols', [])) <= symbols | identifiers(seed['data_schema']):
                    raise ValueError('unverified public symbol in act')
                beats = definition['actions']
                facts = {f['id']: f for f in seed['facts']}
                if not beats or {b['fact'] for b in beats} != set(act['required_facts']):
                    raise ValueError('actions must cover declared act facts')
                for b in beats:
                    clarify = b.get('clarification')
                    if clarify and (clarify['speaker'] not in seed['roles'] or clarify['speaker']==b['speaker']):
                        raise ValueError('clarification must come from another participating person')
                    if b['speaker'] != facts[b['fact']]['role'] or b['speaker'] not in seed['roles']:
                        raise ValueError('action must belong to fact owner')
        if not self.seeds:
            raise ValueError('empty project')
        if len({seed['target_slot'] for seed in self.seeds.values()}) != len(self.seeds):
            raise ValueError('duplicate project behavior slot')
        self.case_errors = {c: errors for c,seed in self.seeds.items() if (errors := validate(seed))}
        schedule = [(s['case_id'], s['act_id']) for s in self.spec['schedule']]
        if Counter(schedule) != Counter(expected):
            raise ValueError('schedule must contain each act exactly once')
        for case in self.seeds:
            ids = [n for c,n in schedule if c == case]
            if ids != sorted(ids):
                raise ValueError(f'out of order: {case}')
        spot = self.spec['coding_spotcheck']
        if spot['case_id'] not in self.seeds or spot['context'] not in ('A','B','C'):
            raise ValueError('unknown Coding spotcheck')
        self.inputs = dict(project=self.spec, seeds=self.seeds, recipes=self.recipes,
                           materials=self.materials, repo=self.files, config=self.config, model=model)
        package = Path(__file__).resolve().parent
        self.inputs['runner'] = {
            p.relative_to(package).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [*package.glob('*.py'), *(package/'memory_adapters').glob('*.py')]
        }
        self.version = digest(self.inputs)
        self.out = self.root/'artifacts'/'projects'/self.version
        self.out.mkdir(parents=True, exist_ok=True)

    @property
    def frozen_repo(self):
        return self.out/'public_repository'

    def freeze_base(self):
        if not self.frozen_repo.exists():
            with tempfile.TemporaryDirectory(dir=self.out) as temp:
                staged = Path(temp)/'repo'
                shutil.copytree(self.repo,staged,ignore=shutil.ignore_patterns('__pycache__','.pytest_cache'))
                if tree(staged) != self.files:
                    raise ValueError('public repository changed during freeze')
                staged.rename(self.frozen_repo)
        if tree(self.frozen_repo) != self.files:
            raise ValueError('frozen public repository changed')

    def case_dir(self, case):
        return self.out/'cases'/case

    def task(self, case):
        recipe = self.recipes[case]
        return dict(instruction=recipe['instruction'], writable_paths=recipe['writable_paths'],
                    hidden_tests=str(self.root/'materials'/case/'tests'),require_base_tests=True,
                    smoke_imports=recipe.get('smoke_imports',[]),
                    test_files=recipe.get('test_files',{c:'test_case.py' for c in 'ABC'}))

    def assert_inputs(self):
        if read(self.path) != self.spec or any(
            read(self.root/'seeds'/f'{c}.yaml') != self.seeds[c] or
            read(self.root/'recipes'/f'{c}.yaml') != self.recipes[c] for c in self.seeds):
            raise ValueError('project definition changed during execution')
        if tree(self.repo) != self.files or any(tree(self.root/'materials'/c) != self.materials[c] for c in self.seeds):
            raise ValueError('frozen project files changed')

