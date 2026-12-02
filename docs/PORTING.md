# Portage vers Linux

## Objectif

Faire évoluer py2x dans deux directions liées, mais distinctes :

1. Continuer la conversion du sous-ensemble Python typé vers C++20 et Kotlin/JVM, avec une gestion explicite des dépendances nécessaires pour construire et exécuter les sorties sous Linux.
2. Aider à porter des projets C#, Kotlin et C/C++ vers Linux en repérant les dépendances natives Windows, puis en proposant des migrations ciblées.

Linux est une plateforme et non un langage. La conversion Python existante conserve le langage cible C++ ou Kotlin; le mode de portage de projets vise d'abord à inventorier et remplacer les dépendances Windows dans le langage source.

## Travail livré dans cette première tranche

La commande `py2x audit DOSSIER` balaie les fichiers sources C#, Kotlin, C/C++ et Python connus et signale certaines références fréquentes à Windows : interfaces WPF/WinForms, Registre, P/Invoke/Win32, commandes Windows, en-têtes et API Win32. Le rapport donne le chemin, la ligne et une direction Linux à évaluer.

L'audit est en lecture seule et n'a pas besoin de bibliothèque externe. Il s'agit d'une recherche heuristique de texte, pas d'une analyse syntaxique : elle peut manquer des usages indirects et signaler du texte dans un commentaire ou un exemple. Elle ne modifie ni ne traduit le projet.

La commande `py2x deps FICHIER.py --to cpp` (ou `--to kotlin`) produit un premier manifeste des outils de compilation Linux, des imports source et des paquets Arch Linux/Omarchy (`gcc`, ou `jdk-openjdk` et `kotlin`). Elle inclut la commande `pacman` suggérée et valide le fichier avec le sous-ensemble py2x actuel; les dépendances tierces sont laissées indéterminées si la traduction est refusée.

La commande `py2x migrate SOURCE.cpp --to linux` applique deux réécritures natives limitées : un appel autonome `Sleep(<entier décimal>);` avec `windows.h` devient `std::this_thread::sleep_for(std::chrono::milliseconds(...))` (`Sleep(0)` devient `yield()`), et une affectation `auto` ou `std::uint32_t` à `GetCurrentProcessId()` devient `static_cast<std::uint32_t>(::getpid())`. Elle ajoute les en-têtes POSIX/C++ requis et refuse les arguments calculés, les valeurs hors DWORD, `INFINITE`, les appels non autonomes et les autres symboles Win32 détectés. Elle écrit vers stdout ou `-o` et laisse le fichier d'entrée intact. La durée réelle reste soumise à l'ordonnanceur du système.

Exemples :

    python -m py2x audit ./mon-projet
    python -m py2x audit ./mon-projet --format json -o port-audit.json
    python -m py2x migrate examples/win32_sleep.cpp --to linux -o ./win32_sleep.cpp

## Dépendances Python vers C++ et Kotlin

Les programmes générés aujourd'hui utilisent le runtime de py2x et les bibliothèques standard des cibles; aucune dépendance Linux tierce n'est encore produite. Les constructions Python qui ne figurent pas dans SUPPORTED.md, dont les imports inconnus, sont refusées. Première exception ajoutée dans cette tranche : os.getenv(name), qui se traduit vers getenv du runtime C++ ou System.getenv sur la JVM; ces deux API proviennent de l'environnement d'exécution et n'ajoutent pas de paquet tiers Linux.

Pour une sortie C++ Linux, il faut Python pour exécuter l'oracle, et un compilateur compatible C++20 pour construire le programme. Pour Kotlin/JVM, il faut un JDK et le compilateur Kotlin. La CI compile les deux sorties sur Ubuntu.

La suite devra distinguer trois sortes de dépendances :

- **Outils de compilation** : compilateur C++, JDK, compilateur Kotlin et versions minimales.
- **Bibliothèques source** : imports Python acceptés et leur équivalent C++/Kotlin, avec les paquets Linux nécessaires quand ils ne relèvent pas des bibliothèques standard.
- **API natives** : appels spécifiques à Windows, Linux ou à un environnement graphique, qui demandent un adaptateur ou une réécriture sémantique.

### Étapes proposées

