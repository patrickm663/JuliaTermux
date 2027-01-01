"""Synthetic compatibility cases plus an optional local reference check."""
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apply_luxlib import prepare, UUID, EXPR

CACHE = Path.home()/".julia/packages/LuxLib/vmPln"
DEV = Path.home()/".julia/dev/LuxLib"


class Compatibility(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.source = self.home/"cache"
        self.dest = self.home/"patched"
        self.file = self.source/"src/new/location.jl"
        self.file.parent.mkdir(parents=True)
        (self.source/"src/LuxLib.jl").write_text("module LuxLib\nend\n")
        self.file.write_text(f"const CPU_MODEL = {EXPR}\n")
        self.project = self.source/"Project.toml"
        self.project.write_text(f'name="LuxLib"\nuuid="{UUID}"\nversion="9.8.7"\n')

    def test_future_version(self):
        probe = '  const CPU_MODEL=lowercase( string(first(Sys.cpu_info( )).model) ) # moved\n'
        self.file.write_text(probe)
        with self.project.open("a") as f:
            f.write('[sources]\nLuxCore={path="../LuxCore"}\nOther={path="vendor"}\n'
                    'MLDataDevices={url="https://example.org/pkg"}\n[deps]\n')
        with patch.object(Path, "home", return_value=self.home):
            prepare(self.source, versioned=True)
        copy = self.home/".julia/dev/LuxLib-9.8.7"
        result = (copy/"src/new/location.jl").read_text()
        self.assertIn('"unknown"', result)
        self.assertIn('# moved', result)
        self.assertEqual(self.file.read_text(), probe)
        meta = tomllib.loads((copy/"Project.toml").read_text())
        self.assertEqual(set(meta["sources"]), {"Other", "MLDataDevices"})
        prepare(copy, self.dest)
        self.assertEqual((self.dest/"src/new/location.jl").read_text(), result)

    def test_probe_removed(self):
        self.file.write_text("const CPU_MODEL = Sys.CPU_NAME\n")
        prepare(self.source, self.dest)
        self.assertEqual((self.dest/"src/new/location.jl").read_bytes(), self.file.read_bytes())
        with self.assertRaises(ValueError):
            prepare(self.source, self.dest)

    def test_unknown_and_duplicate(self):
        for code in ["models = Sys.cpu_info()\n", self.file.read_text()*2]:
            self.file.write_text(code)
            with self.assertRaises(ValueError):
                prepare(self.source, self.dest)
            self.assertFalse(self.dest.exists())

    def test_wrong_identity(self):
        self.project.write_text(self.project.read_text().replace(UUID,"wrong"))
        with self.assertRaises(ValueError):
            prepare(self.source, self.dest)

    @unittest.skipUnless(CACHE.exists() and DEV.exists(), "local 1.16.0 copies unavailable")
    def test_phone_reference(self):
        prepare(CACHE, self.dest)
        subprocess.run(["diff", "-qr", self.dest, DEV], check=True)
        prepare(self.dest, self.home/"again")
        subprocess.run(["diff", "-qr", self.dest, self.home/"again"], check=True)
