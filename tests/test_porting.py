import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from py2x.audit import audit, main as audit_main
from py2x.deps import dependency_report, main as deps_main


class TestPortAudit(unittest.TestCase):
    def test_reports_windows_references_with_relative_path_and_line(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "app.csproj").write_text(
                '<PropertyGroup><TargetFramework>net9.0-windows</TargetFramework></PropertyGroup>\n',
                encoding="utf-8",
            )
            (root / "native.cpp").write_text(
                '#include <windows.h>\nint main() { return GetLastError(); }\n',
                encoding="utf-8",
            )
            findings = audit(root)
        pairs = {(finding.path, finding.line, finding.category) for finding in findings}
        self.assertIn(("app.csproj", 1, "Windows-only .NET target or dependency"), pairs)
        self.assertIn(("native.cpp", 1, "Windows C/C++ header or API"), pairs)
        self.assertIn(("native.cpp", 2, "Windows C/C++ header or API"), pairs)

    def test_skips_build_directories(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "build").mkdir()
            (root / "build" / "generated.cpp").write_text(
                '#include <windows.h>\n', encoding="utf-8"
            )
            self.assertEqual([], audit(root))

    def test_json_output_is_machine_readable_and_does_not_fail_on_findings(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "source.kt").write_text('val shell = "cmd.exe"\n', encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = audit_main([str(root), "--format", "json"])
        self.assertEqual(0, result)
        report = json.loads(output.getvalue())
        self.assertFalse(report["complete_analysis"])
        self.assertEqual("Windows shell command", report["findings"][0]["category"])


class TestLinuxDependencies(unittest.TestCase):
    def test_supported_cpp_manifest_has_toolchain_and_no_third_party_packages(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "simple.py"
            source.write_text("def main() -> None:\n    print('ok')\n", encoding="utf-8")
            report = dependency_report(source, "cpp")
        self.assertEqual("linux", report["platform"])
        self.assertTrue(report["translatable_by_current_py2x"])
        self.assertEqual(["g++"], report["build_tools"])
        self.assertEqual([], report["generated_third_party_dependencies"])
        self.assertEqual(["gcc"], report["system_packages"])
        self.assertEqual(["pacman", "-S", "--needed", "gcc"], report["install_command"])

    def test_kotlin_arch_packages_include_compiler_and_jdk(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "simple.py"
            source.write_text("def main() -> None:\n    print('ok')\n", encoding="utf-8")
            report = dependency_report(source, "kotlin")
        self.assertEqual(["jdk-openjdk", "kotlin"], report["system_packages"])
        self.assertEqual("pacman", report["package_manager"])

    def test_unsupported_import_is_reported_without_claiming_resolved_dependencies(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "needs_package.py"
            source.write_text("import requests\n", encoding="utf-8")
            report = dependency_report(source, "kotlin")
        self.assertFalse(report["translatable_by_current_py2x"])
        self.assertEqual(["requests"], report["source_imports"])
        self.assertIsNone(report["generated_third_party_dependencies"])
        self.assertIn("requests", report["diagnostic"])

    def test_cli_json_report_and_failure_code(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "needs_package.py"
            source.write_text("import requests\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = deps_main([str(source), "--to", "kotlin", "--distro", "arch", "--format", "json"])
        self.assertEqual(1, result)
        self.assertFalse(json.loads(output.getvalue())["translatable_by_current_py2x"])


if __name__ == "__main__":
    unittest.main()
