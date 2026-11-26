import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

from refunds.appeal import due_minute


def test_appeal():
    with urlopen(Request(os.environ['WORLD_URL'], data=b'{}'), timeout=3) as response:
        snapshot = json.load(response)
    fixtures = json.loads(Path(__file__).with_name('examples.json').read_text())
    example, = [entry for entry in fixtures.values() if entry['snapshot'] == snapshot]
    for number, item in enumerate(snapshot['items']):
        expected = example['expected'][item['id']]
        for identifier in (item['id'], f'renamed-{number}'):
            result = due_minute(dict(item, id=identifier), snapshot['policy'])
            assert type(result) is int and result == expected
