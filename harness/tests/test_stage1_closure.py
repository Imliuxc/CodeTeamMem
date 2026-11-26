import pytest
from benchmark4.harness.run_qa_calibration import parse_exact

@pytest.mark.parametrize('schema,raw,expected', [
    ({'x':'unique_string_list'},'{"x":["b","a"]}',{'x':['a','b']}),
    ({'x':'ordered_string_list'},'{"x":["b","a","b"]}',{'x':['b','a','b']}),
    ({'x':'string_int_map'},'{"x":{"a":0,"b":-5}}',{'x':{'a':0,'b':-5}}),
])
def test_strict_types(schema, raw, expected):
    assert parse_exact(raw,schema) == expected


@pytest.mark.parametrize('kind,raw', [
    ('ordered_string_list','{"x":[1]}'),
    ('ordered_string_list','{"x":"a"}'),
    ('ordered_string_list','{"x":{"0":"a"}}'),
    ('ordered_string_list','{"x":[],"extra":1}'),
    ('ordered_string_list','{"x":[],"x":[]}'),
    ('ordered_string_list','```json {"x":[]} ```'),
    ('string_int_map','{"x":{"a":true}}'),
    ('string_int_map','{"x":{"a":1.0}}'),
    ('string_int_map','{"x":{"a":"1"}}'),
    ('string_int_map','{"x":{"a":null}}'),
    ('string_int_map','{"x":{"a":NaN}}'),
    ('string_int_map','{"x":{"a":Infinity}}'),
    ('string_int_map','{"x":{"a":1,"a":2}}'),
    ('string_int_map','{"x":[]}'),
    ('string_int_map','{"x":{1:2}}'),
    ('unknown','{"x":[]}'),
])
def test_new_types_never_coerce_or_repair(kind, raw):
    with pytest.raises((ValueError,TypeError)): parse_exact(raw,{'x':kind})
