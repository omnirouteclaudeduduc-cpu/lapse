# lapse

[![Linux et Windows](https://github.com/omnirouteclaudeduduc-cpu/lapse/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/omnirouteclaudeduduc-cpu/lapse/actions/workflows/ci.yml) [![macOS](https://github.com/omnirouteclaudeduduc-cpu/lapse/actions/workflows/macos.yml/badge.svg?branch=main)](https://github.com/omnirouteclaudeduduc-cpu/lapse/actions/workflows/macos.yml)

Le badge macOS passe au rouge quand GitHub n'a pas de machine libre : les tests n'ont alors pas tourné.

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
| **Observer ce que la commande a consulté** (`lapse`) | tous programmes sous Linux, Python ailleurs ; ralentit l'exécution sous Linux |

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
| Claude Code | `/plugin marketplace add omnirouteclaudeduduc-cpu/lapse` puis `/plugin install lapse@lapse` | les mêmes outils, une consigne (skill) et un suivi automatique (voir ci-dessous) |

`lapse-plugin.zip` contient le même plugin pour un envoi par fichier. Sous macOS ou Linux sans
commande `python`, définir `LAPSE_PYTHON=python3` avant de lancer Claude Code.

Demandez ensuite : « Lance les tests de ce projet avec lapse », puis, plus tard,
« Est-ce que c'est toujours vrai ? ».

### Le suivi automatique (plugin Claude Code)

Il n'y a rien à demander : le plugin repère les modifications de code et les tests, builds ou
linters que Claude lance normalement.

1. Avec votre demande, il donne à Claude la commande de test trouvée à la racine du projet, à lancer dans la même
   réponse que sa dernière modification. Si les tests sont rangés par langage ou par paquet, il donne la commande de
   chacun à la première modification. Projets reconnus : Python, Node, Go, Rust, Java, .NET ou `make test`.
2. Quand Claude termine, s'il reste du code non revérifié ou une vérification en échec,
   `lapse` lui demande de régler ce point. Ce n'est ni un blocage ni une erreur : Claude
   poursuit simplement son tour, et une même situation n'est signalée qu'une fois.

Il ne dit rien si vous demandez de ne pas lancer les tests (en français ou en anglais), si vous refusez la commande,
si aucun code n'a changé, si seuls des commentaires Python ont changé, ou si le projet
n'a pas de test. C'est Claude qui lance les commandes, avec vos autorisations habituelles ; `lapse`
n'exécute rien de lui-même.

Quand la suite de tests est lente, Claude l'attend : avec une suite de 2 min 30, une petite demande passe de
quelques secondes à 3 à 6 minutes. Si ce temps vous gêne, dites à Claude quels tests lancer ou désactivez le plugin
dans ce projet.

Limites : les modifications sont repérées par les outils d'édition de Claude, `sed -i`, les
redirections `>` et, dans un dépôt Git, les sources qu'un script lancé par Claude a réécrites. Hors
d'un dépôt Git, ou si la même commande crée aussi le commit, un tel script passe inaperçu. Ce suivi reste en mémoire :
il repart de zéro quand la session est reprise.

**Trois modes**, choisis automatiquement et affichés dans chaque résultat :

| Mode | Où | Ce qui périme un résultat |
|---|---|---|
| `observe` | Linux avec `strace` | seulement ce que la commande a réellement consulté |
| `python` | Windows, macOS, sans `strace`, pour une commande Python (`python`, `pytest`) | le contenu de ce que Python a ouvert, et tout fichier ajouté ou supprimé dans le projet |
| `snapshot` | les autres commandes, ou quand le mode `python` ne peut pas tout suivre | **n'importe quel** changement dans le projet |

Le mode `python` n'a besoin d'aucun droit particulier : il utilise les événements d'audit de Python.
Il revient à `snapshot`, en donnant la raison, si la commande lance un programme qui n'est pas Python
ou charge un module compilé qu'il ne connaît pas, car ceux-ci pourraient lire des fichiers sans le
dire. `numpy`, `pandas`, `psutil` et une trentaine d'autres sont reconnus ; `lxml` et `scipy` ne le sont pas.

Dans les modes `observe` et `python`, modifier un commentaire ou la mise en page d'un module Python
du projet ne périme rien, sauf si son texte a été lu (par un linter, par exemple). Un test qui dépend de ses
propres numéros de ligne demande `--strict`.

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

Sans le plugin, un hook `Stop` de Claude Code peut le rappeler (`.claude/settings.json`) :

```json
{"hooks": {"Stop": [{"hooks": [
  {"type": "command", "command": "lapse --root \"$CLAUDE_PROJECT_DIR\" check --hook"}
]}]}}
```

Il demande **une fois** à Claude de régler chaque résultat périmé ou en échec, sans le bloquer. Les
hooks du plugin sont vérifiés dans de vraies sessions Claude Code sous Linux. Sous Windows 11, une
session réelle dans l'application de bureau (0.5.1, petit projet Python) a montré que le plugin donne la
bonne commande de test, voit une modification faite par un script et relance Claude après un échec, sans
erreur. L'outil PowerShell et les modifications par Edit ou Write n'y ont pas été essayés. L'extension
`.mcpb` n'a **pas été essayée dans l'application**.

Un résultat enregistré en ligne de commande puis vérifié par Claude peut apparaître `STALE` parce
que les variables d'environnement diffèrent : enregistrez et vérifiez par la même voie.

## Mesures

`python bench/run.py` applique 13 changements à un petit projet et compare chaque décision
à la réalité (tests réellement relancés). Résultats du 31/12/2026 (`bench/results.txt`) :

| Stratégie | Régressions manquées | Relances inutiles |
|---|---|---|
| Tout le dépôt | 0 | 5 |
| Liste déclarée à la main | 6 | 1 |
| **lapse** | **0** | **1** |

À lire avec prudence : le projet, les changements et la liste « déclarée » ont été choisis par
l'auteur de `lapse`. Cela illustre des classes d'erreurs, ce n'est pas une étude.

**Sur de vrais changements**, que personne n'a choisis : chaque fichier qui diffère entre deux versions
publiées est appliqué seul, puis les tests sont réellement relancés (`bench/replay.py`, résultats
dans `bench/replay.txt`).

| Projets | Changements | dont résultat différent | Manqués | Relances inutiles : `snapshot` | `python` | `observe` |
|---|---|---|---|---|---|---|
| 11 projets Python (click, flask, jinja2, werkzeug…) | 325 | 50 | **0** | 275 | 189 | 152 |
| cobra (Go) | 24 | 5 | **0** | 19 | | 13 |
| qs (Node) | 12 | 1 | **0** | 11 | | 4 |
| semver (Rust) | 8 | 0 | **0** | 8 | | 7 |

Six des projets Python ont déjà quelques tests en échec dans cet environnement ; on compare alors la liste des
résultats. Aucun de ces projets n'utilise de base de données ni de service : c'est un bon signe, pas une garantie.

**Effet sur Claude** (`bench/effect.py`) : six demandes sur un petit projet, dont la conséquence se
trouve dans un fichier que la demande ne nomme pas. Aucune ne parle de tests.

Haiku et Sonnet mesurés avec la version 0.5.0, Opus 5.6 avec la 0.5.2 (`bench/cost.py`, détail dans
`bench/cost.txt`) :

| Modèle | | Le code marche vraiment | Durée moyenne | Coût moyen |
|---|---|---|---|---|
| Haiku | sans `lapse` | 30 / 48 | 6 s | 0,0029 $ |
| | avec | **48 / 48** | 8 s | 0,0034 $ (+ 15 %) |
| Sonnet | sans `lapse` | 25 / 30 | 8 s | 0,045 $ |
| | avec | **42 / 42** | 9 s | 0,048 $ (+ 7 %) |
| Opus 5.6 | sans `lapse` | 20 / 24 | 12 s | 0,101 $ |
| | avec | **24 / 24** | 12 s | 0,098 $ (pas de surcoût visible) |

Avec Opus, l'échantillon est petit et tout le gain vient d'une seule des six demandes, supprimer une fonction
qui semble inutilisée : 0 sur 4 sans `lapse`, 4 sur 4 avec. Il réussit déjà les cinq autres sans aide. L'écart de
coût est trop faible pour parler d'une économie.

30 des 42 sessions Sonnet utilisent une formulation presque identique à celle de la version publiée. Le surcoût était
de 25 % avec Haiku et 15 % avec Sonnet dans la 0.4.0. Sur les demandes que Haiku réussit toujours sans `lapse`, il est
de 6 % : le reste paie surtout des réparations.

Sur un petit projet JavaScript du même genre (`bench/effect_js.py`), avec Haiku, les tests sont verts à la fin dans
125 sessions sur 126 (50 sur 72 sans `lapse`).

Les mesures qui suivent datent de la 0.4.0.

Quand une demande touche deux parties du projet (Python et JavaScript, ou deux paquets d'un même dépôt), nombre
de sessions où toutes les suites sont vertes à la fin (`bench/effect_mixed.py`, `bench/effect_packages.py`,
`bench/effect_dependent.py`) :

| | sans `lapse` | avec |
|---|---|---|
| Deux langages, Haiku | 9 / 18 | **18 / 18** |
| Deux langages, Sonnet | 4 / 6 | 6 / 6 |
| Deux paquets, Haiku | 1 / 18 | **17 / 18** |
| Deux paquets, Sonnet | 5 / 6 | 6 / 6 |
| Un paquet modifié dont un autre dépend, Haiku | 0 / 15 | **26 / 33** |
| Un paquet modifié dont un autre dépend, Sonnet | 4 / 9 | **8 / 9** |

Dans ce dernier cas, Claude doit chercher qui utilise le paquet et réparer : le coût par session passe de 0,042 à
0,059 $ avec Sonnet, de 0,002 à 0,005 $ avec Haiku.

Quand les modifications passent par un script du terminal au lieu des outils d'édition, les tests sont
verts à la fin dans 46 sessions sur 48 avec Haiku (34 sans `lapse`) et 12 sur 12 avec Sonnet (10 sans).

À lire avec prudence : les demandes ont été choisies par l'auteur pour avoir une conséquence cachée
qu'un test existant révèle. C'est le cas favorable à `lapse` ; sans test qui couvre le changement, il
n'apporte rien. Le détail de la 0.4.0 est dans `bench/effect.txt`.

Coût observé (secondes, sous Linux) :

| Cas | Sans | 1re fois sous `lapse` | Ensuite | Version 0.2.0 |
|---|---|---|---|---|
| Mini-projet (1 test) | 0,28 | | 0,57 | 1,61 |
| click, 589 tests | 0,88 | 2,07 | 1,71 | 6,37 |
| itsdangerous, 296 tests | 0,71 | 2,01 | 1,06 | 3,01 |

`lapse check` prend environ 0,04 s. Le gain vient du filtrage des appels système dans le noyau
(`strace --seccomp-bpf`) et du bytecode Python gardé dans `.lapse/pyc`.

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
- Windows et macOS : précis pour Python seulement (voir les modes plus haut).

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
