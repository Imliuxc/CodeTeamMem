"""Sequential four-stage controller; providers must be wired explicitly in Python."""
from copy import deepcopy
from .stage1_errors import EnvError, CalibrationFailed, EvidenceInsufficient
from .budget_guard import BudgetExceeded


class CircuitOpen(RuntimeError): pass


class Factory:
    def __init__(self, state=None, *, on_event=None, case_id=None, stages=4):
        if stages not in (4, 5): raise ValueError('expected four or five stages')
        self.stages = stages
        self.validation_stages = (1, 2) if stages == 4 else (2, 3)
        self.qa_stage = 1 if stages == 4 else 2
        self.on_event = on_event or (lambda event: None)
        self.state = deepcopy(state) if state else {'stage': 0, 'status': 'READY', 'failures': {}, 'gate': False}
        if case_id and self.state.get('case_id') not in (None, case_id):
            raise ValueError('state belongs to a different case')
        self.case_id = case_id or self.state.get('case_id') or 'unbound'
        self.state['case_id'] = self.case_id

    def advance(self, stage, runner, *, mode='supervised', approve=False):
        s = self.state
        if mode not in {'auto', 'supervised'}: raise ValueError('unknown mode')
        if s['status'] in {'CIRCUIT_OPEN','NEEDS_HUMAN'}: raise CircuitOpen('Stop patching; propose simplifying this stage')
        if stage == self.qa_stage and s['status'] == 'EVIDENCE_INSUFFICIENT':
            raise EvidenceInsufficient('Stage 1 is paused for evidence review')
        if stage != s['stage'] + 1 or stage not in range(1,self.stages+1): raise ValueError('stages must run in order')
        if s['gate'] and not approve: raise ValueError('Gate requires explicit --approve')
        self.on_event({'kind': 'stage_started', 'stage': stage})
        try:
            result = runner(stage)
            if result is not True: raise ValueError('stage did not explicitly pass')
        except Exception as exc:
            if self.stages == 5 and stage in (4, 5) and isinstance(exc, (EnvError, BudgetExceeded)):
                s.update(status='NEEDS_HUMAN' if isinstance(exc, BudgetExceeded) else 'ENV_RETRY', error=str(exc))
                self.on_event({'kind':'stage_paused', 'stage':stage, 'state':deepcopy(s)})
                raise
            if stage == self.qa_stage and isinstance(exc, EvidenceInsufficient):
                s.update(status='EVIDENCE_INSUFFICIENT', error=str(exc))
                self.on_event({'kind':'stage_paused', 'stage':stage, 'state':deepcopy(s)})
                raise
            if stage in self.validation_stages:
                counter = self._stage_counter(stage)
                if isinstance(exc, EnvError):
                    counter['env_error'] += 1
                    s['status'] = 'ENV_RETRY'
                    s['error'] = str(exc)
                    self.on_event({'kind':'stage_failed', 'stage':stage, 'state':deepcopy(s)})
                    raise
                if isinstance(exc, BudgetExceeded):
                    if stage == self.qa_stage: counter['budget_stop'] = counter.get('budget_stop', 0) + 1
                    s.update(status='NEEDS_HUMAN', error=str(exc))
                    raise
                category = getattr(exc, 'category', 'model_wrong')
                counter['attempts'] += 1
                counter[category] += 1
            key = str(stage)
            s['failures'][key] = s['failures'].get(key, 0) + 1
            s['status'] = 'CIRCUIT_OPEN' if s['failures'][key] >= 2 else 'FAILED'
            s['error'] = str(exc)
            self.on_event({'kind': 'stage_failed', 'stage': stage, 'state': deepcopy(s)})
            if s['status'] == 'CIRCUIT_OPEN':
                s['proposal'] = 'Stop patching; simplify recipe or stage implementation before a reviewed restart.'
                raise CircuitOpen(s['proposal']) from exc
            raise
        s['stage'], s['gate'] = stage, mode == 'supervised'
        s['status'] = 'COMPLETE' if stage == self.stages else 'LOCKED' if stage == self.stages-1 else 'GATE' if s['gate'] else 'READY'
        s.pop('error', None)
        self.on_event({'kind': 'stage_completed', 'stage': stage, 'state': deepcopy(s)})
        return deepcopy(s)

    def _stage1_counter(self):
        return self._stage_counter(1)

    def _stage_counter(self, stage):
        return self.state.setdefault('attempts', {}).setdefault(self.case_id, {}).setdefault(str(stage),
            {'attempts':0, 'model_wrong':0, 'parse_error':0, 'env_error':0})

    def run_stage2(self, runner, *, approve=False, mode='supervised', infrastructure_retries=2):
        if self.case_id == 'unbound': raise ValueError('Stage 2 requires a bound case_id')
        if infrastructure_retries != 2: raise ValueError('infrastructure retries are frozen at 2')
        counter = self._stage_counter(2)
        while True:
            try:
                return self.advance(2, runner, mode=mode, approve=approve)
            except EnvError:
                if counter['env_error'] >= 1 + infrastructure_retries:
                    self.state.update(status='NEEDS_HUMAN',proposal='Restore Stage 2 infrastructure before a reviewed restart.')
                    raise CircuitOpen(self.state['proposal']) from None
            finally:
                guard = getattr(runner, 'guard', None)
                if guard is not None: self.state['stage2_budget_accounted_tokens'] = guard.spent

    def run_stage1(self, runner, *, mode='supervised', infrastructure_retries=2):
        if self.case_id == 'unbound': raise ValueError('Stage 1 requires a bound case_id')
        if infrastructure_retries != 2: raise ValueError('infrastructure retries are frozen at 2')
        counter = self._stage1_counter()
        while True:
            try:
                return self.advance(1, runner, mode=mode)
            except EnvError:
                # At most 2 retries after the initial request; persists on resume.
                if counter['env_error'] >= 1 + infrastructure_retries:
                    self.state['status'] = 'NEEDS_HUMAN'
                    self.state['proposal'] = 'Restore infrastructure before a reviewed restart.'
                    raise CircuitOpen(self.state['proposal']) from None
            finally:
                guard = getattr(runner, 'guard', None)
                if guard is not None: self.state['stage1_budget_accounted_tokens'] = guard.spent


def main():
    import sys
    from .project_factory import main as project_main
    if not any(arg == "--project" or arg.startswith("--project=") for arg in sys.argv[1:]):
        raise SystemExit("factory requires --project; single-case flow has been retired")
    return project_main(sys.argv[1:])

if __name__ == "__main__": main()
