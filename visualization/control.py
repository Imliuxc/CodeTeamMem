"""Conversation-side commands and the single-command controller. No model/Docker imports."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from . import demo
from .store import Store
from ..harness.common import read, write
from ..harness.factory import Factory
from ..harness.budget_guard import pages


class Conflict(ValueError): pass


def initial():
    return {'status':'READY', 'completed_stage':0, 'active_stage':None, 'gate':False,
            'failures':{}, 'revision':0, 'progress':None, 'dialogue':[], 'facts':[],
            'results':{}, 'error':None, '_factory':Factory(stages=5).state, '_session':None,
            '_input_hash':None, '_attempts':{}}


class Controller:
    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()

    def command(self, action, **args):
        if not self.lock.acquire(blocking=False): raise Conflict('Service busy; command was not queued')
        try:
            if action == 'create': return self.create(**args)
            if action not in {'step','approve','retry'}: raise ValueError('unknown control command')
            return self.change(action, **args)
        finally: self.lock.release()

    def create(self, *, demo_mode=False, fail_stage=None):
        if demo_mode:
            if fail_stage is not None and fail_stage not in range(1,6): raise ValueError('invalid injected stage')
            selected = [demo.fixture()]
            config = {'demo':True, 'fail_stage':fail_stage, 'fixtures':selected}
            source = 'mock'
        else:
            raise ValueError("single-case artifact replay retired; use factory --project")
        run = self.store.create(source, config, {s['id']:initial() for s in selected})
        return self.store.view(run)

    def change(self, action, *, run, case=None, expected_revision=None):
        view = self.store.view(run)
        if case is None:
            if len(view['cases']) != 1: raise ValueError('multi-case run requires explicit --case')
            case = view['cases'][0]['id']
        state = self.store.state(run, case)
        if expected_revision is None or expected_revision != state['revision']:
            raise Conflict('stale revision; refresh status before controlling')
        if state['status'] == 'CIRCUIT_OPEN': raise Conflict('Circuit open; stop patching and simplify the stage')
        if action == 'approve':
            if not state['gate']: raise Conflict('no Gate awaiting approval')
            state['gate'] = state['_factory']['gate'] = False
            state['status'] = 'COMPLETE' if state['completed_stage'] == 5 else 'LOCKED' if state['completed_stage'] == 4 else 'READY'
            state['revision'] += 1
            self.store.save(run, case, state, 'gate_approved')
        elif action == 'retry':
            if state['status'] not in {'FAILED','INTERRUPTED'}: raise Conflict('only a failed/interrupted stage can retry')
            state.update(status='READY', error=None)
            if state['active_stage'] == 4:
                state.update(_session=None, _input_hash=None, progress=None, dialogue=[], facts=[])
            state['revision'] += 1
            self.store.save(run, case, state, 'retry_prepared', {'stage':state['active_stage']})
        else:
            if state['gate']: raise Conflict('approve Gate first; approval does not execute the next stage')
            if state['status'] not in {'READY','WAITING_STEP','LOCKED'}: raise Conflict('stage is not ready for step')
            if state['completed_stage'] == 5: raise Conflict('run complete')
            config = self.store.config(run)
            fixture = next(s for s in config['fixtures'] if s['id'] == case)
            self.step(run, case, config, fixture, state)
        return self.store.view(run)

    def step(self, run, case, config, fixture, state):
        stage = state['completed_stage'] + 1
        continuing = state['status'] == 'WAITING_STEP'
        state.update(status='RUNNING', active_stage=stage, error=None)
        state['revision'] += 1
        if not continuing:
            key = str(stage)
            state['_attempts'][key] = state['_attempts'].get(key,0)+1
        self.store.save(run, case, state, 'turn_started' if continuing else 'stage_started', {'stage':stage, 'attempt':state['_attempts'][str(stage)]})
        factory = Factory(state['_factory'], stages=5)
        try:
            if config['demo'] and config['fail_stage'] == stage: raise ValueError('Explicit Mock failure injection')
            if stage == 4:
                done = self.stream_step(run, case, config, fixture, state)
                if not done:
                    state['status'] = 'WAITING_STEP'
                    self.store.save(run, case, state, 'waiting_step', {'stage':4})
                    return
            elif config['demo']:
                state['results'][str(stage)] = {'source':'mock', 'summary':'离线技术夹具通过；不是模型测量结果。'}
            factory.advance(stage, lambda _: True, mode='supervised')
            state.update(completed_stage=stage, active_stage=None, gate=True,
                         status='GATE')
            state['_factory'] = factory.state
            self.store.save(run, case, state, 'stage_completed', {'stage':stage, 'gate':state['gate']})
        except Exception as exc:
            def failure(_): raise exc
            try: factory.advance(stage, failure, mode='supervised')
            except Exception: pass
            state['_factory'] = factory.state
            state.update(status=factory.state['status'], failures=deepcopy(factory.state['failures']), error=str(exc), gate=False)
            # Errors are operator-visible; never serialize input fixture or future dialogue.
            self.store.save(run, case, state, 'circuit_open' if state['status'] == 'CIRCUIT_OPEN' else 'stage_failed',
                            {'stage':stage, 'error':str(exc), 'proposal':factory.state.get('proposal')})

    def stream_step(self, run, case, config, fixture, state):
        skeleton = fixture['skeleton']
        index = len(state['dialogue'])
        event = skeleton[index]
        state['dialogue'].append({k:event[k] for k in ('seq','week','role','kind','text')})
        state['facts'] = []
        done = index + 1 == len(skeleton)
        state['_session'] = {'next_event': index + 1}
        state['progress'] = dict(week=event['week'], total_turns=index+1, done=done, turns=index+1, exit_condition='skeleton_complete',
                                 facts_met=True, exit_met=done, min_turns=1, max_turns=len(skeleton))
        self.store.save(run, case, state, 'turn_completed', {'stage':4, 'turn':state['dialogue'][-1], 'done':done})
        if done:
            proof = demo.verification(fixture)
            if proof.get('passed') is not True: raise ValueError('Mock verification failed')
            state['results']['4'] = {'source':'mock', 'summary':'V2 Mock 骨架验真通过；不是模型测量。'}
        return done


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--url', default='http://127.0.0.1:8764')
    commands = p.add_subparsers(dest='action', required=True)
    create = commands.add_parser('create')
    source = create.add_mutually_exclusive_group(required=True)
    source.add_argument('--demo', action='store_true')
    create.add_argument('--fail-stage', type=int, choices=range(1,6))
    for name in ['step','approve','retry','status']:
        q = commands.add_parser(name)
        q.add_argument('--run', required=name != 'status'); q.add_argument('--case')
    args = p.parse_args()
    # The control channel is local only; browser requests never issue commands.
    from urllib.parse import urlparse
    target = urlparse(args.url)
    if target.scheme != 'http' or target.hostname not in {'127.0.0.1','localhost','::1'}:
        p.error('control URL must be loopback HTTP')
    def request(path, data=None):
        req = Request(args.url.rstrip('/')+path, data=json.dumps(data).encode() if data is not None else None,
                      headers={'Content-Type':'application/json'})
        with urlopen(req, timeout=120) as response: return json.load(response)
    try:
        if args.action == 'status':
            result = request('/api/runs/'+args.run if args.run else '/api/runs')
        else:
            if args.action == 'create':
                payload = {'action':'create', 'demo_mode':args.demo, 'fail_stage':args.fail_stage}
            else:
                view = request('/api/runs/'+args.run)
                choices = [c for c in view['cases'] if args.case is None or c['id'] == args.case]
                if len(choices) != 1: p.error('select one existing Case with --case')
                payload = {'action':args.action, 'run':args.run, 'case':choices[0]['id'], 'expected_revision':choices[0]['revision']}
            result = request('/control',payload)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except HTTPError as exc:
        raise SystemExit(exc.read().decode())


if __name__ == '__main__': main()
