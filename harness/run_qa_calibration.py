"""Strict answer parsing and execution configuration shared by V2 stages."""
import math
from .common import read

def score(value):
    if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError('score must be finite in [0,1]')
    return value


def stage1_config(path=None):
    from pathlib import Path
    return read(path or Path(__file__).with_name('config.yaml'))


def parse_exact(text, schema):
    import json
    # Accept exactly the schema, no markdown stripping, extra keys or coercion.
    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result: raise ValueError('duplicate JSON key')
            result[k] = v
        return result
    def invalid_constant(value): raise ValueError('non-JSON numeric constant')
    value = json.loads(text, object_pairs_hook=unique, parse_constant=invalid_constant)
    if not isinstance(value, dict) or set(value) != set(schema): raise ValueError('wrong output fields')
    for key, kind in schema.items():
        item = value[key]
        if kind in {'unique_string_list', 'ordered_string_list'}:
            if not isinstance(item, list) or any(type(v) is not str for v in item):
                raise ValueError('wrong output type')
            if kind == 'unique_string_list':
                if len(set(item)) != len(item): raise ValueError('duplicate output identifier')
                value[key] = sorted(item)  # identity set, order is not scored
        elif kind == 'ordered_id_amount_list':
            if (not isinstance(item, list) or any(not isinstance(row, dict) or set(row) != {'id','amount'}
                    or type(row['id']) is not str or type(row['amount']) not in (int,str) for row in item)):
                raise ValueError('expected ordered requests with native integer or string amounts')
        elif kind == 'string_int_map':
            if not isinstance(item, dict) or any(type(v) is not int for v in item.values()):
                raise ValueError('wrong output type')
        else:
            raise ValueError('wrong output type')
    return value


def fingerprint(value):
    import hashlib
    import json
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
