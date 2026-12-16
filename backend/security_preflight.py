#!/usr/bin/env python3
"""Report available isolation primitives without enabling or running user code."""
import json
import os
from pathlib import Path
import shutil
import subprocess


def probe():
    executables={name: bool(shutil.which(name)) for name in ('docker','podman','bwrap','runsc','unshare')}
    cgroup=Path('/sys/fs/cgroup')
    report={'executables':executables, 'cgroup_writable':os.access(cgroup,os.W_OK),
            'namespace_probe':'not available', 'host_file_visible_in_namespace':None,
            'sandbox_verified':False,'executor_enabled':False}
    # This uses only a fixed command; no model or project code is accepted.
    if executables['unshare']:
        try:
            result=subprocess.run(['unshare','-Urnm','sh','-c','test -r /etc/passwd'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3,check=False)
            report['namespace_probe']='available' if result.returncode==0 else 'unavailable or restricted'
            if result.returncode==0: report['host_file_visible_in_namespace']=True
        except (OSError,subprocess.TimeoutExpired): report['namespace_probe']='unavailable or restricted'
    return report

if __name__=='__main__': print(json.dumps(probe(),indent=2))
