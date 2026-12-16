# SPDX-License-Identifier: Apache-2.0
"""Source accounting regression tests."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from seal5.source_metrics import code_lines, snapshot_input, yaml_values
from seal5.backends.report.loc.writer import compiler_changes, generate
from seal5.settings import Seal5Settings
from seal5.flow import Seal5Flow


class SourceMetricsTests(unittest.TestCase):
    def test_comment_flags_preserve_line_positions(self):
        for kind, marker in ((".ll", ";"), (".s", "#"), (".py", "#"), (".cpp", "//")):
            for ending in ("", "\n", "\n\n"):
                text = "code\n" + marker + " trailing comment" + ending
                flags = code_lines(text, kind)
                self.assertEqual(len(flags), len(text.splitlines()))
                self.assertEqual(flags, [True] + [False] * (len(text.splitlines()) - 1))
        self.assertEqual(code_lines("// comment\fint x;\n", ".cpp"), [False, False])

    def test_yaml_formatting_and_aliases(self):
        self.assertEqual(yaml_values("a: [1, 2]\nb: {x: 3}\n"), yaml_values("a:\n - 1\n - 2\nb:\n x: 3\n"))
        self.assertEqual(yaml_values("a: &a [1, 2]\nb: *a\n"), 4)
        self.assertEqual(code_lines("# comment\nx: |\n  # data\n", "yaml"), [False, True, True])
        with self.assertRaises(ValueError):
            yaml_values("a: &a [*a]")

    def test_snapshot_collisions_revisions_and_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("a", "b"):
                (root / name).mkdir()
                path = root / name / "config.yml"
                path.write_text("x: 1\n")
                snapshot_input(root / "inputs", path, "yaml")
                snapshot_input(root / "inputs", path, "yaml")
            (root / "base.core_desc").write_text("// base\n")
            (root / "main.core_desc").write_text('import "base.core_desc"\n')
            snapshot_input(root / "inputs", root / "main.core_desc", "coredsl")
            sources = json.loads((root / "inputs/source_manifest.json").read_text())["sources"]
            self.assertEqual(len(sources), 4)
            self.assertEqual(len({x["snapshot"] for x in sources}), 4)
            self.assertEqual(sources[-1]["role"], "imported")

    def test_compiler_delta_multiline_comments_and_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args):
                return subprocess.check_output(["git", "-C", tmp, *args], stderr=subprocess.DEVNULL)

            git("init")
            (root / "a.cpp").write_text("/*\nold comment\n*/\nint x;\n")
            git("add", ".")
            git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "base")
            (root / "a.cpp").write_text("/*\nnew comment\n*/\nint y;\n")
            (root / "test").mkdir()
            (root / "test/a.ll").write_text("; RUN: tool\ndefine void @f() {\n ret void\n}\n; trailing comment\n")
            git("add", ".")
            _, rows = compiler_changes(root, "HEAD")
            self.assertEqual(rows[0]["added_loc"], 1)
            self.assertEqual(rows[0]["removed_loc"], 1)
            self.assertEqual(rows[1]["group"], "tests")
            self.assertEqual(rows[1]["added_nonblank"], 5)
            self.assertEqual(rows[1]["added_loc"], 3)
            git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "with comments")
            (root / "test/a.ll").unlink()
            _, deleted = compiler_changes(root, "HEAD")
            self.assertEqual(deleted[0]["removed_loc"], 3)

    def test_effective_exports_and_legacy_missing_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = Seal5Settings.from_dict({"directory": tmp, "meta_dir": str(root / ".seal5")})
            (root / ".seal5").mkdir()
            settings.save()
            report = generate(settings.settings_file, root / "reports/loc.md")
            self.assertEqual(len(report["warnings"]), 2)
            self.assertTrue((root / "reports/effective-config/all.yml").is_file())
            self.assertTrue((root / "reports/effective-config/llvm.yml").is_file())
            self.assertEqual(report["sources"], [])

    def test_load_yaml_retains_original_and_report_counts_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata = root / ".seal5"
            metadata.mkdir()
            source = root / "input.yml"
            original = "# original formatting\nname: example\n"
            source.write_text(original)
            flow = Seal5Flow.__new__(Seal5Flow)
            flow.settings = Seal5Settings.from_dict({"directory": tmp, "meta_dir": str(metadata)})
            flow.load_cfg(source)
            flow.load_cfg(source)
            report = generate(flow.settings.settings_file, root / "reports/loc.md")
            self.assertEqual(len(report["sources"]), 1)
            row = report["sources"][0]
            self.assertEqual(row["loc"], 1)
            self.assertEqual(row["scalar_values"], 1)
            self.assertEqual((metadata / "inputs" / row["snapshot"]).read_text(), original)
