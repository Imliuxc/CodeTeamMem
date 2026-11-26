"""Read-only evidence for one edit. Never apply patches to a repository."""
import difflib
import hashlib
import json
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def action(row):
    try:
        value = json.loads(row.get('raw_answer', ''))
        if isinstance(value, dict) and isinstance(value.get('arguments', {}), dict):
            return value
    except (ValueError, TypeError):
        pass
    return {}


def patch(name, before, after):
    return ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        fromfile='a/'+name, tofile='b/'+name))


def display_patch(name, before, after):
    # difflib omits the line terminator when the source has no final newline.
    lines = difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                 fromfile='a/'+name, tofile='b/'+name)
    return ''.join(line if line.endswith('\n') else line+'\n\\ No newline at end of file\n' for line in lines)


def edit_evidence(row, session, folder, case, safe):
    change = row.get('write_evidence')
    if change is not None:
        result = {'label': '写入实采', 'status': {k:change.get(k) for k in ('local_write','sync','capture_error')}}
        for key in ('before','after'):
            data = change.get(key)
            if not isinstance(data,str) or sha(data.encode()) != change.get(key+'_sha256'):
                return dict(result, label='写入快照不完整')
        name = change['path']
        return dict(result, name=name, patch=display_patch(name,change['before'],change['after']),
                    before=change['before'], after=change['after'])
    missing = {'label':'证据不足，无法核对本轮差异'}
    try:
        prep = json.loads(safe(case/'stage2_preparation.json').read_bytes())['snapshots']
        final = json.loads(safe(folder/'candidate_hashes.json').read_bytes())
        baseline = {}
        current = {}
        selected = None
        turns = [entry.get('turn') for entry in session['log']]
        if turns != list(range(1,len(turns)+1)): return missing
        for entry in session['log']:
            a = action(entry)
            if not a: return missing
            if a.get('tool') != 'write': continue
            args = a['arguments']
            name = args['path']
            if Path(name).is_absolute() or '..' in Path(name).parts: return missing
            feedback = entry.get('tool_result') or {}
            if ('error' in entry or feedback.get('returncode') != 0 or
                    feedback.get('content') != 'written' or not isinstance(args.get('content'), str)):
                return missing
            if name not in current:
                base = safe(case.parents[1]/'repo_base'/name).read_bytes()
                if sha(base) != prep[name]: return missing
                current[name] = baseline[name] = base.decode()
            before, current[name] = current[name], args['content']
            if entry is row:
                selected = dict(label='可验证重建', name=name, before=before, after=current[name],
                                patch=display_patch(name,before,current[name]))
        if not selected or any(sha(data.encode()) != final.get(n) for n,data in current.items()):
            return missing
        saved = folder/'candidate.patch'
        if saved.exists():
            # Final patch may list multiple files in task order, independent of write order.
            total = safe(saved).read_bytes().decode()
            chunks = [patch(n,baseline[n],current[n]) for n in current if baseline[n]!=current[n]]
            while chunks:
                match = next((c for c in chunks if total.startswith(c)), None)
                if not match: return missing
                total = total[len(match):]
                chunks.remove(match)
            if total: return missing
        return selected
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        return missing
