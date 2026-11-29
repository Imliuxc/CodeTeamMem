"""Import immutable QA through its original review bundle, never its verdict."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from .common import read
from .project import digest, tree
from .stage_binding import config_for, qa_identity
from .stage1_design_review import file_hash


def carry_qa(project, case, source, report):
    from . import v2_qa
    if report.get('inputs') == qa_identity(project, case):
        return v2_qa.recompute(project, case, report)
    root = Path(source).parents[2]
    candidates = list((root/'stage2_reviews').glob('*/bundle'))
    matched = []
    for bundle in candidates:
        manifest = read(bundle/'manifest.json')
        if any(file_hash(bundle/name) != h for name, h in manifest.items()):
            raise ValueError('source bundle tampered')
        qa_path = bundle/f'current/{case}/qa.json'
        if qa_path.exists() and read(qa_path) == report:
            matched.append(bundle)
    if len(matched) != 1: raise ValueError('missing or ambiguous original QA provenance')
    bundle = matched[0]
    config = read(bundle/f'inputs/{case}/config.json')
    if config_for(config, 2) != config_for(project.config, 2):
        raise ValueError('Stage 2 configuration changed')
    compiled = {p.stem:read(p) for p in (bundle/f'compiled/{case}').glob('*.json')}
    compiled['impls'] = {p.stem:p.read_text() for p in (bundle/f'compiled/{case}/impls').glob('*.py')}
    if compiled != project.compiled[case]: raise ValueError('Stage 1 compiled evidence changed')
    if report['inputs'] != digest(dict(compiled=compiled, config=config)):
        raise ValueError('legacy QA identity changed')
    legacy = SimpleNamespace(config=config, inputs=project.inputs, compiled=project.compiled)
    v2_qa.replay(legacy, case, report)
    updated = deepcopy(report)
    updated['inputs'] = qa_identity(project, case)
    updated['carryover'] = dict(source=str(source), source_sha256=file_hash(source),
                                bundle=str(bundle), manifest=digest(read(bundle/'manifest.json')),
                                stage1_equal=True, records_digest=digest(report['records']))
    return v2_qa.recompute(project, case, updated)
