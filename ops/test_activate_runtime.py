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
