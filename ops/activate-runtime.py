#!/usr/bin/env python3
"""Switch an already verified runtime, with compensating pointer/service rollback.

Called only by the locked deployment wrapper. No schema or unit-file changes.
"""
import argparse
import fcntl
import stat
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
        errors=[]
        restored=False
        try:
            switch(root,'current',former)
            restored=pointer(root,'current')==former
        except BaseException as exc:
            errors.append(exc)
        try:
            switch(root,'rollback',prior_rollback)
        except BaseException as exc:
            errors.append(exc)
        # The former service must be restarted even if secondary rollback
        # metadata failed. Never restart against an unverified current path.
        if restored:
            try:
                restart()
                if not healthy():raise ActivationError('Former release health check failed.')
            except BaseException as exc:
                errors.append(exc)
        if not restored or errors:
            raise ActivationError('ACTIVATION_FAILED_ROLLBACK_UNVERIFIED: operator intervention required.') from failure
        raise ActivationError('ACTIVATION_FAILED_ROLLBACK_VERIFIED: former release restored.') from failure


def run(*args):
    return subprocess.run(args,check=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=60).stdout.strip()


def verify_units(root):
    # Pin the existing reviewed service entrypoints as well as their cwd.
    # A healthy HTTP response alone cannot prove a unit started the candidate
    # if its ExecStart still targets an old release.
    commands=(
        ('/usr/bin/python3.11','/usr/bin/python3.11 -m gunicorn config.wsgi:application --bind 127.0.0.1:8184 --workers 2 --timeout 60 --access-logfile -'),
        ('/usr/bin/node','/usr/bin/node '+str(root/'current'/'frontend'/'server.js')),
    )
    for unit,directory,(executable,argv) in zip(SERVICES,('backend','frontend'),commands):
        actual=run('systemctl','show',unit,'-p','WorkingDirectory','--value')
        if actual!=str(root/'current'/directory):
            raise ActivationError('Both services must already use the canonical runtime/current path.')
        actual=run('systemctl','show',unit,'-p','ExecStart','--value')
        prefix='{ path='+executable+' ; argv[]='+argv+' ; ignore_errors=no ; '
        if not actual.startswith(prefix) or actual.count('{ path=')!=1 or not actual.endswith(' }'):
            raise ActivationError('Service entrypoint does not match the reviewed runtime: '+unit)


def restart():
    run('systemctl','restart',*SERVICES)


class RuntimeIdentityError(ActivationError):
    pass


def process_cwd(pid):
    return os.readlink('/proc/'+pid+'/cwd')


def running_release_identity(root):
    # Resolve the immutable release, not the mutable current symlink.
    target=pointer(root,'current')
    pids=[]
    for unit,directory in zip(SERVICES,('backend','frontend')):
        run('systemctl','is-active','--quiet',unit)
        pid=run('systemctl','show',unit,'-p','MainPID','--value')
        if not re.fullmatch(r'[1-9][0-9]*',pid):
            raise RuntimeIdentityError('Service has no valid main PID: '+unit)
        if process_cwd(pid)!=str(root.resolve()/target/directory):
            raise RuntimeIdentityError('Service is not running from the current release: '+unit)
        if run('systemctl','show',unit,'-p','MainPID','--value')!=pid:
            raise RuntimeIdentityError('Main PID changed during verification: '+unit)
        pids.append(pid)
    if pointer(root,'current')!=target:
        raise RuntimeIdentityError('Current release changed during verification.')
    return target,tuple(pids)


def healthy(attempts=12,root=ROOT):
    checks=(('http://127.0.0.1:8184/api/v1/health/','200'),
            ('https://icommand360.lightworldtech.com/','200'),
            ('https://icommand360.lightworldtech.com/api/v1/me/','403'))
    for i in range(attempts):
        try:
            identity=running_release_identity(root)
            if (all(run('curl','-sS','--max-time','5','-o','/dev/null','-w','%{http_code}',url)==code for url,code in checks)
                    and running_release_identity(root)==identity):
                return True
        except (RuntimeIdentityError,subprocess.SubprocessError,OSError):
            pass
        if i+1<attempts:time.sleep(2)
    return False


def interrupt(signum,frame):
    raise ActivationError('Activation interrupted by signal '+str(signum))


def verify_locks(locks):
    for fd,path in locks:
        try:
            inherited=os.fstat(fd)
            expected=os.stat(path,follow_symlinks=False)
            if (not stat.S_ISREG(expected.st_mode) or
                    (inherited.st_dev,inherited.st_ino)!=(expected.st_dev,expected.st_ino)):
                raise ValueError('Lock identity mismatch.')
            # The inherited open-file description already holds this lock in
            # the wrapper. Do not proceed if another operator owns the lock.
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except (OSError,ValueError) as exc:
            raise ActivationError('Required deployment lock is missing or busy.') from exc


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('sha')
    args=parser.parse_args()
    if os.geteuid()!=0:raise SystemExit('Root deployment wrapper required.')
    signal.signal(signal.SIGTERM,interrupt)
    signal.signal(signal.SIGINT,interrupt)
    try:
        verify_locks(((8,'/run/lock/icommand360-deploy.lock'),
                      (9,'/run/lock/lightworld-deploy/heavy-deploy.lock')))
        verify_units(ROOT)
        activate(ROOT,args.sha,restart,healthy)
    except (ActivationError,OSError,subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc))
    print('COORDINATED_RUNTIME_ACTIVATED sha='+args.sha)


if __name__=='__main__':main()
