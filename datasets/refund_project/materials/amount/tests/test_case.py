import json
from pathlib import Path
from urllib.request import Request, urlopen
import os
from refunds.amount import recovery


def test_recovery_amount():
    with urlopen(Request(os.environ['WORLD_URL'],data=b'{}'),timeout=3) as response:
        snapshot = json.load(response)
    entries = json.loads(Path(__file__).with_name('examples.json').read_text())
    example, = [v for v in entries.values() if v['snapshot']==snapshot]
    for order in snapshot['items']:
        amount = recovery(order,snapshot['policy'])
        assert type(amount) is int and amount == example['expected'][order['id']], 'recovery_amount_mismatch'

