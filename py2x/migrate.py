"""Conservative source-to-source Linux migrations for native OS APIs."""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path


class MigrationUnsupported(ValueError):
    """The source uses a pattern for which py2x has no semantics-preserving rule."""


@dataclass(frozen=True)
class Migration:
    source: str
    output: str
    rules: tuple[str, ...]


_WINDOWS_INCLUDE = re.compile(
    r"^[ \t]*#[ \t]*include[ \t]*[<\"]windows\.h[>\"][ \t]*(?:\r?\n|$)",
    re.MULTILINE | re.IGNORECASE,
)
_SLEEP_CALL = re.compile(r"\bSleep\s*\(")
_SLEEP_STATEMENT = re.compile(
    r"^(?P<indent>[ \t]*)Sleep[ \t]*\([ \t]*(?P<ms>INFINITE|0|[1-9][0-9]*)[ \t]*\)[ \t]*;"
    r"(?P<tail>[ \t]*(?://[^\r\n]*)?)(?P<eol>\r?)$",
    re.MULTILINE,
)
_CURRENT_PID_CALL = re.compile(r"\bGetCurrentProcessId[ \t]*\(")
_CURRENT_PID_STATEMENT = re.compile(
    r"^(?P<indent>[ \t]*)(?P<decl>(?:(?:const[ \t]+)?(?:auto|std::uint32_t)"
    r"[ \t]+[A-Za-z_][A-Za-z0-9_]*[ \t]*=[ \t]*))"
    r"GetCurrentProcessId[ \t]*\([ \t]*\)[ \t]*;"
    r"(?P<tail>[ \t]*(?://[^\r\n]*)?)(?P<eol>\r?)$",
    re.MULTILINE,
)
_OTHER_WIN32 = re.compile(
    r"\b(?:DWORD|BOOL|BYTE|WORD|HANDLE|HWND|HMODULE|HINSTANCE|HKEY|WPARAM|LPARAM|HRESULT|"
    r"WINAPI|_WIN32|WIN32_LEAN_AND_MEAN|CRITICAL_SECTION|SYSTEMTIME|OVERLAPPED|"
    r"(?:Create|Close|Open|Get|Set|Find|Load|Free|Write|Read|Query|Wait|Reg|MessageBox|"
    r"ShellExecute|PlaySound|CoInitialize|Crypt)[A-Z][A-Za-z0-9_]*)\b"
)


