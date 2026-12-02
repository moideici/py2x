"""Describe the Linux toolchain and source imports required by a py2x translation."""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

from . import Unsupported, to_ir


_TOOLCHAINS = {
    "cpp": {
        "commands": ["g++"],
        "language_requirement": "C++20 compiler and standard library",
        "generated_third_party_dependencies": [],
    },
    "kotlin": {
        "commands": ["kotlinc", "java"],
        "language_requirement": "Kotlin/JVM compiler and JDK",
        "generated_third_party_dependencies": [],
    },
}

# Arch Linux is the package base used by Omarchy. Keep package names separate
# from executable names: package names differ between distributions.
_DISTRO_PACKAGES = {
    "arch": {
        "package_manager": "pacman",
        "packages": {"cpp": ["gcc"], "kotlin": ["jdk-openjdk", "kotlin"]},
    },
}


def imports_in(source: str) -> list[str]:
    tree = ast.parse(source)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return sorted(names)


def dependency_report(path: str | Path, target: str, distro: str = "arch") -> dict:
    path = Path(path).resolve()
    source = path.read_text(encoding="utf-8-sig")
    imports = imports_in(source)
    try:
        to_ir(source)
        supported, diagnostic = True, None
    except Unsupported as exc:
        supported, diagnostic = False, str(exc)
    target_info = _TOOLCHAINS[target]
    distro_info = _DISTRO_PACKAGES[distro]
    packages = distro_info["packages"][target]
    return {
        "platform": "linux",
        "source": str(path),
        "target": target,
        "translatable_by_current_py2x": supported,
        "diagnostic": diagnostic,
        "source_imports": imports,
        "build_tools": target_info["commands"],
        "language_requirement": target_info["language_requirement"],
        "distribution": distro,
        "package_manager": distro_info["package_manager"],
        "system_packages": packages,
        "install_command": [distro_info["package_manager"], "-S", "--needed", *packages],
        "generated_third_party_dependencies": (
            target_info["generated_third_party_dependencies"] if supported else None
        ),
        "notes": [
            "This is a toolchain manifest, not an operating-system package lockfile.",
            "Unsupported source imports need a py2x translation mapping before target dependencies can be resolved.",
            "The Python interpreter is needed only to run the source/oracle or py2x, not by the generated program.",
        ],
    }


def _text(report: dict) -> str:
    tools = ", ".join(report["build_tools"])
    imports = ", ".join(report["source_imports"]) or "(none)"
    status = "compatible avec le sous-ensemble actuel" if report["translatable_by_current_py2x"] else "non supporté par le traducteur actuel"
    deps = ", ".join(report["generated_third_party_dependencies"] or []) or "(aucune connue)"
    lines = [
        f"Linux → {report['target']}",
        f"Source : {report['source']}",
        f"État : {status}",
        f"Imports source : {imports}",
        f"Outils requis : {tools}",
        f"Paquets Arch Linux : {' '.join(report['system_packages'])}",
        f"Installation : {' '.join(report['install_command'])}",
        f"Dépendances tierces générées : {deps}",
    ]
    if report["diagnostic"]:
        lines.append(f"Diagnostic : {report['diagnostic']}")
    lines.extend(["", "Ce rapport décrit la chaîne d'outils; ce n'est pas un verrou de paquets système."])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="py2x deps", description="Produit le manifeste de dépendances de compilation Linux d'une source Python.")
    parser.add_argument("file", help="fichier Python source")
    parser.add_argument("--to", choices=sorted(_TOOLCHAINS), required=True, help="langage cible")
    parser.add_argument("--distro", choices=sorted(_DISTRO_PACKAGES), default="arch",
                        help="distribution Linux pour les noms de paquets (défaut : arch/Omarchy)")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="format du rapport")
    parser.add_argument("-o", "--output", help="écrit le rapport dans un fichier")
    args = parser.parse_args(argv)
    try:
        report = dependency_report(args.file, args.to, args.distro)
    except (OSError, SyntaxError, ValueError) as exc:
        print(f"py2x deps: {exc}", file=sys.stderr)
        return 2
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n" if args.format == "json" else _text(report)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0 if report["translatable_by_current_py2x"] else 1
