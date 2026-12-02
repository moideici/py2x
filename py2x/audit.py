"""Heuristic source audit for Windows-specific dependencies in cross-platform projects."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    category: str
    evidence: str
    linux_direction: str


_RULES = (
    ("Windows UI framework", re.compile(
        r"\b(?:UseWPF|UseWindowsForms)\b|"
        r"\bSystem\.Windows\.(?:Controls|Forms|Interop)\b"),
     "Replace the Windows UI or WebView host with a Linux-capable UI/webview; this needs a UI port."),
    ("Windows registry", re.compile(
        r"\bMicrosoft\.Win32\.Registry\b|\bRegistry\.(?:CurrentUser|LocalMachine)\b"),
     "Move user settings to XDG config/state files; use the desktop Secret Service for credentials."),
    ("Win32 interop", re.compile(
        r"\b(?:DllImport|LibraryImport)\s*\(|"
        r"\b(?:user32|kernel32|advapi32)\.dll\b|"
        r"\b(?:HWND|HANDLE|DWORD|HMODULE|WINAPI)\b|"
        r"\b(?:SetWindowPos|GetModuleHandleW|CreateFileW|RegOpenKeyExW)\s*\("),
     "Replace the operation with a portable library or a Linux-specific adapter; there is no general API-name substitution."),
    ("Windows identity or security", re.compile(
        r"\b(?:WindowsIdentity|WindowsPrincipal|WindowsBuiltInRole)\b|"
        r"\bNamedPipeServerStreamAcl\b"),
     "Use the Linux user/session model and Unix-domain sockets or systemd user services where appropriate."),
    ("Windows-only .NET target or dependency", re.compile(
        r"\bnet\d+(?:\.\d+)?-windows\b|"
        r"\bMicrosoft\.Web\.WebView2\b"),
     "Retarget to a platform-neutral .NET framework and replace Windows-only packages."),
    ("Windows shell command", re.compile(
        r"(?i)(?:\b(?:Process\.Start|ProcessStartInfo|ProcessBuilder)\s*\(\s*|"
        r"\bFileName\s*=\s*|\b(?:system|popen|execlp?|execv[p]?)\s*\(\s*|"
        r"\bStart-Process\b[^\r\n]*\b-FilePath\s+)['\"]?"
        r"(?:cmd|powershell|reg)(?:\.exe)?\b"),
     "Replace shell-specific behavior with a library or an explicit platform adapter; avoid translating commands blindly."),
    ("Windows C/C++ header or API", re.compile(
        r"(?i)#\s*include\s*[<\"]windows\.h[>\"]|"
        r"\b(?:CreateWindowExW|MessageBoxW|ShellExecuteW|"
        r"GetLastError|RegSetValueExW)\s*\("),
     "Replace Win32 calls with a portable library or a Linux backend; UI and system calls need semantic review."),
    ("Win32 sleep (migration rule available)", re.compile(r"\bSleep\s*\(\s*(?:[0-9]+|INFINITE)\s*\)\s*;"),
     "For a standalone C++ Sleep(integer-literal) statement, run `py2x migrate SOURCE.cpp --to linux`; other forms need manual review."),
    ("Win32 process id (migration rule available)", re.compile(r"\bGetCurrentProcessId\s*\("),
     "For a C++ assignment to auto or std::uint32_t, run `py2x migrate SOURCE.cpp --to linux`; other expression forms need manual review."),
)

_SOURCE_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx",
                    ".cs", ".csproj", ".kt", ".kts", ".py", ".cmake", ".xml",
                    ".props", ".targets", ".vcxproj", ".sln"}
_IGNORED_PARTS = {".git", ".venv", "venv", "node_modules", "bin", "obj", "build",
                  "dist", "target", ".gradle", ".idea"}


def audit(root: str | Path) -> list[Finding]:
    """Find likely Windows dependencies; results are signals, not a complete parser."""
    root = Path(root).resolve()
    if not root.exists():
        raise FileNotFoundError(root)
    paths = [root] if root.is_file() else sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in _SOURCE_SUFFIXES
        and not (_IGNORED_PARTS & set(p.parts))
    )
    findings: list[Finding] = []
    for path in paths:
        if path.suffix.lower() not in _SOURCE_SUFFIXES:
            continue
        try:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeError):
            continue
        for line_no, line in enumerate(lines, 1):
            for category, pattern, direction in _RULES:
                match = pattern.search(line)
                if match:
                    findings.append(Finding(
                        path=str(path.relative_to(root)) if root.is_dir() else path.name,
                        line=line_no,
                        category=category,
                        evidence=line.strip()[:240],
                        linux_direction=direction,
                    ))
    return findings


def _markdown(findings: list[Finding], root: Path) -> str:
    title = f"# Linux port audit: {root.name}"
    if not findings:
        return title + "\n\nNo known Windows-specific patterns were found. This is not proof of Linux compatibility.\n"
    counts = Counter(item.category for item in findings)
    summary = [f"- {category}: {count}" for category, count in sorted(counts.items())]
    rows = [title, "", f"Found {len(findings)} likely Windows-specific reference(s) in {len({item.path for item in findings})} file(s). This heuristic scan is not a compiler or a complete API analysis.", "",
            "## Summary", "", *summary, "",
            "| Location | Category | Evidence | Suggested direction |", "|---|---|---|---|"]
    for item in findings:
        location = f"{item.path}:{item.line}"
        values = (location, item.category, item.evidence, item.linux_direction)
        rows.append("| " + " | ".join(v.replace("|", "\\|").replace("\n", " ") for v in values) + " |")
    return "\n".join(rows) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="py2x audit", description="Repère des dépendances Windows probables dans un projet à porter sous Linux.")
    parser.add_argument("path", help="fichier ou dossier de projet")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="format du rapport")
    parser.add_argument("-o", "--output", help="écrit le rapport dans un fichier")
    args = parser.parse_args(argv)
    root = Path(args.path).resolve()
    try:
        findings = audit(root)
    except (OSError, ValueError) as exc:
        print(f"py2x audit: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        counts = Counter(item.category for item in findings)
        report = json.dumps({
            "root": str(root),
            "complete_analysis": False,
            "summary": {
                "finding_count": len(findings),
                "files_with_findings": len({item.path for item in findings}),
                "by_category": dict(sorted(counts.items())),
            },
            "findings": [asdict(item) for item in findings],
        }, ensure_ascii=False, indent=2) + "\n"
    else:
        report = _markdown(findings, root)
    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
    else:
        sys.stdout.write(report)
    return 0
