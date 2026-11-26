"""Per-case preparation and Coding on copies of a common immutable repository."""
import contextlib
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .coding_sandbox import Sandbox, command
from .common import read
from .project import save, tree
from .run_coding_calibration import calibrate_coding, coding_session
from .run_qa_calibration import make_prompt, parse_exact, stage1_verdict, verify_stage1_report
from .stage1_errors import CalibrationFailed, EnvError, EvidenceInsufficient

PROFILES = dict(A='A_static', B='B_irrelevant', C='C_changed')


@contextlib.contextmanager
def workspace(project, case, context, overlay=None):
    cfg = project.config['stage2']
    preparation = project.case_dir(case)/'preparation.json'
    if preparation.is_file():
        pinned = read(preparation)['images']
    else:
        pinned = {}
        for side in ('workspace_image','service_image'):
            inspected = command(['docker','image','inspect','--format','{{.Id}}',cfg[side]])
            image = inspected['text'].strip()
            if inspected['returncode'] or not image.startswith('sha256:'):
                raise EnvError('required local Docker image missing: '+cfg[side])
            pinned[side] = image
    with tempfile.TemporaryDirectory(prefix='ctm-project-') as tmp:
        repo = Path(tmp)/'repo'
        shutil.copytree(project.frozen_repo, repo, ignore=shutil.ignore_patterns('__pycache__','.pytest_cache'))
        if tree(repo) != project.files:
            raise ValueError('public base changed while copying')
        if overlay:
            shutil.copytree(project.root/'materials'/case/overlay, repo, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('__pycache__','.pytest_cache'))
        profile = Path(tmp)/'world.json'
        save(profile, {'profiles': project.seeds[case]['external_profiles']})
        profile.chmod(0o644)  # Read-only mount is consumed by the service image's non-root UID.
        with Sandbox(repo, profile, PROFILES[context], workspace_image=pinned['workspace_image'],
                     service_image=pinned['service_image'], subnet_pool=project.spec.get('fallback_subnet_pool')) as sandbox:
            yield sandbox


def paired_examples(project, case):
    seed = project.seeds[case]
    samples = read(project.root/'materials'/case/'tests'/'examples.json')
    if set(samples) != set(PROFILES):
        raise ValueError('Coding samples must cover A/B/C')
    rows = []
    pairing = project.recipes[case]['pairing']
    for ctx, sample in samples.items():
        payload = json.loads(make_prompt(seed, 'B0', ctx))
        if sample['snapshot'] != payload['current_snapshot']:
            raise ValueError(f'QA/Coding snapshot mismatch: {case}/{ctx}')
        entities = sample['snapshot'][pairing['items_key']]
        ids = [item[pairing['id_field']] for item in entities]
        if not ids or len(set(ids)) != len(ids) or set(ids) != set(sample['expected']):
            raise ValueError('missing or duplicate paired sample')
        expected = sample['expected']
        wire = {}
        for field, column in pairing['columns'].items():
            values = {i:(expected[i][column['field']] if 'field' in column else expected[i]) for i in ids}
            form = column['representation']
            if form == 'map':
                wire[field] = values
            elif form == 'outbound_amounts':
                wire[field] = [dict(id=i,amount=values[i]) for i in ids if values[i] is not None]
            elif form == 'id=value':
                wire[field] = [i+'='+values[i] for i in ids]
            elif form == 'values':
                wire[field] = list(values.values())
            elif form == 'selected_ids' and all(type(v) is bool for v in values.values()):
                wire[field] = [i for i in ids if values[i]]
            else:
                raise ValueError('invalid QA pairing representation: '+form)
        answer = parse_exact(json.dumps(wire), seed['qa']['output_schema'])
        if answer != parse_exact(json.dumps(seed['qa']['expected'][ctx]),seed['qa']['output_schema']):
            raise ValueError(f'QA/Coding expected mismatch: {case}/{ctx}')
        rows.extend(dict(context=ctx, item=item, expected=expected[item[pairing['id_field']]],
                         unit=sample['snapshot'][pairing['unit_key']] if 'unit_key' in pairing else None) for item in entities)
    return rows


