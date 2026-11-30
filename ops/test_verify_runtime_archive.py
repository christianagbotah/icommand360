import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("archive_guard",Path(__file__).with_name("verify-runtime-archive.py"))
guard=importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
SHA="a"*40

class ArchiveGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.bundle=self.root/"runtime.tar.gz"
        self.manifest={"schema_version":1,"application":"icommand360","source_sha":SHA,
            "frontend_entry":"frontend/server.js","backend_entry":"backend/config/wsgi.py",
            "backend_python":"3.11","python_dependencies":"python-deps","deployment":"github-built-runtime"}

    def archive(self,extra=(),missing=None):
        files={n:b"synthetic" for n in guard.REQUIRED}
        files["manifest.json"]=json.dumps(self.manifest).encode()
        files.pop(missing,None)
        dirs={str(parent) for n in files for parent in Path(n).parents if str(parent)!="."}
        with tarfile.open(self.bundle,"w:gz") as out:
            for name in sorted(dirs):
                m=tarfile.TarInfo(name);m.type=tarfile.DIRTYPE;m.mode=0o755;out.addfile(m)
            for name,data in sorted(files.items()):
                m=tarfile.TarInfo(name);m.size=len(data);out.addfile(m,io.BytesIO(data))
            for name,kind,value in extra:
                m=tarfile.TarInfo(name);m.type=kind
                if kind==tarfile.REGTYPE:m.size=len(value);out.addfile(m,io.BytesIO(value))
                else:
                    if kind==tarfile.SYMTYPE:m.linkname=value
                    out.addfile(m)
        return hashlib.sha256(self.bundle.read_bytes()).hexdigest()

    def test_valid_relative_links_and_identical_tree(self):
        checksum=self.archive([("frontend/node_modules",tarfile.DIRTYPE,""),
            ("frontend/node_modules/next",tarfile.SYMTYPE,"../server.js")])
        self.assertGreater(guard.verify(self.bundle,SHA,checksum),len(guard.REQUIRED))
        payload=self.root/"payload";payload.mkdir()
        with tarfile.open(self.bundle) as a:a.extractall(payload,filter="data")
        guard.verify(self.bundle,SHA,checksum,payload)
        (payload/".github-verified").write_text("synthetic")
        guard.verify(self.bundle,SHA,checksum,payload)
        (payload/"frontend/server.js").write_bytes(b"tampered!")
        with self.assertRaisesRegex(ValueError,"content mismatch"):guard.verify(self.bundle,SHA,checksum,payload)

    def test_refuses_unknown_or_missing_local_entry(self):
        checksum=self.archive();payload=self.root/"payload";payload.mkdir()
        with tarfile.open(self.bundle) as a:a.extractall(payload,filter="data")
        extra=payload/"unknown";extra.write_text("unexpected")
        with self.assertRaisesRegex(ValueError,"Unexpected extracted entry"):guard.verify(self.bundle,SHA,checksum,payload)
        extra.unlink();(payload/"frontend/server.js").unlink()
        with self.assertRaisesRegex(ValueError,"incomplete"):guard.verify(self.bundle,SHA,checksum,payload)

    def test_refuses_path_escape_symlink_parent_duplicate_and_hardlink(self):
        for extra in [
            [("../outside",tarfile.REGTYPE,b"x")],
            [("frontend/escape",tarfile.SYMTYPE,"../../outside")],
            [("frontend/alias",tarfile.SYMTYPE,"server.js"),("frontend/alias/child",tarfile.REGTYPE,b"x")],
            [("frontend/server.js",tarfile.REGTYPE,b"duplicate")],
            [("frontend/other",tarfile.LNKTYPE,"")],
            [("frontend/bad",tarfile.SYMTYPE,"missing")],
            [("frontend/a",tarfile.SYMTYPE,"b"),("frontend/b",tarfile.SYMTYPE,"a")],
            [("frontend/alias",tarfile.SYMTYPE,"../backend"),("frontend/escape",tarfile.SYMTYPE,"alias/../../manifest.json")],
            [(".github-verified",tarfile.REGTYPE,b"forged")],
        ]:
            with self.subTest(extra=extra):
                checksum=self.archive(extra)
                with self.assertRaises(ValueError):guard.verify(self.bundle,SHA,checksum)

    def test_privileged_mode_rejected(self):
        checksum=self.archive()
        with tarfile.open(self.bundle) as source:
            members=[(m,source.extractfile(m).read() if m.isfile() else None) for m in source]
        with tarfile.open(self.bundle,"w:gz") as out:
            for m,data in members:
                if m.name=="frontend/server.js":m.mode=0o4755
                out.addfile(m,io.BytesIO(data) if data is not None else None)
        checksum=hashlib.sha256(self.bundle.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError,"privileged"):guard.verify(self.bundle,SHA,checksum)

    def test_extracted_privileged_modes_rejected(self):
        checksum=self.archive();payload=self.root/"payload";payload.mkdir()
        with tarfile.open(self.bundle) as a:a.extractall(payload,filter="data")
        for path in (payload,payload/"frontend",payload/"frontend/server.js"):
            with self.subTest(path=path):
                original=path.stat().st_mode & 0o777
                try:
                    path.chmod(original|0o4000)
                    with self.assertRaisesRegex(ValueError,"privileged extracted"):
                        guard.verify(self.bundle,SHA,checksum,payload)
                finally:path.chmod(original)

    def test_extracted_hardlinks_rejected_including_markers(self):
        checksum=self.archive();payload=self.root/"payload";payload.mkdir()
        with tarfile.open(self.bundle) as a:a.extractall(payload,filter="data")
        marker=payload/".github-verified";marker.write_text("synthetic")
        outside=self.root/"external-link"
        for target in (payload/"frontend/server.js",marker):
            with self.subTest(target=target):
                os.link(target,outside)
                try:
                    with self.assertRaisesRegex(ValueError,"extracted hardlink"):
                        guard.verify(self.bundle,SHA,checksum,payload)
                finally:outside.unlink()
        guard.verify(self.bundle,SHA,checksum,payload)

    def test_directory_scan_error_is_not_ignored(self):
        checksum=self.archive();payload=self.root/"payload";payload.mkdir()
        def failed_walk(*args,**kwargs):
            kwargs["onerror"](PermissionError("synthetic directory read failure"))
            return iter(())
        with patch.object(guard.os,"walk",side_effect=failed_walk):
            with self.assertRaisesRegex(PermissionError,"directory read failure"):
                guard.verify(self.bundle,SHA,checksum,payload)

    def test_manifest_digest_and_full_runtime_required(self):
        checksum=self.archive()
        with self.assertRaisesRegex(ValueError,"SHA-256"):guard.verify(self.bundle,SHA,"0"*64)
        with self.assertRaisesRegex(ValueError,"manifest"):guard.verify(self.bundle,"b"*40,checksum)
        checksum=self.archive(missing="python-deps/django/__init__.py")
        with self.assertRaisesRegex(ValueError,"Incomplete"):guard.verify(self.bundle,SHA,checksum)

if __name__=="__main__":unittest.main()
