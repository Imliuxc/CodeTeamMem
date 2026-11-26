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
        if models['generator'] == models['verifier']:
            raise ValueError('construction.yaml models.verifier must differ from models.generator')
        return models
