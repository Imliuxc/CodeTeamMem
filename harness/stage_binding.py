"""Declared stage inputs, chained digests, and fail-closed configuration views."""
from collections.abc import Mapping
from copy import copy
from functools import wraps
from .project import digest, tree

SECTIONS = {
    1: ('seed', 'instances', 'alternatives', 'team', 'difficulty', 'invalidation', 'neutrality', 'history.max_memory_points_per_event'),
    2: ('qa', 'stage2', 'verify', 'prior_probe', 'discrimination', 'models', 'budgets.stage2', 'budgets.per_case.stage2'),
    3: ('coding', 'stage3', 'code_probe', 'budgets.stage3', 'budgets.per_case.stage3'),
    4: ('render', 'history', 'review', 'budgets.stage4', 'budgets.per_case.stage4'),
    5: ('measurement', 'budgets.stage5', 'budgets.per_case.stage5'),
}
FILES = {
    1: ('common.py', 'project.py', 'v2_neutrality.py', 'stage_binding.py', 'v2_project.py', 'v2_factory.py', 'factory.py', 'project_factory.py'),
    2: ('v2_qa.py', 'stage1_design_review.py', 'stage1_provider.py', 'budget_guard.py', 'run_qa_calibration.py', 'stage1_errors.py', 'stage_carryover.py'),
    3: ('v2_coding.py', 'coding_sandbox.py', 'judge_proxy.py', 'run_coding_calibration.py', 'coding_protocol.py', 'limits.py'),
    4: ('v2_history.py', 'act_stream_builder.py', 'calls.py', 'stream_vocabulary.py'),
    5: ('v2_exam.py',),
}

def declarations(stage):
    return tuple(p for s in range(1, stage + 1) for p in SECTIONS[s])

class ConfigView(Mapping):
    def __init__(self, value, allowed, prefix='', reads=None):
        self.value, self.allowed, self.prefix = value, allowed, prefix
        self.reads = reads if reads is not None else set()
    def __getitem__(self, key):
        path = self.prefix + str(key)
        if not any(path == p or path.startswith(p + '.') or p.startswith(path + '.') for p in self.allowed):
            raise ValueError('undeclared configuration read: ' + path)
        self.reads.add(path)
        value = self.value[key]
        return ConfigView(value, self.allowed, path + '.', self.reads) if isinstance(value, dict) else value
    def __iter__(self):
        return (k for k in self.value if any(self.prefix+k == p or (self.prefix+k).startswith(p+'.') or p.startswith(self.prefix+k+'.') for p in self.allowed))
    def __len__(self): return sum(1 for _ in self)

def plain(value):
    return {k: plain(value[k]) for k in value} if isinstance(value, Mapping) else value

def config_for(config, stage):
    return plain(ConfigView(config, declarations(stage)))

def scoped(stage):
    def decorate(fn):
        @wraps(fn)
        def wrapped(project, *args, **kwargs):
            local = copy(project)
            raw = getattr(project, '_raw_config', project.config)
            local._raw_config = raw
            local.config = ConfigView(raw, declarations(stage))
            return fn(local, *args, **kwargs)
        return wrapped
    return decorate

def chain(project):
    from .compiler import ROOT
    from .stage1_design_review import file_hash
    result = {}
    for stage in range(1, 6):
        files = {}
        paths = [ROOT/'harness'/p for p in FILES[stage]]
        if stage == 1:
            paths += list((ROOT/'harness/compiler').glob('*.py'))
            paths += [project.path, *project.root.joinpath('recipes').glob('*.yaml')]
            paths += [p for p in project.domain_dir.rglob('*') if p.is_file() and not {'__pycache__', '.pytest_cache'}.intersection(p.parts)]
        if stage == 3:
            paths += [p for p in (ROOT/'docker').rglob('*') if p.is_file() and '__pycache__' not in p.parts]
        if stage == 2:
            paths += [ROOT/'SPEC.md', ROOT/'DESIGN_V2.md', ROOT/'harness/V2_NOTES.md']
        if stage == 5: paths += list((ROOT/'harness/memory_adapters').glob('*.py'))
        for p in paths:
            if not p.exists(): raise ValueError('missing stage dependency: '+str(p))
            name = str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p.relative_to(project.root))
            files[name] = file_hash(p)
        execution = ({'stage1': project.execution['stage1']} if stage == 2 else
                     {k: project.execution[k] for k in ('policy_id', 'execution', 'stage2') if k in project.execution} if stage == 3 else {})
        payload = dict(stage=stage, previous=result[stage-1]['digest'] if stage > 1 else None,
                       declared_sections=SECTIONS[stage], config=config_for(getattr(project, '_raw_config', project.config), stage),
                       files=files, execution=execution)
        if stage == 1: payload['compiled'] = project.compiled
        result[stage] = dict(payload, digest=digest(payload))
    return result

def qa_identity(project, case):
    if hasattr(project, 'bindings'): return project.bindings[2]['digest']
    return digest(dict(compiled=project.compiled[case], config=plain(getattr(project, '_raw_config', project.config))))
