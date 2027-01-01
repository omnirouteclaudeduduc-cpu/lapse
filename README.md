# lapse

[![tests](https://github.com/omnirouteclaudeduduc-cpu/lapse/actions/workflows/ci.yml/badge.svg)](https://github.com/omnirouteclaudeduduc-cpu/lapse/actions/workflows/ci.yml)

**A passing check stays valid until something it actually observed changes.**

*Un résultat de vérification reste valable jusqu'à ce qu'un élément réellement observé change.*

`lapse` exécute une commande (tests, build, linter, script), note ce dont elle a dépendu
(sous Linux, en l'observant avec `strace`), puis répond à tout moment et en quelques dizaines de millisecondes à la
question : **« ce résultat est-il encore vrai ? »**

```console
$ lapse run -c "addition works" -- python3 -m pytest -q
$ echo more >> README.md && lapse check
PASS   addition works
$ echo 'raise RuntimeError' > conftest.py && lapse check
STALE  addition works
         appeared: conftest.py
         entries added or removed in: .
```

## Le problème

Un agent de code lance les tests, modifie encore un fichier, puis annonce « les tests
passent ». La phrase était vraie ; elle ne l'est plus forcément.

**À quelle fréquence ?** Mesuré sur des sessions publiques ([détails](docs/ANALYSE.md#6-le-problème-est-il-fréquent-)) :
sur de vraies sessions avec un développeur, l'agent rend la main avec une vérification périmée dans
environ **un tour sur dix** parmi ceux qui modifient du code, presque toujours **sans prétendre
pour autant que les tests passent**. Quand la consigne impose de retester à la fin, cela tombe à 0,3 %.

Les parades courantes :

| Approche | Défaut |
|---|---|
| Périmer au moindre changement du dépôt | relances inutiles (un README suffit) |
| Déclarer à la main les fichiers concernés | on oublie une donnée, une config, un nouveau fichier |
| **Observer ce que la commande a consulté** (`lapse`) | Linux + `strace`, ralentit l'exécution tracée |

Ce qui est observé :

- le **contenu** des fichiers lus, y compris la bibliothèque standard et les paquets installés ;
- les fichiers **cherchés mais absents** : les créer périme le résultat ;
- les **listes de répertoires** : ajouter un test ou un module qui en masque un autre est détecté ;
- le bit exécutable, les interpréteurs `#!`, le programme trouvé dans le `PATH` ;
- quelques variables d'environnement (`PATH`, `PYTHONPATH`, `TZ`…, plus `-e NOM`).

Quand `lapse` ne peut pas certifier (accès réseau, fichier modifié pendant l'exécution,
entrée supprimée par la commande), le résultat est `STALE`, jamais `PASS`.

## Télécharger

[Dernière version](https://github.com/omnirouteclaudeduduc-cpu/lapse/releases/latest) :
`lapse.mcpb` (extension Claude Desktop) et `lapse-plugin.zip` (plugin Claude).

## Brancher à Claude

Prérequis : **Python ≥ 3.11** sur l'ordinateur (sous Windows, cocher « Add python.exe to PATH »).
Aucune dépendance Python. `python tools/build.py` fabrique aussi les deux paquets dans `dist/`.

| Vous utilisez | Installer | Ce que vous obtenez |
|---|---|---|
| Application Claude Desktop (chat) | `lapse.mcpb` : Paramètres → Application de bureau → Extensions « Gérer » (ou Paramètres → Extensions) → Paramètres avancés → Installer une extension, puis choisir le dossier de vos projets | outils `lapse_run`, `lapse_check`, `lapse_forget` |
| Claude Code | `/plugin marketplace add omnirouteclaudeduduc-cpu/lapse` puis `/plugin install lapse@lapse` | les mêmes outils, une consigne (skill) et un hook `Stop` automatique |

`lapse-plugin.zip` contient le même plugin pour un envoi par fichier. Sous macOS ou Linux sans
commande `python`, définir `LAPSE_PYTHON=python3` avant de lancer Claude Code.

Demandez ensuite : « Lance les tests de ce projet avec lapse », puis, plus tard,
« Est-ce que c'est toujours vrai ? ».

**Deux modes**, choisis automatiquement et affichés dans chaque résultat :

| Mode | Où | Ce qui périme un résultat |
|---|---|---|
| `observe` | Linux avec `strace` | seulement ce que la commande a réellement consulté |
| `snapshot` | Windows, macOS, sans `strace` | **n'importe quel** changement dans le projet |

Le mode `snapshot` est plus prudent et moins fin : modifier le README périme tout. Il suit les
fichiers et dossiers du projet, le programme lancé et, pour une commande `python`, la liste des
paquets installés. Il **ne suit pas** les autres fichiers hors du projet ni le réseau, et un
fichier modifié puis remis à l'identique pendant l'exécution passe inaperçu. Si une commande écrit
des journaux ou des fichiers de build dans le projet, ignorez-les (`--ignore nom`), sinon le
résultat reste `STALE`. `.git`, `__pycache__`, `.pytest_cache` et `.lapse` sont ignorés.

## Installation en ligne de commande

Prérequis : Python ≥ 3.11 ; pour le mode `observe`, Linux et `strace` (`sudo apt install strace`).

```sh
git clone https://github.com/omnirouteclaudeduduc-cpu/lapse.git
cd lapse
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
sh examples/demo.sh       # démonstration
pytest                    # tests
```

Dans un conteneur, `ptrace` doit être autorisé (`--cap-add=SYS_PTRACE` selon la configuration).

## Utilisation

```sh
lapse run -c "ce que ça prouve" -- <commande>   # exécute et enregistre
lapse check                                     # PASS / FAIL / STALE pour chaque résultat
lapse check --json                              # sortie pour un agent ou un script
lapse check --rerun                             # ne relance que ce qui est périmé
lapse forget "ce que ça prouve"
lapse --root chemin/du/projet check
```

| Code de sortie de `check` | Signification |
|---|---|
| 0 | tout est `PASS` |
| 1 | au moins un `FAIL` ou `STALE` |
| 2 | rien d'enregistré, ou erreur |

`lapse run` renvoie le code de sortie de la commande. La commande ne reçoit **pas d'entrée
standard** : une entrée redirigée ne pourrait pas être suivie.

### Avec un agent

À ajouter aux instructions de l'agent :

> Lance les vérifications avec `lapse run -c "<ce que ça prouve>" -- <commande>`.
> Avant d'annoncer qu'une chose fonctionne, lance `lapse check`.

Sans le plugin, un hook `Stop` de Claude Code peut l'imposer (`.claude/settings.json`) :

```json
{"hooks": {"Stop": [{"hooks": [
  {"type": "command", "command": "lapse --root \"$CLAUDE_PROJECT_DIR\" check --hook"}
]}]}}
```

Il bloque **une fois** la fin du tour s'il reste un résultat périmé ou en échec. Le hook du plugin
a été vérifié dans une session Claude Code 2.1.358 sous Linux avec un faux modèle local. Sous Windows,
le serveur du plugin démarre dans Claude Desktop ; le hook n'y a pas été essayé. L'extension `.mcpb`
n'a **pas été essayée dans l'application**.

Un résultat enregistré en ligne de commande puis vérifié par Claude peut apparaître `STALE` parce
que les variables d'environnement diffèrent : enregistrez et vérifiez par la même voie.

## Mesures

`python bench/run.py` applique 13 changements à un petit projet et compare chaque décision
à la réalité (tests réellement relancés). Résultats du 31/12/2026 (`bench/results.txt`) :

| Stratégie | Régressions manquées | Relances inutiles |
|---|---|---|
| Tout le dépôt | 0 | 5 |
| Liste déclarée à la main | 6 | 1 |
| **lapse** | **0** | **2** |

À lire avec prudence : le projet, les changements et la liste « déclarée » ont été choisis par
l'auteur de `lapse`. Cela illustre des classes d'erreurs, ce n'est pas une étude.

Coût observé :

| Cas | Sans | Sous `lapse run` | `lapse check` |
|---|---|---|---|
| Mini-projet (1 test) | 0,19 s | 0,94 s | 0,03 s |
| [click](https://github.com/pallets/click), 2 699 tests | 3,2 s | 8,6 s (une mesure) | 0,08 s |

Le surcoût vient du traçage et de la désactivation du cache de bytecode Python.
Sur click, modifier le README laisse `PASS` ; modifier `src/click/core.py` donne `STALE`.

## Limites

`PASS` veut dire « rien de ce qui est suivi n'a changé », pas « le code est correct ».

- **Non suivis** : heure, hasard, matériel, services locaux (sockets Unix, `localhost`),
  variables d'environnement hors liste.
- **Commandes non rejouables** (« crée le marqueur s'il n'existe pas ») : non couvertes.
- **Python** : un fichier seulement interrogé par `stat()` ne compte que pour son existence et
  son type. Un test qui dépend de sa taille ou de sa date demande `--strict`
  (tout `stat` compte alors comme une lecture).
- Les autres programmes sont traités en mode prudent : un `stat` compte comme une lecture.
- Chemins contenant `..` après un lien symbolique : résolution approximative.
- Windows et macOS : mode `snapshot` seulement (voir plus haut).

## Sécurité

`lapse run`, `check --rerun` et l'outil `lapse_run` **exécutent des commandes**, sans bac à sable :
lisez la commande avant de l'autoriser dans Claude. Le dossier choisi à l'installation de
l'extension limite les projets acceptés, pas ce que la commande peut faire. `.lapse/` s'ignore lui-même dans
git ; ne lancez pas `--rerun` sur un dossier `.lapse/` venant d'une source inconnue.

## Antériorité

Le traçage des dépendances vient des outils de build (Memoize, Fabricate,
[Rattle](https://github.com/ndmitchell/rattle)). La vérification des affirmations d'agents est
un domaine actif. Voir [docs/ANALYSE.md](docs/ANALYSE.md) pour la comparaison détaillée et ce
que `lapse` n'apporte pas. Suite prévue : [ROADMAP.md](ROADMAP.md).

Projet écrit avec Claude (Anthropic). Licence MIT.
