#!/usr/bin/env python3
"""Switch an already verified runtime, with compensating pointer/service rollback.

Called only by the locked deployment wrapper. No schema or unit-file changes.
"""
import argparse
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

ROOT=Path('/home/lightworld/webapps/cedar-command360/runtime')
SERVICES=('cedar-command360-api.service','cedar-command360-web.service')
SHA=re.compile(r'[0-9a-f]{40}')


class ActivationError(RuntimeError):
    pass


def validate_target(root,target):
    if not re.fullmatch(r'releases/[0-9a-f]{40}',target):
        raise ActivationError('Invalid runtime target.')
    release=root/target
    if root.is_symlink() or (root/'releases').is_symlink() or release.is_symlink() or not release.is_dir():
        raise ActivationError('Runtime target must be a real release directory.')
    return target


def pointer(root,name):
    path=root/name
    if not path.is_symlink():raise ActivationError('Expected existing runtime pointer: '+name)
    return validate_target(root,os.readlink(path))


def switch(root,name,target):
    validate_target(root,target)
    # Temporary directory on the same filesystem; atomic replace without an
    # interval in which the stable pointer is missing.
    with tempfile.TemporaryDirectory(prefix='.activation-',dir=root) as temp:
        link=Path(temp)/name
        link.symlink_to(target)
        os.replace(link,root/name)


def activate(root,sha,restart,healthy):
    root=Path(root)
    if not SHA.fullmatch(sha):raise ActivationError('Invalid candidate SHA.')
    candidate=validate_target(root,'releases/'+sha)
    former=pointer(root,'current')
    prior_rollback=pointer(root,'rollback')
    if candidate==former:
        raise ActivationError('Candidate is already current; use rehearsal instead.')
    if not healthy():raise ActivationError('Former release is not healthy; activation refused.')
    # Every failure from the first attempted switch onward, including a
    # failed rollback-pointer write, must compensate. Never reverse schema.
    try:
        switch(root,'current',candidate)
        restart()
        if not healthy():raise ActivationError('Candidate did not pass health checks.')
        switch(root,'rollback',former)
    except BaseException as failure:
        try:
            switch(root,'current',former)
            switch(root,'rollback',prior_rollback)
            restart()
            if not healthy():raise ActivationError('Former release health check failed.')
        except BaseException as recovery_failure:
            raise ActivationError('ACTIVATION_FAILED_ROLLBACK_UNVERIFIED: operator intervention required.') from recovery_failure
        raise ActivationError('ACTIVATION_FAILED_ROLLBACK_VERIFIED: former release restored.') from failure


def run(*args):
    return subprocess.run(args,check=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=60).stdout.strip()


def verify_units(root):
    for unit,directory in zip(SERVICES,('backend','frontend')):
        actual=run('systemctl','show',unit,'-p','WorkingDirectory','--value')
        if actual!=str(root/'current'/directory):
            raise ActivationError('Both services must already use the canonical runtime/current path.')


def restart():
    run('systemctl','restart',*SERVICES)


def healthy(attempts=12):
    checks=(('http://127.0.0.1:8184/api/v1/health/','200'),
            ('https://icommand360.lightworldtech.com/','200'),
            ('https://icommand360.lightworldtech.com/api/v1/me/','403'))
    for i in range(attempts):
        try:
            for unit in SERVICES:run('systemctl','is-active','--quiet',unit)
            if all(run('curl','-sS','--max-time','5','-o','/dev/null','-w','%{http_code}',url)==code for url,code in checks):
                return True
        except (subprocess.SubprocessError,OSError):
            pass
        if i+1<attempts:time.sleep(2)
    return False


def interrupt(signum,frame):
    raise ActivationError('Activation interrupted by signal '+str(signum))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('sha')
    args=parser.parse_args()
    if os.geteuid()!=0:raise SystemExit('Root deployment wrapper required.')
    signal.signal(signal.SIGTERM,interrupt)
    signal.signal(signal.SIGINT,interrupt)
    try:
        verify_units(ROOT)
        activate(ROOT,args.sha,restart,healthy)
    except (ActivationError,OSError,subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc))
    print('COORDINATED_RUNTIME_ACTIVATED sha='+args.sha)


if __name__=='__main__':main()
