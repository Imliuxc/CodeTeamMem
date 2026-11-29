"""V2 project inputs and compiled, version-bound construction evidence."""
from pathlib import Path
import shutil
import tempfile

from . import compiler
from .common import read
from .project import digest, name_id, save, tree
from .run_qa_calibration import stage1_config


class V2Project:
    def __init__(self, path, *, construction=None, execution=None):
        self.path = Path(path).resolve()
        self.root = self.path.parent
        self.spec = read(self.path)
        if 'fallback_subnet_pool' in self.spec:
            import ipaddress
            pool = ipaddress.ip_network(self.spec['fallback_subnet_pool'], strict=True)
            if pool.version != 4 or pool.prefixlen > 28:
                raise ValueError('fallback_subnet_pool must be an IPv4 network of /28 or larger')
        name_id(self.spec['id'])
        name_id(self.spec['domain'])
        cases = self.spec['cases']
        if not cases or len(set(cases)) != len(cases):
            raise ValueError('nonempty unique V2 cases required')
        for case in cases:
            name_id(case)
        self.construction = Path(construction or compiler.ROOT/'harness/construction.yaml')
        self.config = read(self.construction)
        self.execution = execution or stage1_config()
        self.model = self.config['models']['verifier']
        self.domain_dir = compiler.ROOT/'domains'/self.spec['domain']
        self.repo = self.domain_dir/'repo_base'
        self.files = tree(self.repo)
        self.inputs = {c: compiler.load_inputs(self.path, c, self.construction) for c in cases}
        self.compile_results = compiler.compile_project(self.path, construction=self.construction)
        self.version = compiler.fingerprint(self.path, self.construction)
        self.out = self.root/'artifacts'/self.version
        self.compiled = {}
        for case in cases:
            base = self.compiled_dir(case)
            data = {p.stem: read(p) for p in base.glob('*.json')}
            data['impls'] = {p.stem: p.read_text() for p in (base/'impls').glob('*.py')}
            self.compiled[case] = data
        from .stage_binding import chain
        self.bindings = chain(self)
        binding_path = self.out/'stage_bindings.json'
        if binding_path.exists() and read(binding_path) != __import__('json').loads(__import__('json').dumps(self.bindings)):
            raise ValueError('stage binding evidence changed')
        if not binding_path.exists(): save(binding_path, self.bindings)
        self._compiled_files = {c: tree(self.compiled_dir(c)) for c in cases}

    def compiled_dir(self, case):
        return self.out/'stage1_compile'/case

    def case_dir(self, case):
        return self.out/'cases'/case

    @property
    def frozen_repo(self):
        return self.out/'public_repository'

    def freeze_base(self):
        self.assert_inputs()
        if not self.frozen_repo.exists():
            with tempfile.TemporaryDirectory(dir=self.out) as temp:
                staged = Path(temp)/'repo'
                shutil.copytree(self.repo, staged, ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache'))
                if tree(staged) != self.files:
                    raise ValueError('public repository changed during freeze')
                staged.rename(self.frozen_repo)
        if tree(self.frozen_repo) != self.files:
            raise ValueError('frozen public repository changed')

    def assert_inputs(self):
        from .stage_binding import chain
        import json
        if read(self.out/'stage_bindings.json') != json.loads(json.dumps(self.bindings)):
            raise ValueError('stage binding evidence changed')
        if chain(self) != self.bindings:
            raise ValueError('stage binding inputs changed')
        if compiler.fingerprint(self.path, self.construction) != self.version or tree(self.repo) != self.files:
            raise ValueError('V2 inputs changed; compile a new version')
        if any(tree(self.compiled_dir(c)) != files for c, files in self._compiled_files.items()):
            raise ValueError('compiled evidence changed')
        for c, data in self.compiled.items():
            disk = {p.stem: read(p) for p in self.compiled_dir(c).glob('*.json')}
            disk['impls'] = {p.stem:p.read_text() for p in (self.compiled_dir(c)/'impls').glob('*.py')}
            if disk != data:
                raise ValueError('in-memory compiled evidence changed')

    def require_models(self):
        models = self.config['models']
        if any(not isinstance(models.get(k), str) or not models[k].strip() for k in ('generator', 'verifier')):
            raise ValueError('Set construction.yaml models.generator and models.verifier before any real run (currently null)')
        if models['generator'] == models['verifier'] and models.get('same_model_limitation') is not True:
            raise ValueError('construction.yaml models.verifier must differ from models.generator unless same_model_limitation is true')
        return models


def stage_budget(config, stage, requested=None):
    key = 'stage' + str(stage)
    budgets = config['budgets']
    limit = budgets[key]
    per_case = budgets.get('per_case', {}).get(key, limit)
    if any(type(n) is not int or n < 1 for n in (limit, per_case)):
        raise ValueError('positive integer V2 stage and per-case budgets required')
    if requested is not None:
        if type(requested) is not int or requested < 1:
            raise ValueError('positive integer requested budget required')
        limit = min(limit, requested)
    return limit, min(limit, per_case)


def case_guards(project, stage, guard):
    _, cap = stage_budget(project.config, stage, guard.total_tokens)
    return {case: guard.scope(cap) for case in project.spec['cases']}