def prepare_case(project, case, *, open_workspace=None, output=None):
    open_workspace = open_workspace or workspace
    project.assert_inputs()
    if case in project.case_errors:
        raise ValueError('; '.join(project.case_errors[case]))
    project.freeze_base()
    recipe = project.recipes[case]
    examples = paired_examples(project, case)
    task = project.task(case)
    checks = []
    images = None
    for overlay in [None, 'reference', *recipe['wrong_solutions']]:
        killed = False
        for ctx in PROFILES:
            with open_workspace(project, case, ctx, overlay) as box:
                current = dict(workspace_image=box.workspace_image,service_image=box.service_image)
                if images and images!=current:
                    raise EnvError('Docker image changed during preparation')
                images = current
                public = box.judge(task['hidden_tests'], base=True)
                hidden = box.judge(task['hidden_tests'], test_name=task['test_files'][ctx])
            if public['returncode'] or public['skipped'] or hidden['skipped']:
                raise ValueError(f'public tests or completeness failed: {case}/{overlay}/{ctx}')
            if hidden.get('candidate_error') or hidden.get('errors'):
                raise ValueError(f'candidate error is not a killed business rule: {case}/{overlay}/{ctx}')
            failed = hidden['failed'] > 0
            checks.append(dict(solution=overlay or 'base', context=ctx, public=public, hidden=hidden))
            if overlay == 'reference' and failed:
                raise ValueError(f'reference failed: {case}/{ctx}')
            if failed:
                if overlay in recipe['wrong_solutions']:
                    # A broken import/collection or unrelated failure is not a killed rule.
                    killed |= recipe['wrong_solutions'][overlay] in hidden['failed_tests']
                else:
                    killed = True
        if overlay != 'reference' and not killed:
            raise ValueError(f'judge accepted or missed intended wrong behavior: {case}/{overlay}')
    events = {}
    for key, source in recipe.get('observations', {}).items():
        from .project import safe
        collector = safe(project.root/'materials'/case, source['collector'])
        run = subprocess.run([sys.executable, '-B', str(collector)], check=True,
                             capture_output=True, text=True, timeout=20)
        observation = json.loads(run.stdout)
        if set(observation) != set(source['public_fields']) or any(
                type(value) not in (int, str, bool) for value in observation.values()):
            raise ValueError('unexpected public observation fields')
        events[key] = observation
    report = dict(images=images, observations=events, project_version=project.version, passed=True, checks=checks, pairs=examples,
                  writable_paths=recipe['writable_paths'], materials=project.materials[case])
    save(output or project.case_dir(case)/'preparation.json', report)
    return report


def coding_calibration(project, case, provider, tokenizer, guard, *, archive=None):
    base = project.case_dir(case)
    verify_stage1_report(project.seeds[case], read(base/'qa.json'), config=project.config)
    prepare_case(project, case)
    out = (archive or base)/'coding.json'
    if archive:
        save(archive/'preparation.json',read(base/'preparation.json'))
    try:
        report = calibrate_coding(project.seeds[case], project.task(case), provider, tokenizer, guard,
                                  project.config, lambda ctx: workspace(project,case,ctx), output=out)
    finally:
        if archive and out.exists():
            save(base/'coding.json',read(out))
    if report['passed'] and stage1_verdict(report['scores'],report['records'])=='EVIDENCE_INSUFFICIENT':
        raise EvidenceInsufficient('invalid negative-control Coding evidence')
    if not report['passed']:
        raise CalibrationFailed('Coding calibration failed')
    return report


def code_with_memory(project, case, ctx, memory, provider, tokenizer, guard, output):
    seed = deepcopy(project.seeds[case])
    seed['qa']['anchor_contexts']['MEMORY'] = memory
    with workspace(project, case, ctx) as box:
        result = coding_session(seed, project.task(case), box, provider, tokenizer, guard,
                                project.config['stage2'], 'MEMORY', ctx, write_trace=output/'writes.jsonl')
        save(output/'candidate.json', {p:(box.repo/p).read_text() for p in project.recipes[case]['writable_paths']})
    save(output/'coding.json', result)
    return result