1. Ajouter des exemples et vérifications sous Linux pour les deux cibles. Le manifeste Arch/Omarchy, les paquets de compilation et les deux jobs de compilation Linux sont présents.
2. Construire un catalogue de modules et de fonctions Python supportés par cible. Chaque entrée indiquera les fichiers générés, les dépendances système et les limites sémantiques.
3. Prendre en charge progressivement les bibliothèques utiles aux projets observés (par exemple chemins/fichiers, JSON et processus), uniquement si les différences de comportement sont documentées et testées. os.getenv est la première API ciblée; os.environ, les écritures de fichiers et le lancement de processus restent à traiter séparément.
4. Générer les métadonnées de build requises : CMake pour C++ et une configuration Gradle pour Kotlin si le programme utilise des bibliothèques externes. Ne pas ajouter de dépendance si la sortie n'en a pas besoin.
5. Refuser explicitement un import sans équivalent plutôt que d'émettre un programme qui compile mais change le comportement.

## Projets C#, Kotlin et C/C++ vers Linux

L'audit est une analyse heuristique, pas un convertisseur général. Le migrateur a une règle C++ ciblée; aucune réécriture automatique C# ou Kotlin n'est encore activée. L'analyse fiable doit comprendre les syntaxes et dépendances de chaque écosystème :

- C# : analyse syntaxique Roslyn, cible .NET portable, dépendances WPF/WinForms/WebView2, Registre, P/Invoke, services Windows et stockage des secrets.
- Kotlin : distinguer le code JVM portable des bibliothèques qui appellent Windows ou supposent un système de fichiers/commandes Windows.
- C/C++ : analyse AST via l'outillage Clang, en-têtes et appels Win32, bibliothèques de build, compilations conditionnelles.

Une traduction sûre préservera d'abord le langage source et remplacera les appels OS au niveau de leurs concepts. Par exemple, les paramètres utilisateur Windows peuvent devenir des fichiers XDG; un usage du Registre peut nécessiter un fichier de configuration ou un trousseau Linux; une fenêtre WPF doit être repensée avec une interface Linux. Ces remplacements ne sont pas interchangeables par simple renommage d'API.

### Étapes proposées

1. Améliorer les rapports d'audit avec des règles par langage et les dépendances de build détectées.
2. Décrire les correspondances possibles, le niveau de confiance et les cas qui exigent une intervention.
3. Étendre les réécritures automatiques par famille d'API; la règle C++ `Sleep` actuelle est basée sur une forme d'instruction stricte et refuse les autres formes.
4. Ajouter les frontends C#, Kotlin et C/C++ séparément, sans les faire passer dans l'IR Python actuelle.
5. Compiler et exécuter le projet migré sur Linux; chaque règle de migration doit avoir un exemple de non-régression.

Pour Nemo PC, commencer par l'audit et la migration du cœur métier .NET portable. L'interface WPF et le service élevé de blocage nécessitent une conception Linux distincte.

### Vérification sur Nemo PC

Un audit de `moideici/nemo-pc` (`src/`, commit `b00b8f4`) a relevé 205 références probables : 90 UI Windows, 75 interop Win32, 15 cibles/dépendances Windows, 9 références au Registre, 6 usages d'identité Windows, 8 appels `Sleep` et 2 lancements de PowerShell. Le résultat est heuristique; les huit appels `Sleep` sont dans les sources WPF/WinForms et ne sont donc pas une migration suffisante pour l'application.

Le même audit n'a relevé aucune règle Windows connue dans `NemoPc.Core`. Son [projet cible `net9.0`](https://github.com/moideici/nemo-pc/blob/b00b8f4/src/NemoPc.Core/NemoPc.Core.csproj), tandis que l'application et le helper ciblent `net9.0-windows`. Sur ce snapshot, `dotnet test -c Release` passe avec 1697 tests réussis. C'est un signal concret pour réutiliser/tester le cœur métier dans [le projet Nemo Linux](https://github.com/moideici/nemo-linux/blob/a2a0226/docs/PORTING_PLAN.md), et concevoir séparément l'interface et les services de session Linux. Le migrateur py2x ne doit pas tenter de convertir WPF ou le helper élevé par renommage d'API.

## Limites de la tranche actuelle

- L'audit ne transforme pas le code.
- Le manifeste deps fournit des noms de paquets Arch/Omarchy; les autres distributions ne sont pas encore couvertes.
- L'audit ne résout pas la chaîne d'inclusion ou les appels construits dynamiquement.
- Le migrateur ne traite qu'un appel Win32 `Sleep` autonome à littéral entier; il n'analyse pas un AST C++ complet.
- Les transformations C# et Kotlin ne sont pas encore implémentées.
- Les dépendances externes des programmes Python ne sont pas encore traduites.
- L'intégration Linux des projets générés n'a pas encore de manifestes CMake/Gradle.
- Le mode Kotlin compilé en CI Linux utilise le compilateur standalone Kotlin 2.4.21 et JDK 21.
