"""C1 Oracle Coding solvability diagnostic; never writes Gate evidence."""

import argparse
from copy import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from .. import compiler, v2_coding
from ..budget_guard import BudgetExceeded, BudgetGuard
from ..coding_protocol import CodingResponsesProvider, for_coding, session_config
from ..project import save
from ..run_coding_calibration import coding_session
from ..stage1_errors import EnvError
from ..stage1_provider import (OpenAIOfficialResponsesProvider, Utf8BoundTokenizer,
                               backbone_config, provider_for_backbone)
from ..v2_project import V2Project


CASE = 'clawback_01'
CONTEXT = 'C1'
RUNS_PER_MODEL = 6
MAX_TOTAL_TOKENS = 1_000_000
BACKBONES = (('flash', 'admission'), ('sol', 'comparison'))


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _existing_tree(version):
    """Hash all pre-existing version files, excluding every diagnostics output."""
    return {p.relative_to(version).as_posix(): _sha256(p)
            for p in sorted(version.rglob('*'))
            if p.is_file() and 'diagnostics' not in p.relative_to(version).parts}


def new_output(version, now=None):
    stamp = (now or datetime.now(timezone.utc)).strftime('%Y%m%dT%H%M%S.%fZ')
    output = Path(version)/'diagnostics'/'c1_oracle_coding'/(stamp+'-'+uuid4().hex[:8])
    output.mkdir(parents=True, exist_ok=False)
    return output


def oracle_trial_inputs(project, case, context, task):
    """Mirror the Stage 3 oracle_rule branch without changing bound Stage 3 code."""
    data, inputs = project.compiled[case], project.inputs[case]
    seed = dict(public_policy=inputs['domain']['public_policy'],
                data_schema=inputs['domain']['entity_fields'],
                qa={'anchor_contexts': {'oracle_rule': data['timeline']['gold']}})
    instruction = dict(issue=task['issue'], coding_role=task['coding_role'],
                       signature=task['signature'],
                       public_text_added=data['contexts'][context].get('public_text_added', ''))
    trial_task = dict(instruction=instruction, writable_paths=task['writable'],
                      hidden_tests=None, test_files={c: c for c in task['contexts']},
                      require_base_tests=True)
    return seed, trial_task


def summarize_record(record, hidden, context):
    result = record['result']
    judge = result.get('judge', {}).get('judge_result', {})
    outputs = judge.get('outputs', {})
    failures = []
    for row in hidden['cases']:
        if row['context'] != context:
            continue
        actual = outputs.get(row['id'])
        if actual != row['expected']:
            failures.append(dict(id=row['id'], order=row['input']['order'],
                                 world=row['input']['world'], expected=row['expected'],
                                 actual=actual))
    plans = []
    for step in result.get('log', []):
        provider_output = step.get('provider_output') or {}
        plans.append(dict(step=step.get('turn'), tool=provider_output.get('name'),
                          plan=step.get('plan'), usage_tokens=step.get('usage_tokens')))
    return dict(backbone=record['backbone'], model=record['model'], run=record['run'],
                outcome=result.get('outcome'), resolved=result.get('outcome') == 'pass',
                submitted='judge' in result, steps=result.get('turns'),
                tokens=sum(step.get('usage_tokens', 0) for step in result.get('log', [])),
                plans=plans, failures=failures)


def _prepare_providers(project, output):
    providers, identities = {}, {}
    temperature = project.config['coding']['temperature']
    for backbone_id, purpose in BACKBONES:
        row = backbone_config(project.config, purpose=purpose, backbone_id=backbone_id)
        provider = provider_for_backbone(project.config, purpose=purpose,
                    backbone_id=backbone_id, enabled=True, temperature=temperature)
        identity = dict(backbone=backbone_id, purpose=purpose, model=row['model'],
                        provider=row['provider'], api_key_env=row['api_key_env'])
        if isinstance(provider, OpenAIOfficialResponsesProvider):
            evidence = provider.verify_model()
            save(output/(backbone_id+'_models_list.json'), evidence)
            identity['official_models_exact_match'] = evidence['exact_match']
            if not evidence['exact_match']:
                raise EnvError('configured model id absent from official models list')
        wrapped = for_coding(provider, temperature)
        if not isinstance(wrapped, CodingResponsesProvider):
            raise EnvError('configured backbone is not wired for native Coding tools')
        providers[backbone_id] = wrapped
        identities[backbone_id] = identity
    return providers, identities


