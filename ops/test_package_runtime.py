"""Synthetic runtime packaging tests; never read real customer or server data."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("package-runtime.py")
spec = importlib.util.spec_from_file_location("icommand_package_runtime", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RuntimePackagingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "source"
        self.root.mkdir()
        self.output = Path(self.temp.name) / "dist"
        for name, content in {
            "frontend/.next/standalone/server.js": "require('next')",
            "frontend/.next/standalone/node_modules/next/index.js": "module.exports={}",
            "frontend/.next/static/chunks/main.js": "console.log('built')",
            "frontend/.next/cache/throw-away.txt": "generated cache",
            "frontend/node_modules/dev-only.js": "dev module",
            "frontend/.env": "SHOULD_NOT_UPLOAD=example",
            "backend/.env": "SHOULD_NOT_UPLOAD=example",
            "backend/private-evidence/sensitive.txt": "test secret sample",
            "backend/config/wsgi.py": "application=None",
            "backend/operations/views.py": "print('runtime')",
            "backend/operations/tests/test_views.py": "assert True",
            "backend/staticfiles/admin/css/base.css": "body{}",
            "backend/manage.py": "print('entry')",
            "backend/requirements.txt": "Django==5.2",
            "backend/runtime-requirements.lock": "Django==5.2.19",
            "dist/python-deps/django/__init__.py": "VERSION=(5,2,19)",
            "dist/python-deps/gunicorn/__init__.py": "__version__='23.0.0'",

        }.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.email", "ci@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.name", "CI"], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "backend/manage.py"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "test fixture"], check=True)
        self.sha = subprocess.check_output(["git", "-C", str(self.root), "rev-parse", "HEAD"], text=True).strip()

    def test_runtime_has_only_serving_files_and_checksum(self):
        module.build(self.root, self.output, self.sha)
        bundle = self.output / f"icommand360-runtime-{self.sha}.tar.gz"
        self.assertTrue(bundle.is_file())
        checksum = (self.output / "SHA256SUMS").read_text()
        self.assertIn(bundle.name, checksum)
        with tarfile.open(bundle, "r:gz") as tar:
            names = tar.getnames()
            manifest = json.load(tar.extractfile("manifest.json"))
        self.assertEqual(manifest["source_sha"], self.sha)
        self.assertIn("frontend/server.js", names)
        self.assertIn("frontend/node_modules/next/index.js", names)
        self.assertIn("frontend/.next/static/chunks/main.js", names)
        self.assertIn("backend/manage.py", names)
        self.assertIn("python-deps/django/__init__.py",names)
        self.assertIn("python-deps/gunicorn/__init__.py",names)
        self.assertEqual(manifest["backend_python"],"3.11")

        self.assertIn("backend/staticfiles/admin/css/base.css", names)
        self.assertFalse(any("private-evidence" in x or x.endswith(".env") or
                             "/tests/" in x or "/.next/cache/" in x or
                             x.startswith(".git") for x in names), names)
        self.assertFalse(any("dev-only" in x for x in names))

    def test_pnpm_links_remain_links_and_resolve_inside_package(self):
        next_dir = self.root / "frontend/.next/standalone/node_modules/next"
        import shutil
        shutil.rmtree(next_dir)
        store = self.root / "frontend/.next/standalone/node_modules/.pnpm/next@synthetic/node_modules/next"
        store.mkdir(parents=True)
        (store / "index.js").write_text("require('styled-jsx')")
        link = next_dir
        link.symlink_to(".pnpm/next@synthetic/node_modules/next", target_is_directory=True)
        module.build(self.root, self.output, self.sha)
        archive = self.output / f"icommand360-runtime-{self.sha}.tar.gz"
        with tarfile.open(archive, "r:gz") as tar:
            entry = tar.getmember("frontend/node_modules/next")
        self.assertTrue(entry.issym(), "Node must resolve pnpm via its store path")
        self.assertEqual(entry.linkname, ".pnpm/next@synthetic/node_modules/next")

    def test_wrong_sha_rejected(self):
        with self.assertRaisesRegex(ValueError, "does not match checkout"):
            module.build(self.root, self.output, "a" * 40)

    def test_missing_build_artifact_rejected(self):
        (self.root / "frontend/.next/standalone/server.js").unlink()
        with self.assertRaises(FileNotFoundError):
            module.build(self.root, self.output, self.sha)

    def test_rejects_symlink_outside_release_root(self):
        payload = Path(self.temp.name) / "staging"
        payload.mkdir()
        (payload / "outside").symlink_to(Path(self.temp.name), target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "escapes"):
            module.check_tree(payload)

    def test_rejects_private_file_extension(self):
        path = Path(self.temp.name) / "payload"
        path.mkdir()
        (path / "signing.key").write_text("fixture")
        with self.assertRaises(ValueError):
            module.check_tree(path)


if __name__ == "__main__":
    unittest.main()
