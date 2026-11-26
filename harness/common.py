"""Small shared data/CLI helpers; no providers or network imports."""
import json
from pathlib import Path
import yaml


def read(path):
    path = Path(path)
    return yaml.safe_load(path.read_text()) if path.suffix in {'.yaml', '.yml'} else json.loads(path.read_text())


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def save_stream(path, rows):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in rows))


def load_stream(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


