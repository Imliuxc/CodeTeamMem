"""Trusted pytest RPC bridge; imported by the control-only conftest.

Only JSON values and numbered callbacks cross the candidate boundary. The
worker never receives tests, expected values, or host filesystem locations.
"""
import importlib.abc
import importlib.util
import io
import json
import os
import selectors
import subprocess
import sys
import time
import tempfile
import types
import urllib.request

RUNNER = r'''
import importlib, json, sys, traceback
wire = sys.stdout
read = sys.stdin.readline
request = json.loads(read())
def emit(value):
    wire.write(json.dumps(value, allow_nan=False)+'\n'); wire.flush()
def decode(value):
    if isinstance(value, dict) and set(value)=={'__callback__'}:
        index=value['__callback__']
        def callback(*args, **kwargs):
            emit({'callback': index, 'args':args, 'kwargs':kwargs})
            reply=json.loads(read())
            if 'error' in reply: raise RuntimeError(reply['error'])
            return reply['value']
        return callback
    return value
try:
    # stdout of arbitrary candidate code is evidence, not the JSON protocol.
    sys.stdout=sys.stderr
    fn=getattr(importlib.import_module(request['module']),request['name'])
    result=fn(*[decode(v) for v in request['args']], **{k:decode(v) for k,v in request['kwargs'].items()})
    emit({'value':result})
except BaseException:
    emit({'error':traceback.format_exc()})
'''

class InfrastructureError(Exception):
    def __init__(self, message):
        marker=os.environ.get('CTM_INFRASTRUCTURE_MARKER')
        if marker:
            with open(marker,'w') as stream: json.dump({'error':message},stream)
        super().__init__(message)


class CandidateError(Exception):
    pass


def start_worker(*args, **kwargs):
    try:
        return subprocess.Popen(*args, **kwargs)
    except OSError as exc:
        raise InfrastructureError('Docker process unavailable: '+str(exc)) from None


def check_transport(worker):
    try:
        result=subprocess.run(['docker','exec',worker,'true'],capture_output=True,timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InfrastructureError('Docker transport probe failed: '+str(exc)) from None
    if result.returncode:
        raise InfrastructureError('Docker transport probe failed: '+result.stderr[:4096].decode(errors='replace'))


def invoke(worker, module, name, args, kwargs):
    callbacks=[]
    def encode(value):
        if callable(value):
            callbacks.append(value)
            return {'__callback__':len(callbacks)-1}
        return value
    payload=dict(module=module,name=name,args=[encode(v) for v in args],
                 kwargs={k:encode(v) for k,v in kwargs.items()})
    with tempfile.TemporaryFile(mode='w+b') as evidence, start_worker(['docker','exec','-i',worker,'timeout','60','python','-c',RUNNER],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=evidence,
                          text=True) as proc:
        try:
            proc.stdin.write(json.dumps(payload)+'\n'); proc.stdin.flush()
        except BrokenPipeError:
            check_transport(worker)
            raise CandidateError('candidate closed input pipe') from None
        deadline=time.monotonic()+65
        buffer=b''
        try:
            while True:
                if time.monotonic() >= deadline:
                    raise CandidateError('candidate runtime timeout')
                while b'\n' not in buffer:
                    with selectors.DefaultSelector() as selector:
                        selector.register(proc.stdout,selectors.EVENT_READ)
                        if not selector.select(max(0,deadline-time.monotonic())):
                            raise CandidateError('candidate runtime timeout')
                    chunk=os.read(proc.stdout.fileno(),65536)
                    if not chunk:
                        evidence.seek(0)
                        raw=evidence.read(4096).decode(errors='replace')
                        check_transport(worker)
                        raise CandidateError('candidate missing JSON output: '+raw)
                    buffer+=chunk
                    if len(buffer)>1048576:
                        raise CandidateError('candidate oversized JSON output')
                line,buffer=buffer.split(b'\n',1)
                try: result=json.loads(line)
                except ValueError: raise CandidateError('candidate invalid JSON: '+line[:2000].decode(errors='replace')) from None
                if type(result) is not dict: raise CandidateError('candidate invalid result object')
                if 'callback' in result:
                    index=result['callback']
                    if type(index) is not int or not 0<=index<len(callbacks):
                        raise CandidateError('candidate unknown callback')
                    try: reply={'value':callbacks[index](*result['args'],**result['kwargs'])}
                    except Exception as exc: reply={'error':str(exc)}
                    try:
                        proc.stdin.write(json.dumps(reply)+'\n'); proc.stdin.flush()
                    except BrokenPipeError:
                        check_transport(worker)
                        raise CandidateError('candidate closed callback pipe') from None
                    continue
                if 'error' in result: raise CandidateError(str(result['error']))
                if set(result)!={'value'}: raise CandidateError('candidate invalid response')
                return result['value']
        finally:
            proc.kill()
            proc.communicate()


def install(config):
    os.environ['CTM_INFRASTRUCTURE_MARKER']=config['infrastructure_marker']
    class Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, fullname, path=None, target=None):
            if fullname.split('.')[0] in config['packages']:
                return importlib.util.spec_from_loader(fullname,self,is_package=fullname in config['packages'])
        def create_module(self, spec): return types.ModuleType(spec.name)
        def exec_module(self, module):
            def get(name):
                if name.startswith('__'): raise AttributeError(name)
                return lambda *args, **kwargs: invoke(config['worker'],module.__name__,name,args,kwargs)
            module.__getattr__=get
    sys.meta_path.insert(0,Finder())
    original=urllib.request.urlopen
    def urlopen(request,*args,**kwargs):
        if getattr(request,'full_url',request)=='http://world:8080/snapshot':
            return io.BytesIO(json.dumps(config['snapshot']).encode())
        return original(request,*args,**kwargs)
    urllib.request.urlopen=urlopen
    os.environ['WORLD_URL']='http://world:8080/snapshot'
