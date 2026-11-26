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
    return {'label':'证据不足，无法核对本轮差异'}
