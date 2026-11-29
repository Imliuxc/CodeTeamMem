"""Explicit user-decision circuit reset into a new run; source evidence is read-only."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4
from .project import save
from .project_factory import exclusive
from .v2_project import V2Project


def reset(project, source, decision, stage=3):
    source = source.resolve()
    if not decision.strip() or stage != 3:
        raise ValueError('Stage 3 reset requires a nonempty explicit user decision')
    data = source.read_bytes()
    old = json.loads(data)
    if old.get('status') != 'CIRCUIT_OPEN' or old.get('failures', {}).get('3', 0) < 2:
        raise ValueError('source must record two Stage 3 business failures and an open circuit')
    if old.get('case_id') != project.spec['id'] or source.parent == project.out.resolve():
        raise ValueError('reset requires same project and a distinct new run directory')
    with exclusive(project):
        target = project.out/'state.json'
        state = json.loads(target.read_text()) if target.exists() else dict(stage=0,status='READY',failures={},gate=False,case_id=project.spec['id'])
        if state['stage'] > 1 or state.get('circuit_reset'):
            raise ValueError('reset must precede new Stage 2 evidence and may not repeat')
        identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8]
        record = dict(id=identifier, stage=stage, decision=decision, source=str(source),
                      source_sha256=hashlib.sha256(data).hexdigest(), source_state=old,
                      target_before=state.copy(), reset_failures=0)
        save(project.out/'circuit_resets'/f'{identifier}.json',record)
        state['failures']['3']=0
        state['circuit_reset']=identifier
        save(target,state)
    return record


def main():
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project',type=Path,required=True)
    p.add_argument('--source-state',type=Path,required=True)
    p.add_argument('--decision',required=True)
    args=p.parse_args()
    print(json.dumps(reset(V2Project(args.project),args.source_state,args.decision),ensure_ascii=False,indent=2))

if __name__=='__main__': main()
