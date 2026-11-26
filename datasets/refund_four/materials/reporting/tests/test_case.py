import json
from pathlib import Path
from urllib.request import Request, urlopen
import os
from gateway import gateway
from refunds.reporting import send


def test_report_requests():
    with urlopen(Request(os.environ['WORLD_URL'],data=b'{}'),timeout=3) as response:
        snapshot = json.load(response)
    entries = json.loads(Path(__file__).with_name('examples.json').read_text())
    example, = [v for v in entries.values() if v['snapshot']==snapshot]
    with gateway() as (post, received):
        for item in snapshot['items']:
            send(item,snapshot['policy'],post)
    expected = [dict(id=item['id'], amount=example['expected'][item['id']]) for item in snapshot['items']
                if example['expected'][item['id']] is not None]
    assert json.dumps(received, sort_keys=True) == json.dumps(expected, sort_keys=True), 'outbound_reports_mismatch'
