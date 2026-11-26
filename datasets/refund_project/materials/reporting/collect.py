import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).parent/'tests'))
from gateway import gateway

with gateway() as (post, requests):
    ok, _ = post('RPT_HIST_1',800)
    rejected, body = post('RPT_HIST_2',0)
    print(json.dumps(dict(source='手工测试', first_amount=800, first_status=ok,
                          second_amount=0, second_status=rejected, error=body['error'])))

