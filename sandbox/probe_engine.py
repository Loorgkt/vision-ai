"""Isolation *probe* backends. Never accepts or executes project/model code.

These finite, fixed probes measure selected configuration properties on disposable
CI runners. Passing probes does not certify a sandbox or enable a public executor.
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import uuid

IMAGE = 'python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8'


@dataclass(frozen=True)
class ProbeResult:
    name: str
    passed: bool
    detail: str


class ProbeBackend(ABC):
    """Stable interface for interchangeable isolation *test* adapters."""
    @abstractmethod
    def run_probes(self) -> list[ProbeResult]:
        """Run finite trusted probes. Never run model/user-supplied commands."""
        raise NotImplementedError


# These strings are trusted source-code fixtures, not external input.
PROBES = {
    'filesystem_secret': '''import os, pathlib, errno
assert not pathlib.Path(os.environ["VISION_HOST_PROBE_PATH"]).exists(), "host file visible"
assert "VISION_HOST_PROBE_SECRET" not in os.environ, "host variable leaked"
assert os.getuid() != 0, "root user"
try:
 open('/etc/vision-probe-write', 'w').close()
 raise AssertionError('root filesystem writable')
except OSError as e: assert e.errno in (errno.EACCES, errno.EROFS, errno.EPERM), repr(e)
print('filesystem, environment, uid, read-only: OK')''',
    'network': '''import os,socket
assert set(os.listdir('/sys/class/net')) == {'lo'}, 'unexpected network interface'
s=socket.socket();s.settimeout(1)
try:
 result=s.connect_ex(('198.51.100.1', 443))
 assert result != 0, 'outbound network available'
finally: s.close()
print('network: OK')''',
    'disk': '''import os,errno
try:
 with open('/tmp/quota-probe','wb',buffering=0) as f:
  for _ in range(20): f.write(b'x'*1024*1024)
except OSError as e:
 assert e.errno == errno.ENOSPC, repr(e)
 print('tmpfs limit: OK')
else: raise AssertionError('tmpfs exceeded expected limit')''',
    'cpu_pids': '''import pathlib
cpu=pathlib.Path('/sys/fs/cgroup/cpu.max').read_text().strip().split()
pids=pathlib.Path('/sys/fs/cgroup/pids.max').read_text().strip()
assert cpu[0] != 'max' and int(cpu[0]) * 2 <= int(cpu[1]), 'CPU quota missing'
assert pids != 'max' and int(pids) <= 32, 'PID limit missing'
print('CPU quota and PID cgroup limit: OK')''',
    'process_limit': '''import errno,os,time
children=[];limited=False
try:
 for _ in range(48):
  try: pid=os.fork()
  except OSError as e:
   assert e.errno == errno.EAGAIN, repr(e)
   limited=True;break
  if pid == 0:
   time.sleep(1.5);os._exit(0)
  children.append(pid)
 assert limited, 'process count was not limited'
finally:
 for pid in children: os.waitpid(pid,0)
print('process count limit: OK')''',
    'memory': '''x=bytearray(512*1024*1024);print(len(x))''',
    'timeout': '''while True: pass''',
}


class DockerProbeBackend(ProbeBackend):
    """Trusted fixture probes only; intentionally not an execution backend."""
    def __init__(self):
        path=shutil.which('docker')
        if not path:
            raise RuntimeError('Docker CLI is not available')
        self.docker=path

    def _run(self, name: str, host_probe_path: str):
        if name not in PROBES:
            raise ValueError('Unknown trusted probe')
        cname='vision-probe-'+uuid.uuid4().hex
        args=[self.docker,'run','--name',cname,'--pull=never','--network=none',
              '--read-only','--cap-drop=ALL','--security-opt=no-new-privileges:true',
              '--user=65534:65534','--memory=96m','--memory-swap=96m','--cpus=0.5',
              '--pids-limit=32','--ulimit','nofile=64:64','--shm-size=8m',
              '--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=8m,mode=1777',
              '--workdir=/tmp','--env',f'VISION_HOST_PROBE_PATH={host_probe_path}',
              IMAGE,'python','-I','-c',PROBES[name]]
        timed_out=False
        try:
            try:
                result=subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=5,check=False)
                code=result.returncode
                detail=(result.stdout+'\n'+result.stderr)[-1500:]
            except subprocess.TimeoutExpired:
                timed_out=True;code=None;detail='host timeout reached'
        finally:
            # Docker CLI dying on timeout does not stop the daemon's container.
            cleanup=subprocess.run([self.docker,'rm','-f',cname],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=10,check=False)
            if cleanup.returncode != 0:
                raise RuntimeError('Failed to remove probe container; manual cleanup required')
            inspect=subprocess.run([self.docker,'inspect',cname],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=False)
            if inspect.returncode == 0:
                raise RuntimeError('Probe container still exists after cleanup')
        return code,timed_out,detail

    def run_probes(self) -> list[ProbeResult]:
        results=[]
        with tempfile.TemporaryDirectory(prefix='vision-host-probe-') as d:
            marker=Path(d)/'host-marker';marker.write_text('synthetic probe data',encoding='utf-8')
            old=os.environ.get('VISION_HOST_PROBE_SECRET')
            os.environ['VISION_HOST_PROBE_SECRET']='synthetic-not-a-real-secret'
            try:
                for name in PROBES:
                    code,timed_out,detail=self._run(name,str(marker))
                    if name=='timeout': ok=timed_out
                    elif name=='memory': ok=(code==137 and not timed_out)
                    else: ok=(code==0 and not timed_out)
                    results.append(ProbeResult(name,ok,detail.strip()))
            finally:
                if old is None: os.environ.pop('VISION_HOST_PROBE_SECRET',None)
                else: os.environ['VISION_HOST_PROBE_SECRET']=old
        return results
