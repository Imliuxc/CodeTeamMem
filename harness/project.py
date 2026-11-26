"""Shared content-addressing and atomic evidence utilities for V2 projects."""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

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

