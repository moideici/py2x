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
    r"^(?P<indent>[ \t]*)Sleep[ \t]*\([ \t]*(?P<ms>0|[1-9][0-9]*)[ \t]*\)[ \t]*;"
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
    """Port the standalone Win32 Sleep(milliseconds) idiom to standard C++20.

    This rule intentionally accepts only decimal literal arguments on their own
    statement. Expressions, aliases, and other Win32 APIs need semantic analysis.
    """
    includes = list(_WINDOWS_INCLUDE.finditer(source))
    if len(includes) != 1:
        raise MigrationUnsupported("attend exactement un #include <windows.h> associé à Sleep")
    calls = list(_SLEEP_CALL.finditer(source))
    statements = list(_SLEEP_STATEMENT.finditer(source))
    if not calls:
        raise MigrationUnsupported("aucun appel Sleep(milliseconds) à migrer")
    if len(calls) != len(statements):
        raise MigrationUnsupported(
            "Sleep doit être une instruction autonome avec un littéral décimal; expressions et appels imbriqués sont refusés"
        )
    values = [int(match["ms"]) for match in statements]
    if any(value > 0xFFFFFFFF for value in values):
        raise MigrationUnsupported("la valeur décimale dépasse le DWORD 32 bits de Sleep")
    if any(value == 0xFFFFFFFF for value in values):
        raise MigrationUnsupported("Sleep(4294967295) vaut INFINITE sous Windows et ne peut pas devenir une attente finie")
    if _OTHER_WIN32.search(source):
        raise MigrationUnsupported("d'autres symboles Win32 sont présents; aucune réécriture partielle n'a été appliquée")

    def replace(match: re.Match[str]) -> str:
        if match["ms"] == "0":
            return f"{match['indent']}std::this_thread::yield();{match['tail']}{match['eol']}"
        return (f"{match['indent']}std::this_thread::sleep_for("
                f"std::chrono::milliseconds({match['ms']}));{match['tail']}{match['eol']}")

    output = _SLEEP_STATEMENT.sub(replace, source)
    output = _WINDOWS_INCLUDE.sub("", output, count=1)
    newline = "\r\n" if "\r\n" in source else "\n"
    prefix = f"#include <chrono>{newline}#include <thread>{newline}"
    # Keep a leading UTF-8 BOM, if present, before the new preprocessor lines.
    if output.startswith("\ufeff"):
        output = "\ufeff" + prefix + output[1:]
    else:
        output = prefix + output
    return Migration(source, output, ("win32-sleep-to-cpp20",))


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
