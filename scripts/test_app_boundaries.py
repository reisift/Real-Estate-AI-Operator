"""Offline app contract smoke test. Requires the app requirements, not the beginner install."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
APPS = BASE / "SiftStack" / "apps"


class Standalone(unittest.TestCase):
    def run_copy(self, source, suite):
        # Copy only code, fixtures and built web assets. Never copy settings or queue data.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "app"
            shutil.copytree(source, root, ignore=shutil.ignore_patterns(
                ".env*", "__pycache__", ".venv", "server-data", "node_modules", "output", ".git", "*.log"))
            env = {k: v for k, v in os.environ.items()
                   if k.upper() in {"SYSTEMROOT", "PATH", "TEMP", "TMP", "WINDIR", "HOME", "USERPROFILE"}}
            env["PYTHON_DOTENV_DISABLED"] = "1"
            result = subprocess.run([sys.executable, "-B", "-m", "unittest", *suite],
                                    cwd=root, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_web_copies(self):
        subprocess.run([sys.executable, "-B", str(BASE / "scripts" / "sync_app_web.py")], check=True)

    def test_backends(self):
        for name in ["SiftSMS", "SiftEmail", "SiftDeep"]:
            with self.subTest(name=name):
                self.run_copy(APPS / name, ["test_api", "test_record_filters"])

    def test_county(self):
        self.run_copy(APPS / "SiftFTM", ["test_new_county"])

    def test_template(self):
        self.run_copy(BASE / "templates" / "app", ["test_api"])
        self.run_copy(BASE / "templates" / "app", ["discover", "-s", "tests"])

    def test_app_imports(self):
        import ast
        forbidden = {"SiftStack", "skills", "Skills", "sms_agent", "app"}
        forbidden.update(p.name for p in APPS.iterdir() if p.is_dir())
        for app in APPS.iterdir():
            if not app.is_dir():
                continue
            for file in app.rglob("*.py"):
                if set(file.parts) & {"node_modules", ".venv", "output", "server-data", "dist"}:
                    continue
                tree = ast.parse(file.read_text(encoding="utf-8-sig"), filename=str(file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        names = [a.name for a in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        names = [node.module or ""]
                    else:
                        continue
                    for name in names:
                        self.assertNotIn(name.split(".")[0], forbidden, f"{file} imports {name}")


if __name__ == "__main__":
    unittest.main()