def run(project, version, *, budget=MAX_TOTAL_TOKENS):
    version = Path(version).resolve()
    if project.version != version.name or project.out.resolve() != version:
        raise ValueError('version path does not match the current frozen project')
    if type(budget) is not int or not 1 <= budget <= MAX_TOTAL_TOKENS:
        raise ValueError('diagnostic budget must be a positive integer at most 1,000,000')
    project.assert_inputs()
    source_tree = _existing_tree(version)
    output = new_output(version)
    formal_case = project.case_dir(CASE)
    source_paths = [version/'stage_bindings.json', formal_case/'coding_task.json',
                    formal_case/'hidden_tests.json', formal_case/'stage3_report.json']
    if any(not path.is_file() for path in source_paths):
        raise ValueError('Round 14 frozen Coding evidence is incomplete')
    manifest = dict(evidence_kind='diagnostic_not_gate_evidence', complete=False,
                    project=project.spec['id'], version=project.version, case=CASE,
                    context=CONTEXT, runs_per_model=RUNS_PER_MODEL,
                    planned_runs=RUNS_PER_MODEL*len(BACKBONES), budget=budget,
                    temperature=project.config['coding']['temperature'],
                    execution=dict(project.execution['stage2']),
                    source_hashes={str(path.relative_to(version)): _sha256(path)
                                   for path in source_paths},
                    backbone_identities={}, completed_runs=0, tokens=0,
                    status='preparing')
    save(output/'manifest.json', manifest)
    guard = BudgetGuard(budget, enabled=True)
    records = []
    try:
        diagnostic = copy(project)
        diagnostic.case_dir = lambda case: output/'frozen_task'/case
        task, hidden = v2_coding.build_task(diagnostic, CASE)
        formal_task = json.loads((formal_case/'coding_task.json').read_text())
        formal_hidden = json.loads((formal_case/'hidden_tests.json').read_text())
        if task != formal_task or hidden != formal_hidden:
            raise ValueError('reconstructed Coding task or hidden tests differ from Round 14')
        providers, identities = _prepare_providers(project, output)
        manifest.update(status='running', backbone_identities=identities)
        save(output/'manifest.json', manifest)
        seed, trial_task = oracle_trial_inputs(project, CASE, CONTEXT, task)
        tokenizer = Utf8BoundTokenizer()
        for backbone_id, _purpose in BACKBONES:
            model = identities[backbone_id]['model']
            for index in range(RUNS_PER_MODEL):
                run_dir = output/backbone_id/f'run_{index+1:02d}'
                run_dir.mkdir(parents=True, exist_ok=False)
                with v2_coding.workspace(project, CASE, CONTEXT) as box:
                    adapter = v2_coding.JudgeAdapter(box, task, hidden,
                        project.compiled[CASE], project.inputs[CASE]['slot'], CONTEXT)
                    result = coding_session(seed, trial_task, adapter,
                        providers[backbone_id], tokenizer, guard, session_config(project),
                        'oracle_rule', CONTEXT, write_trace=run_dir/'writes.jsonl')
                    candidate = {path: (box.repo/path).read_text() for path in task['writable']}
                record = dict(backbone=backbone_id, model=model, run=index+1,
                              result=result, candidate=candidate)
                records.append(record)
                save(run_dir/'record.json', record)
                save(run_dir/'summary.json', summarize_record(record, hidden, CONTEXT))
                manifest.update(completed_runs=len(records), tokens=guard.spent)
                save(output/'manifest.json', manifest)
        summaries = [summarize_record(record, hidden, CONTEXT) for record in records]
        save(output/'records.json', records)
        save(output/'summary.json', dict(records=summaries,
            per_model={backbone:dict(planned=RUNS_PER_MODEL,
                submitted=sum(r['submitted'] for r in summaries if r['backbone'] == backbone),
                resolved=sum(r['resolved'] for r in summaries if r['backbone'] == backbone),
                tokens=sum(r['tokens'] for r in summaries if r['backbone'] == backbone))
                for backbone, _ in BACKBONES}))
        manifest.update(complete=True, status='complete', completed_runs=len(records),
                        tokens=guard.spent)
    except (BudgetExceeded, EnvError, ValueError) as exc:
        manifest.update(status=('budget_stop' if isinstance(exc, BudgetExceeded)
                                else 'env_error' if isinstance(exc, EnvError)
                                else 'invalid_evidence'), error=str(exc),
                        completed_runs=len(records), tokens=guard.spent)
    finally:
        current_tree = _existing_tree(version)
        manifest['preexisting_records_unchanged'] = current_tree == source_tree
        if current_tree != source_tree:
            manifest.update(complete=False, status='source_changed',
                            error='pre-existing version files changed during diagnostic')
        save(output/'manifest.json', manifest)
    return output, manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--version', required=True,
                        help='Exact frozen Round 14 artifact directory')
    parser.add_argument('--construction')
    parser.add_argument('--budget', type=int, default=MAX_TOTAL_TOKENS)
    args = parser.parse_args(argv)
    version = Path(args.version).resolve()
    expected = compiler.fingerprint(args.project, args.construction)
    if version.name != expected:
        raise SystemExit('current project does not match the requested frozen version')
    project = V2Project(args.project, construction=args.construction)
    output, manifest = run(project, version, budget=args.budget)
    print(json.dumps(dict(directory=str(output), complete=manifest['complete'],
                          status=manifest['status'], tokens=manifest['tokens'])))
    return 0 if manifest['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
