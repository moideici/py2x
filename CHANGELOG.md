# Changelog

Toutes les évolutions notables de ce projet. Les versions suivent [SemVer](https://semver.org/lang/fr/).

## Non publié

- Traduire `os.getenv(name)` vers C++ et Kotlin.
- Ajouter l'audit heuristique des références Windows dans les projets C#, Kotlin et C/C++.
- Ajouter `py2x deps` avec les paquets Arch/Omarchy et les outils de compilation Linux.
- Compiler les sorties C++ et Kotlin dans la CI Linux.
- Documenter les limites et la feuille de route du portage Linux.
- Ajouter `py2x migrate` avec des réécritures contrôlées de Win32 `Sleep` et `GetCurrentProcessId` vers Linux/C++20.

## [0.1.0] : première version publique

Instantané du dépôt au moment de son ouverture au public. Détail de l'historique ci-dessous, par mois.

### 2026-11
- Premier commit : py2x (Python typé vers C++20/Kotlin), extrait de ia/transpiler, avec documentation
