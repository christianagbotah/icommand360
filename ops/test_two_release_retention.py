"""Synthetic retention tests. Never operate on a real VPS path."""
import contextlib, importlib.util, io, json, shutil, stat, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
SPEC=importlib.util.spec_from_file_location("runtime_retention",Path(__file__).with_name("retain-runtime.py"))
r=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(r)

class RuntimeRetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.releases=self.root/"releases"
        self.releases.mkdir()
        self.current,self.rollback,self.old,self.busy,self.corrupt=[self.releases/(x*40) for x in "abcde"]
        for p in (self.current,self.rollback,self.old,self.busy,self.corrupt):p.mkdir()
        (self.root/"current").symlink_to(self.current)
        (self.root/"rollback").symlink_to(self.rollback)
        for name,val in (("RUNTIME",self.root),("RELEASES",self.releases)):
            p=patch.object(r,name,val);p.start();self.addCleanup(p.stop)
    def test_pointer_is_confined(self):
        self.assertEqual(r.pointer("current"),self.current)
        self.assertFalse(r.within(str(self.current)+"-lookalike",self.current))
        (self.root/"current").unlink()
        (self.root/"current").symlink_to(self.root)
        with self.assertRaises(ValueError):r.pointer("current")
    def test_asset_requires_matching_manifest_tag_and_digests(self):
        (self.old/"manifest.json").write_text(json.dumps({"application":"icommand360","source_sha":self.old.name,"python_dependencies":"python-deps"}))
        (self.old/".github-verified").write_text("icommand360-v1.2.3")
        name="icommand360-runtime-"+self.old.name+".tar.gz"
        receipt={"name":"SHA256SUMS","state":"uploaded","size":134,"digest":"sha256:"+"2"*64}
        bundle={"name":name,"state":"uploaded","size":4096,"digest":"sha256:"+"1"*64}
        records=[{"object":{"type":"commit","sha":self.old.name}},{"draft":False,"prerelease":False,"assets":[bundle,receipt]}]
        with patch.object(r,"gh",side_effect=records):
            self.assertEqual(r.asset(self.old)[1],name)
        with patch.object(r,"gh",return_value={"object":{"type":"commit","sha":"f"*40}}):
            with self.assertRaises(ValueError):r.asset(self.old)
        (self.old/".migration-stage-only").write_text("icommand360-v9.0.0")
        with self.assertRaises(ValueError):r.asset(self.old)
    def invoke(self,apply=False,fail_health=False):
        def verify(path,*args):
            if path==self.corrupt:raise ValueError("synthetic archive mismatch")
            return "icommand360-v1.2.3"
        def shell(*args,**kwargs):
            if args[0]=="du":return "1024 "+args[-1]
            if args[0]=="rm":
                target=Path(args[-1]);self.assertEqual(target,self.old)
                self.assertEqual(args[1:4],("-rf","--one-file-system","--"))
                shutil.rmtree(target);return ""
            self.fail("Unexpected command "+str(args))
        health=patch.object(r,"health",side_effect=[None,None,ValueError("health failed")] if fail_health else None)
        with contextlib.ExitStack() as s:
            s.enter_context(health)
            for name,val in (("schema",lambda p:None),("verify",verify),("linked",lambda paths:{self.busy}&set(paths)),
                    ("configured",lambda p:False),("process_refs",lambda p:False),("mounted",lambda p:False),
                    ("disk",lambda:{"used":10000,"available":10000}),("run",shell)):
                s.enter_context(patch.object(r,name,side_effect=val))
            s.enter_context(patch.object(r.os,"geteuid",return_value=0))
            s.enter_context(patch.object(r.os,"open",return_value=91))
            s.enter_context(patch.object(r.os,"fstat",return_value=type("Stat",(),{"st_mode":stat.S_IFREG})()))
            s.enter_context(patch.object(r.fcntl,"flock"))
            s.enter_context(patch.object(sys,"argv",["retain-runtime.py"]+(["--apply"] if apply else [])))
            s.enter_context(contextlib.redirect_stdout(io.StringIO()))
            r.main()
    def test_dry_run_and_apply_preserve_protected_referenced_and_corrupt(self):
        self.invoke()
        self.assertTrue(self.old.exists())
        # Mocking os.open globally also affects shutil.rmtree; in the test fake
        # removal only removes the already-empty temporary directory.
        with patch.object(shutil,"rmtree",side_effect=lambda target:Path(target).rmdir()):
            self.invoke(apply=True)
        self.assertFalse(self.old.exists())
        for p in (self.current,self.rollback,self.busy,self.corrupt):self.assertTrue(p.exists())
    def test_health_failure_after_removal_aborts(self):
        with patch.object(shutil,"rmtree",side_effect=lambda target:Path(target).rmdir()):
            with self.assertRaisesRegex(ValueError,"health failed"):self.invoke(apply=True,fail_health=True)
        for p in (self.current,self.rollback,self.busy,self.corrupt):self.assertTrue(p.exists())
    def test_deployment_hook_after_activation_and_lock_release(self):
        source=Path(__file__).with_name("deploy-github-runtime.sh").read_text()
        start=source.rindex('python3 "$SCRIPT_DIR/activate-runtime.py" "$sha"')
        tail=source[start:]
        self.assertLess(tail.index("cleanup"),tail.index("flock -u 9"))
        self.assertLess(tail.index("flock -u 8"),tail.index("systemctl start --no-block icommand360-release-prune.service"))
        unit=Path(__file__).with_name("icommand360-release-prune.service").read_text()
        self.assertIn("/usr/local/libexec/icommand360/retain-runtime.py --apply",unit)
        self.assertIn("SuccessExitStatus=75",unit)
if __name__=="__main__":unittest.main()