def migrate_cpp(source: str) -> Migration:
    """Port selected Win32 calls to Linux APIs using strict statement forms.

    Supported forms are Sleep(decimal-literal) as a standalone statement and
    assignment of GetCurrentProcessId() to auto/std::uint32_t. Other expressions,
    aliases, and Win32 APIs need semantic analysis and are refused.
    """
    includes = list(_WINDOWS_INCLUDE.finditer(source))
    if len(includes) != 1:
        raise MigrationUnsupported("attend exactement un #include <windows.h> associé à Sleep")
    calls = list(_SLEEP_CALL.finditer(source))
    statements = list(_SLEEP_STATEMENT.finditer(source))
    if len(calls) != len(statements):
        raise MigrationUnsupported(
            "Sleep doit être une instruction autonome avec un littéral décimal; expressions et appels imbriqués sont refusés"
        )
    infinite = any(match["ms"] in {"INFINITE", "4294967295"} for match in statements)
    values = [
        int(match["ms"])
        for match in statements
        if match["ms"] not in {"INFINITE", "4294967295"}
    ]
    if any(value > 0xFFFFFFFF for value in values):
        raise MigrationUnsupported("la valeur décimale dépasse le DWORD 32 bits de Sleep")
    if infinite and re.search(r"\bpy2x_sleep_forever\b", source):
        raise MigrationUnsupported("le nom py2x_sleep_forever est déjà utilisé par le code source")

    pid_calls = list(_CURRENT_PID_CALL.finditer(source))
    pid_statements = list(_CURRENT_PID_STATEMENT.finditer(source))
    if len(pid_calls) != len(pid_statements):
        raise MigrationUnsupported(
            "GetCurrentProcessId() doit initialiser seul une variable auto ou std::uint32_t"
        )
    if not calls and not pid_calls:
        raise MigrationUnsupported("aucune API Win32 prise en charge à migrer")
    without_migrated_pid = _CURRENT_PID_CALL.sub("", source)
    if _OTHER_WIN32.search(without_migrated_pid):
        raise MigrationUnsupported("d'autres symboles Win32 sont présents; aucune réécriture partielle n'a été appliquée")

    def replace(match: re.Match[str]) -> str:
        if match["ms"] in {"INFINITE", "4294967295"}:
            return f"{match['indent']}py2x_sleep_forever();{match['tail']}{match['eol']}"
        if match["ms"] == "0":
            return f"{match['indent']}std::this_thread::yield();{match['tail']}{match['eol']}"
        return (f"{match['indent']}std::this_thread::sleep_for("
                f"std::chrono::milliseconds({match['ms']}));{match['tail']}{match['eol']}")

    def replace_pid(match: re.Match[str]) -> str:
        return (f"{match['indent']}{match['decl']}"
                f"static_cast<std::uint32_t>(::getpid());{match['tail']}{match['eol']}")

    output = _SLEEP_STATEMENT.sub(replace, source)
    output = _CURRENT_PID_STATEMENT.sub(replace_pid, output)
    output = _WINDOWS_INCLUDE.sub("", output, count=1)
    newline = "\r\n" if "\r\n" in source else "\n"
    headers = []
    if calls:
        headers.extend(("#include <chrono>", "#include <thread>"))
    if infinite:
        headers.extend(("#include <condition_variable>", "#include <mutex>"))
    if pid_calls:
        headers.extend(("#include <cstdint>", "#include <unistd.h>"))
    prefix = newline.join(headers) + newline
    # Keep a leading UTF-8 BOM, if present, before the new preprocessor lines.
    if output.startswith("\ufeff"):
        output = "\ufeff" + prefix + output[1:]
    else:
        output = prefix + output
    if infinite:
        bom = "\ufeff" if output.startswith("\ufeff") else ""
        helper = (
            f"static void py2x_sleep_forever() {{{newline}"
            f"    static std::mutex mutex;{newline}"
            f"    static std::condition_variable wake;{newline}"
            f"    std::unique_lock<std::mutex> lock(mutex);{newline}"
            f"    wake.wait(lock, [] {{ return false; }});{newline}"
            f"}}{newline}"
        )
        insert_at = len(bom) + len(prefix)
        output = output[:insert_at] + helper + output[insert_at:]
    rules = []
    if calls:
        rules.append("win32-sleep-to-cpp20")
    if pid_calls:
        rules.append("win32-current-process-id-to-getpid")
    return Migration(source, output, tuple(rules))


def migrate(path: str | Path, target: str) -> Migration:
    path = Path(path)
    if target != "linux":
        raise MigrationUnsupported(f"cible inconnue : {target}")
    if path.suffix.lower() not in {".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx"}:
        raise MigrationUnsupported("cette règle produit du C++20 et accepte les extensions .cc/.cpp/.cxx/.hh/.hpp/.hxx")
    return migrate_cpp(path.read_text(encoding="utf-8-sig"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="py2x migrate",
        description="Applique une règle de portage Linux explicitement prise en charge; n'écrase jamais le fichier source.",
    )
    parser.add_argument("file", help="fichier C/C++ source")
    parser.add_argument("--to", choices=("linux",), required=True, help="plateforme cible")
    parser.add_argument("-o", "--output", help="fichier de sortie (défaut : stdout)")
    args = parser.parse_args(argv)
    try:
        result = migrate(args.file, args.to)
    except (OSError, UnicodeError, MigrationUnsupported) as exc:
        print(f"py2x migrate: {exc}", file=sys.stderr)
        return 2
    if args.output:
        Path(args.output).write_text(result.output, encoding="utf-8")
    else:
        sys.stdout.write(result.output)
    return 0
