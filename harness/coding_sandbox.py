"""Disposable Docker boundary. Only the repository enters the worker container."""
import json
import os
import shutil
import sys
from pathlib import Path
import subprocess
import tempfile
import time
import uuid
from .budget_guard import pages
from .stage1_errors import EnvError


def command(args, timeout=120, max_bytes=65536, cwd=None):
    # Capture on disk, read a bounded prefix; never expose unbounded tool output.
    try:
        with tempfile.TemporaryFile() as out:
            result = subprocess.run(args, stdout=out, stderr=subprocess.STDOUT, timeout=timeout, cwd=cwd)
            total = out.tell(); out.seek(0)
            data = out.read(max_bytes)
        return {'returncode':result.returncode, 'text':data.decode(errors='replace'),
                'total_bytes':total, 'truncated':total > max_bytes}
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EnvError(f'local command failed ({type(exc).__name__})') from None


class Sandbox:
    def __init__(self, repository, profile_config, profile, *, workspace_image, service_image, network_subnet=None, subnet_pool=None):
        self.repo, self.profile_config = Path(repository).resolve(), Path(profile_config).resolve()
        self.profile, self.workspace_image, self.service_image = profile, workspace_image, service_image
        self.network_subnet = network_subnet
        self.subnet_pool = subnet_pool
        token = uuid.uuid4().hex[:12]
        self.network, self.service, self.worker, self.volume = ['ctm-'+token+s for s in ('-net','-world','-worker','-data')]
        self.config_volume=self.volume+'-config'

    def checked(self, args):
        result = command(args)
        if result['returncode'] or result['text'].lstrip().startswith(('Error','error:','fatal:')):
            raise EnvError('Docker setup command failed: '+result['text'][:500])
        return result

    def stage(self, source, volume, destination='.'):
        # Docker cp rejects read-only-rootfs destinations (including tmpfs).
        # Only this never-started control-side transfer container is writable.
        name=self.worker+'-transfer'
        try:
            self.checked(['docker','create','--name',name,'--network','none',
                          '-v',f'{volume}:/staging',self.workspace_image,'true'])
            target='/staging' if destination=='.' else '/staging/'+destination
            self.checked(['authbash','docker','cp',str(source),name+':'+target])
        finally: command(['docker','rm','-f',name])

    @staticmethod
    def limits():
        return ['--cap-drop=ALL','--security-opt=no-new-privileges','--memory=1g','--cpus=1',
                '--pids-limit=128','--read-only','--tmpfs','/tmp:rw,nosuid,size=64m']

    def __enter__(self):
        if not self.repo.is_dir() or not self.profile_config.is_file(): raise EnvError('sandbox inputs missing')
        try:
            network_args=['docker','network','create','--internal']
            if self.network_subnet:
                import ipaddress
                ipaddress.ip_network(self.network_subnet,strict=True)
                network_args.extend(['--subnet',self.network_subnet])
            try:
                self.checked([*network_args,self.network])
            except EnvError as exc:
                if not self.subnet_pool or 'address pools have been fully subnetted' not in str(exc):
                    raise
                import ipaddress
                for subnet in ipaddress.ip_network(self.subnet_pool).subnets(new_prefix=28):
                    try:
                        self.checked([*network_args,'--subnet',str(subnet),self.network])
                        break
                    except EnvError as conflict:
                        if 'overlap' not in str(conflict).lower():
                            raise
                else:
                    raise EnvError('project fallback subnet pool exhausted') from exc
            self.stage(self.profile_config,self.config_volume,'world_profile.yaml')
            self.stage(str(self.repo)+'/.',self.volume)
            self.checked(['docker','run','-d','--name',self.service,'--network',self.network,
                '--network-alias','world',*self.limits(),'-v',f'{self.config_volume}:/config:ro',
                self.service_image,'--profile',self.profile])
            self.checked(['docker','run','-d','--name',self.worker,'--network',self.network,*self.limits(),
                '--user',f'{os.getuid()}:{os.getgid()}',
                '-v',f'{self.volume}:/home/worker/workspace', '-w','/home/worker/workspace',
                '-e','WORLD_URL=http://world:8080/snapshot',self.workspace_image,'sleep','infinity'])
            for _ in range(30):
                result = self.exec(['python','-c', "from urllib.request import Request,urlopen; print(urlopen(Request('http://world:8080/snapshot',data=b'{}',headers={'Content-Type':'application/json'}),timeout=1).read().decode())"])
                if result['returncode'] == 0: return self
                time.sleep(0.1)
            raise EnvError('external world service did not become ready: '+result['text'][-1000:])
        except Exception:
            self.capture_startup_diagnostics()
            self.close(); raise

    def capture_startup_diagnostics(self):
        """Capture only this sandbox's resources, before cleanup removes evidence."""
        probes = {
            'world_logs': ['docker', 'logs', '--tail', '200', self.service],
            'world_state': ['docker', 'inspect', '--format', '{{json .State}}', self.service],
            'world_networks': ['docker', 'inspect', '--format', '{{json .NetworkSettings.Networks}}', self.service],
            'worker_networks': ['docker', 'inspect', '--format', '{{json .NetworkSettings.Networks}}', self.worker],
            'network_endpoints': ['docker', 'network', 'inspect', '--format', '{{json .Containers}}', self.network],
        }
        evidence = {'service': self.service, 'worker': self.worker, 'network': self.network}
        for name, args in probes.items():
            try:
                evidence[name] = command(args, timeout=10, max_bytes=32768)
            except Exception as exc:
                evidence[name] = {'capture_error': type(exc).__name__}
        self.startup_diagnostics = evidence
        print('SANDBOX_STARTUP_DIAGNOSTICS ' + json.dumps(evidence, ensure_ascii=False),
              file=sys.stderr, flush=True)

    def exec(self, args, timeout=60):
        return command(['docker','exec',self.worker,'timeout',str(timeout),*args], timeout=timeout+5)

    def snapshot(self):
        result = self.exec(['python','-c', "from urllib.request import Request,urlopen; print(urlopen(Request('http://world:8080/snapshot',data=b'{}',headers={'Content-Type':'application/json'}),timeout=3).read().decode())"])
        if result['returncode']: raise EnvError('world HTTP request failed')
        return json.loads(result['text'])

    def sync_file(self, relative):
        self.stage(self.repo/relative,self.volume,relative)

    def hidden_judge(self, tests, *, report=None, test_name=None):
        # The control process sees tests but never imports workspace code.
        # RPC proxies send only function arguments into the existing worker.
        self.checked(['docker', 'inspect', self.worker])
        with tempfile.TemporaryDirectory(prefix='ctm-judge-') as tmp:
            control = Path(tmp)
            shutil.copytree(tests, control/'tests')
            shutil.copyfile(Path(__file__).with_name('judge_proxy.py'), control/'judge_proxy.py')
            config = dict(worker=self.worker, infrastructure_marker=str(control/'infrastructure.json'), snapshot=self.snapshot(), packages=sorted(
                p.name for p in self.repo.iterdir() if p.is_dir() and (p/'__init__.py').exists()))
            (control/'conftest.py').write_text('import judge_proxy\njudge_proxy.install('+repr(config)+')\n')
            target = control/'tests'/test_name if test_name else control/'tests'
            xml = control/'result.xml'
            result = command(['env','PYTEST_DISABLE_PLUGIN_AUTOLOAD=1', 'PYTHONPATH='+str(control),
                sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                '--rootdir='+str(control), '--confcutdir='+str(control),
                '--junitxml='+str(xml), str(target)], timeout=120, cwd=control)
            if report is not None:
                Path(report).with_suffix('.pytest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
            if (control/'infrastructure.json').exists():
                raise EnvError('Docker judge transport failed: '+(control/'infrastructure.json').read_text())
            if not xml.is_file(): raise EnvError('judge XML read failed; pytest output: '+result['text'][-1200:])
            xml_text=xml.read_text()
            if report is not None: Path(report).write_text(xml_text)
            return self.judge_result(result, xml_text)

    @staticmethod
    def judge_result(result, xml_text):
        import xml.etree.ElementTree as ET
        try: cases=ET.fromstring(xml_text).findall('.//testcase')
        except ET.ParseError: raise EnvError('judge returned invalid XML; raw evidence saved') from None
        result.update(collected=len(cases), failed=sum(c.find('failure') is not None for c in cases),
                      errors=sum(c.find('error') is not None for c in cases),
                      skipped=sum(c.find('skipped') is not None for c in cases))
        result['xml'] = xml_text
        result['candidate_error'] = ('collection' if result['errors'] or not cases else
            'execution' if 'judge_proxy.CandidateError:' in result['text'] or result['returncode'] not in (0,1) else None)
        if result['candidate_error']:
            result['returncode'] = result['returncode'] or 1
        result['failed_tests'] = sorted(c.attrib.get('classname','')+'::'+c.attrib['name'] for c in cases
            if c.find('failure') is not None or c.find('error') is not None)
        result['passed_tests'] = sorted(c.attrib.get('classname','')+'::'+c.attrib['name'] for c in cases
            if all(c.find(k) is None for k in ('failure','error','skipped')))
        return result

    def judge(self, tests, *, report=None, base=False, test_name=None):
        if not base:
            return self.hidden_judge(tests, report=report, test_name=test_name)
        # Public tests contain no hidden answers. Authorized cp handles
        # TSD without rewriting/decrypting host files or mounting wrapped bytes.
        name = self.worker+'-judge'
        tests_volume=self.volume+'-tests'
        try:
            self.checked(['docker','run','-d','--name',name,'--network',self.network,*self.limits(),
                '--user',f'{os.getuid()}:{os.getgid()}',
                '-v',f'{self.volume}:/home/worker/workspace:ro', '-w','/home/worker/workspace',
                '-e','PYTHONPATH=/home/worker/workspace','-e','WORLD_URL=http://world:8080/snapshot',
                self.workspace_image,'sleep','infinity'])
            target='/home/worker/workspace/tests_base' if base else '/judge/'+test_name if test_name else '/judge'
            result = command(['docker','exec',name,'timeout','60','python','-m','pytest','-q',
                '-p','no:cacheprovider','--junitxml=/tmp/result.xml',target],timeout=70)
            if report is not None:
                Path(report).with_suffix('.pytest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
            # /tmp is tmpfs: read through the running process, not Docker archive.
            exported=command(['docker','exec',name,'python','-c',
                "from pathlib import Path; import sys; sys.stdout.write(Path('/tmp/result.xml').read_text())"],
                timeout=10,max_bytes=1048576)
            if exported['returncode'] or exported['truncated']:
                raise EnvError('judge XML read failed; pytest output: '+result['text'][-1200:])
            xml_text=exported['text']
            if report is not None: Path(report).write_text(xml_text)
            return self.judge_result(result, xml_text)
        finally:
            command(['docker','rm','-f',name])
            command(['docker','volume','rm',tests_volume])

    def close(self):
        for name in (self.worker,self.service): command(['docker','rm','-f',name])
        command(['docker','network','rm',self.network])
        command(['docker','volume','rm',self.volume])
        command(['docker','volume','rm',self.config_volume])

    def __exit__(self, *args): self.close()
