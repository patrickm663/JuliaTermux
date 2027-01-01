"""Unit tests for the offline-first Julia project scaffolder."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT = Path(__file__).resolve().with_name("new_project.py")


def _load():
    spec = importlib.util.spec_from_file_location("new_project_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class NewProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()

    def test_scaffold_no_resolve_and_manifest_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            donor = root / "research" / "donor"
            donor.mkdir(parents=True)
            donor_manifest = donor / "Manifest.toml"
            donor_manifest.write_text(
                'manifest_format = "2.0"\n'
                "[[deps.PrecompileTools]]\n"
                'uuid = "aea7be01-6a6a-4083-8856-8a6e6704d82a"\n'
                "[[deps.ForwardDiff]]\n"
                'uuid = "f6369f11-7733-5829-9624-2563aa707210"\n',
                encoding="utf-8",
            )

            match = self.mod.find_matching_manifest(
                root / "research", {"PrecompileTools", "ForwardDiff"}
            )
            self.assertEqual(match, donor_manifest)

            target = root / "my-ode-lab"
            self.mod.scaffold(
                target,
                deps=["ForwardDiff"],
                search_root=root / "research",
                resolve=False,
            )

            meta = tomllib.loads((target / "Project.toml").read_text(encoding="utf-8"))
            self.assertEqual(meta["name"], "MyOdeLab")
            self.assertIn("PrecompileTools", meta["deps"])
            self.assertIn("ForwardDiff", meta["deps"])
            self.assertTrue((target / "Manifest.toml").is_file())
            self.assertIn(
                "@compile_workload",
                (target / "src" / "MyOdeLab.jl").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "@testitem",
                (target / "test" / "smoke_test.jl").read_text(encoding="utf-8"),
            )

            with self.assertRaises(FileExistsError):
                self.mod.scaffold(target, resolve=False)

    def test_unknown_dep_with_no_resolve_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                self.mod.scaffold(
                    Path(tmp) / "proj",
                    deps=["NonExistentCustomPkg"],
                    resolve=False,
                )


if __name__ == "__main__":
    unittest.main()
