"""Synthetic-only worktree retention guard regressions."""
import importlib.util
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location("retain_worktrees",Path(__file__).with_name("retain-worktrees.py"))
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
class WorktreeRetentionTests(unittest.TestCase):
    def test_nul_records_preserve_locked_and_detached(self):
        raw=(b"worktree /canonical\0HEAD "+b"a"*40+b"\0branch refs/heads/main\0\0"
            b"worktree /other\0HEAD "+b"b"*40+b"\0detached\0locked operator hold\0\0")
        rows=r.parse_worktrees(raw)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1]["locked"],"operator hold")
        with self.assertRaises(ValueError):r.parse_worktrees(b"worktree /a\0HEAD a\0HEAD b\0\0")
    def test_path_scope_and_age_and_hardlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);allowed=root/"allowed";allowed.mkdir();p=allowed/"tree";p.mkdir()
            f=p/"source.py";f.write_text("pass\n");old=time.time()-16*86400
            for entry in (f,p):os.utime(entry,(old,old))
            with patch.object(r,"ALLOWED",(allowed,)),patch.object(r,"PROJECT",root/"canonical"):
                self.assertTrue(r.eligible_path(p))
                self.assertFalse(r.eligible_path(root))
                r.scan_tree(p,time.time()-r.MIN_AGE)
                os.link(f,p/"shared.py")
                os.utime(p,(old,old))
                with self.assertRaises(ValueError):r.scan_tree(p,time.time()-r.MIN_AGE)
                (p/"shared.py").unlink()
                os.utime(p,(old,old))
                os.utime(f,None)
                with self.assertRaises(ValueError):r.scan_tree(p,time.time()-r.MIN_AGE)
    def test_dirty_and_ignored_content_refused(self):
        for status in (b" M source.py\0",b"?? data\0",b"!! .env\0"):
            with patch.object(r,"git",return_value=status):
                with self.assertRaises(ValueError):r.clean(Path("/synthetic"))
        with patch.object(r,"git",side_effect=[b"",b"160000 sha 0\tmodule\0"]):
            with self.assertRaises(ValueError):r.clean(Path("/synthetic"))
    def test_exact_remote_commit_required(self):
        with patch.dict(r.RET,{"gh":lambda p:{"status":"ahead","behind_by":0}}):
            self.assertTrue(r.remote_recoverable("a"*40,""))
        with patch.dict(r.RET,{"gh":lambda p:{"status":"diverged","behind_by":2}}):
            self.assertFalse(r.remote_recoverable("a"*40,""))
        with patch.dict(r.RET,{"gh":lambda p:{"status":"diverged","behind_by":2} if p.startswith("compare/") else {"object":{"type":"commit","sha":"a"*40}}}):
            self.assertTrue(r.remote_recoverable("a"*40,"refs/heads/preserved"))
    def test_normal_remove_and_stale_metadata_review(self):
        source=Path(__file__).with_name("retain-worktrees.py").read_text()
        self.assertIn('git(PROJECT,"worktree","remove","--",str(path))',source)
        self.assertNotIn('"--force"',source)
        self.assertIn('STALE_METADATA_REQUIRES_REVIEW',source)
        self.assertIn('MAX_REMOVE=3',source)
if __name__=="__main__":unittest.main()
