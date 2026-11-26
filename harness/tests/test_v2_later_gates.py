"""Infrastructure interruptions do not masquerade as history/measurement failures."""
import pytest

from benchmark4.harness.factory import Factory
from benchmark4.harness.budget_guard import BudgetExceeded
from benchmark4.harness.stage1_errors import EnvError


@pytest.mark.parametrize('stage', [4, 5])
@pytest.mark.parametrize('error,status', [(BudgetExceeded, 'NEEDS_HUMAN'), (EnvError, 'ENV_RETRY')])
def test_later_stage_infrastructure_not_business_failure(stage, error, status):
    factory = Factory(stages=5)
    for prior in range(1, stage):
        factory.advance(prior, lambda _: True, approve=True)
    def interrupted(_):
        raise error('offline interruption')
    with pytest.raises(error):
        factory.advance(stage, interrupted, approve=True)
    assert factory.state['status'] == status
    assert factory.state['failures'] == {}
    assert factory.state['stage'] == stage - 1
