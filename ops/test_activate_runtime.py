"""Fault injection on temporary pointers and simulated services; no live I/O."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('activation',Path(__file__).with_name('activate-runtime.py'))
a=importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)
OLD='a'*40
NEW='b'*40
PRIOR='c'*40


class RuntimeActivationTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        for sha in (OLD,NEW,PRIOR):(self.root/'releases'/sha).mkdir(parents=True)
        for name,sha in (('current',OLD),('rollback',PRIOR)):
            (self.root/name).symlink_to('releases/'+sha)
        self.restarts=[]

    def restart(self):
        self.restarts.append(self.current())

    def current(self):return os.readlink(self.root/'current')
    def rollback(self):return os.readlink(self.root/'rollback')

    def restored(self):
        self.assertEqual(self.current(),'releases/'+OLD)
        self.assertEqual(self.rollback(),'releases/'+PRIOR)

    def test_success_keeps_old_current_as_rollback(self):
        a.activate(self.root,NEW,self.restart,lambda:True)
        self.assertEqual(self.current(),'releases/'+NEW)
        self.assertEqual(self.rollback(),'releases/'+OLD)
        self.assertEqual(self.restarts,['releases/'+NEW])

    def test_failed_health_restores_both_pointers_and_restarts(self):
        with self.assertRaisesRegex(a.ActivationError,'ROLLBACK_VERIFIED'):
            a.activate(self.root,NEW,self.restart,lambda:self.current()=='releases/'+OLD)
        self.restored()
        self.assertEqual(self.restarts,['releases/'+NEW,'releases/'+OLD])

    def test_restart_failure_and_interrupt_compensate(self):
        for error in (OSError('synthetic restart failure'),KeyboardInterrupt()):
            def restart():
                self.restart()
                if self.current()=='releases/'+NEW:raise error
            with self.assertRaisesRegex(a.ActivationError,'ROLLBACK_VERIFIED'):
                a.activate(self.root,NEW,restart,lambda:True)
            self.restored()

    def test_failure_after_rollback_pointer_write_compensates(self):
        original=a.switch
        def switch(root,name,target):
            original(root,name,target)
            if name=='rollback' and target=='releases/'+OLD:raise OSError('synthetic failure after replace')
        with patch.object(a,'switch',side_effect=switch):
            with self.assertRaisesRegex(a.ActivationError,'ROLLBACK_VERIFIED'):
                a.activate(self.root,NEW,self.restart,lambda:True)
        self.restored()

    def test_failed_recovery_is_not_reported_as_verified(self):
        with self.assertRaisesRegex(a.ActivationError,'ROLLBACK_UNVERIFIED'):
            a.activate(self.root,NEW,self.restart,iter([True,False,False]).__next__)
        self.restored()

    def test_secondary_restore_failure_still_restarts_former_current(self):
        original=a.switch
        def switch(root,name,target):
            if name=='rollback' and target=='releases/'+PRIOR:raise OSError('synthetic pointer failure')
            original(root,name,target)
        with patch.object(a,'switch',side_effect=switch):
            with self.assertRaisesRegex(a.ActivationError,'ROLLBACK_UNVERIFIED'):
                a.activate(self.root,NEW,self.restart,lambda:self.current()=='releases/'+OLD)
        self.assertEqual(self.current(),'releases/'+OLD)
        self.assertEqual(self.restarts,['releases/'+NEW,'releases/'+OLD])

    def test_locks_require_matching_file_identity_and_availability(self):
        path=self.root/'lock';other=self.root/'other-lock'
        with path.open('w') as owner,other.open('w') as unrelated,path.open('r+') as competitor:
            a.verify_locks([(owner.fileno(),path)])
            for fd in (unrelated.fileno(),competitor.fileno(),-1):
                with self.assertRaisesRegex(a.ActivationError,'missing or busy'):
                    a.verify_locks([(fd,path)])

    def test_units_require_reviewed_entrypoints_and_working_directories(self):
        api='/usr/bin/python3.11'
        node='/usr/bin/node'
        api_argv=api+' -m gunicorn config.wsgi:application --bind 127.0.0.1:8184 --workers 2 --timeout 60 --access-logfile -'
        web_argv=node+' '+str(self.root/'current'/'frontend'/'server.js')
        def entry(executable,argv):
            return '{ path='+executable+' ; argv[]='+argv+' ; ignore_errors=no ; status=0/0 }'
        responses={
            (a.SERVICES[0],'WorkingDirectory'):str(self.root/'current'/'backend'),
            (a.SERVICES[1],'WorkingDirectory'):str(self.root/'current'/'frontend'),
            (a.SERVICES[0],'ExecStart'):entry(api,api_argv),
            (a.SERVICES[1],'ExecStart'):entry(node,web_argv),
        }
        def run(*args):return responses[(args[2],args[4])]
        with patch.object(a,'run',side_effect=run):
            a.verify_units(self.root)
            key=(a.SERVICES[1],'ExecStart')
            for invalid in (
                entry(node,node+' '+str(self.root/'releases'/OLD/'frontend'/'server.js')),
                entry('/bin/sh','/bin/sh -c '+web_argv),
                entry(node,web_argv).replace('ignore_errors=no','ignore_errors=yes'),
                entry(node,web_argv)+' '+entry(node,web_argv),
            ):
                responses[key]=invalid
                with self.assertRaisesRegex(a.ActivationError,'entrypoint'):
                    a.verify_units(self.root)
            responses[key]=entry(node,web_argv)
            responses[(a.SERVICES[0],'WorkingDirectory')]=str(self.root/'releases'/OLD/'backend')
            with self.assertRaisesRegex(a.ActivationError,'canonical'):
                a.verify_units(self.root)

    def test_running_release_identity_rejects_stale_or_missing_processes(self):
        pids={a.SERVICES[0]:'101',a.SERVICES[1]:'102'}
        paths={'101':str(self.root/'releases'/OLD/'backend'),
               '102':str(self.root/'releases'/OLD/'frontend')}
        def run(*args):
            return pids[args[2]] if args[1]=='show' else ''
        with patch.object(a,'run',side_effect=run),patch.object(a,'process_cwd',side_effect=paths.__getitem__):
            self.assertEqual(a.running_release_identity(self.root),('releases/'+OLD,('101','102')))
            a.switch(self.root,'current','releases/'+NEW)
            with self.assertRaisesRegex(a.RuntimeIdentityError,'not running'):
                a.running_release_identity(self.root)
            a.switch(self.root,'current','releases/'+OLD)
            for invalid in ('0','-1','not-a-pid'):
                pids[a.SERVICES[0]]=invalid
                with self.assertRaisesRegex(a.RuntimeIdentityError,'valid main PID'):
                    a.running_release_identity(self.root)

    def test_health_requires_stable_release_and_pid_identity(self):
        before=('releases/'+OLD,('101','102'))
        after=('releases/'+OLD,('103','102'))
        def http(*args):
            return '403' if args[-1].endswith('/me/') else '200'
        with patch.object(a,'run',side_effect=http):
            for second,expected in ((before,True),(after,False)):
                with patch.object(a,'running_release_identity',side_effect=[before,second]):
                    self.assertEqual(a.healthy(attempts=1,root=self.root),expected)
            for error in (a.RuntimeIdentityError('stale'),FileNotFoundError('exited')):
                with patch.object(a,'running_release_identity',side_effect=error):
                    self.assertFalse(a.healthy(attempts=1,root=self.root))
            with patch.object(a,'running_release_identity',side_effect=a.ActivationError('interrupted')):
                with self.assertRaisesRegex(a.ActivationError,'interrupted'):
                    a.healthy(attempts=1,root=self.root)

    def test_unhealthy_baseline_and_same_candidate_are_refused(self):
        with self.assertRaisesRegex(a.ActivationError,'Former release is not healthy'):
            a.activate(self.root,NEW,self.restart,lambda:False)
        with self.assertRaisesRegex(a.ActivationError,'already current'):
            a.activate(self.root,OLD,self.restart,lambda:True)
        self.restored()
        self.assertEqual(self.restarts,[])

    def test_invalid_or_symlinked_release_refused(self):
        (self.root/'releases'/NEW).rmdir()
        (self.root/'releases'/NEW).symlink_to(self.root/'releases'/OLD)
        for sha in (NEW,'../outside'):
            with self.assertRaises(a.ActivationError):a.activate(self.root,sha,self.restart,lambda:True)
        self.restored()
        self.assertEqual(self.restarts,[])


if __name__=='__main__':unittest.main()
