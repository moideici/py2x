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
from py2x.migrate import MigrationUnsupported, main as migrate_main, migrate_cpp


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
            (root / "sleep.cpp").write_text(
                "#include <windows.h>\nvoid f() {\n    Sleep(1);\n}\n", encoding="utf-8"
            )
            (root / "process.cpp").write_text(
                "auto pid = GetCurrentProcessId();\n", encoding="utf-8"
            )
            findings = audit(root)
        pairs = {(finding.path, finding.line, finding.category) for finding in findings}
        self.assertIn(("app.csproj", 1, "Windows-only .NET target or dependency"), pairs)
        self.assertIn(("native.cpp", 1, "Windows C/C++ header or API"), pairs)
        self.assertIn(("native.cpp", 2, "Windows C/C++ header or API"), pairs)
        self.assertIn(
            "Win32 sleep (migration rule available)",
            {finding.category for finding in findings},
        )
        self.assertIn(
            "Win32 process id (migration rule available)",
            {finding.category for finding in findings},
        )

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
            (root / "source.kt").write_text('val process = ProcessBuilder("cmd.exe")\n', encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = audit_main([str(root), "--format", "json"])
        self.assertEqual(0, result)
        report = json.loads(output.getvalue())
        self.assertFalse(report["complete_analysis"])
        self.assertEqual("Windows shell command", report["findings"][0]["category"])
        self.assertEqual(1, report["summary"]["finding_count"])
        self.assertEqual(1, report["summary"]["files_with_findings"])
        self.assertEqual({"Windows shell command": 1}, report["summary"]["by_category"])

    def test_shell_rule_ignores_platform_names_and_extension_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "policy.cs").write_text(
                'var keys = new[] { "cmd", "powershell", ".exe", ".cmd", ".ps1" };\n',
                encoding="utf-8",
            )
            self.assertEqual([], audit(root))

    def test_shell_rule_detects_process_launches_across_languages(self):
        cases = {
            "launch.cs": 'System.Diagnostics.Process.Start("cmd.exe");\n',
            "launch.kt": 'val p = ProcessBuilder("powershell.exe")\n',
            "launch.cpp": 'system("reg.exe add HKCU\\\\Software");\n',
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, source in cases.items():
                (root / name).write_text(source, encoding="utf-8")
            findings = audit(root)
        self.assertEqual(3, len(findings))
        self.assertEqual({"Windows shell command"}, {item.category for item in findings})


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


class TestNativeApiMigration(unittest.TestCase):
    def test_win32_sleep_literal_is_rewritten_and_windows_header_removed(self):
        source = (
            "#include <windows.h>\n#include <iostream>\n"
            "int main() {\n    Sleep(250); // wait\n}\n"
        )
        result = migrate_cpp(source)
        self.assertIn("#include <chrono>\n#include <thread>\n", result.output)
        self.assertNotIn("windows.h", result.output)
        self.assertIn("std::this_thread::sleep_for(std::chrono::milliseconds(250)); // wait", result.output)
        self.assertEqual(("win32-sleep-to-cpp20",), result.rules)
        self.assertEqual(source, result.source)

    def test_variable_argument_is_refused_without_partial_output(self):
        source = "#include <windows.h>\nvoid wait(DWORD duration) {\n    Sleep(duration);\n}\n"
        with self.assertRaisesRegex(MigrationUnsupported, "littéral décimal"):
            migrate_cpp(source)

    def test_zero_yields_and_values_outside_dword_are_refused(self):
        result = migrate_cpp("#include <windows.h>\nvoid f() {\n    Sleep(0);\n}\n")
        self.assertIn("std::this_thread::yield();", result.output)
        source = "#include <windows.h>\nvoid f() {\n    Sleep(4294967296);\n}\n"
        with self.assertRaisesRegex(MigrationUnsupported, "dépasse le DWORD"):
            migrate_cpp(source)
        for value in ("INFINITE", "4294967295"):
            with self.subTest(value=value):
                source = f"#include <windows.h>\nvoid f() {{\n    Sleep({value});\n}}\n"
                result = migrate_cpp(source)
                self.assertIn("py2x_sleep_forever();", result.output)
                self.assertIn("wake.wait(lock, [] { return false; });", result.output)

    def test_leading_zero_and_negative_literals_are_refused(self):
        for value in ("01", "-1"):
            with self.subTest(value=value):
                source = f"#include <windows.h>\nvoid f() {{\n    Sleep({value});\n}}\n"
                with self.assertRaises(MigrationUnsupported):
                    migrate_cpp(source)

    def test_other_win32_symbols_are_refused(self):
        source = "#include <windows.h>\nvoid f() {\n    Sleep(10);\n    CloseHandle(handle);\n}\n"
        with self.assertRaisesRegex(MigrationUnsupported, "d'autres symboles Win32"):
            migrate_cpp(source)

    def test_current_process_id_assignment_maps_to_linux_getpid(self):
        source = (
            "#include <windows.h>\n#include <iostream>\n"
            "int main() {\n    auto pid = GetCurrentProcessId();\n    std::cout << (pid > 0);\n}\n"
        )
        result = migrate_cpp(source)
        self.assertIn("#include <cstdint>\n#include <unistd.h>\n", result.output)
        self.assertNotIn("windows.h", result.output)
        self.assertIn("auto pid = static_cast<std::uint32_t>(::getpid());", result.output)
        self.assertEqual(("win32-current-process-id-to-getpid",), result.rules)
        typed = migrate_cpp(
            "#include <windows.h>\nvoid f() {\n    std::uint32_t pid = GetCurrentProcessId();\n}\n"
        )
        self.assertIn("std::uint32_t pid = static_cast<std::uint32_t>(::getpid());", typed.output)

    def test_current_process_id_in_arbitrary_expression_is_refused(self):
        source = "#include <windows.h>\nvoid f() {\n    std::cout << GetCurrentProcessId();\n}\n"
        with self.assertRaisesRegex(MigrationUnsupported, "initialiser seul une variable"):
            migrate_cpp(source)

    def test_crlf_source_keeps_windows_line_endings(self):
        source = "#include <Windows.h>\r\nint main() {\r\n    Sleep(1);\r\n}\r\n"
        output = migrate_cpp(source).output
        self.assertIn("#include <chrono>\r\n#include <thread>\r\n", output)
        self.assertIn("sleep_for(std::chrono::milliseconds(1));\r\n", output)
        self.assertNotIn("\n", output.replace("\r\n", ""))

    def test_cli_writes_output_without_modifying_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "app.cpp"
            output_path = root / "app-linux.cpp"
            original = "#include <windows.h>\nint main() {\n    Sleep(1);\n}\n"
            source.write_text(original, encoding="utf-8")
            result = migrate_main([str(source), "--to", "linux", "-o", str(output_path)])
            self.assertEqual(0, result)
            self.assertEqual(original, source.read_text(encoding="utf-8"))
            self.assertIn("sleep_for", output_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
