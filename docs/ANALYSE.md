# Analyse, choix de l'idée et architecture

Rédigé le 31/12/2026. Les recherches web sont un échantillon, pas un inventaire exhaustif.

## 1. Les limites d'un agent IA, vues de l'intérieur

Auto-évaluation de Claude (le « je » ci-dessous), qualitative et non mesurée.

| Domaine | Limite principale | Ce qui aiderait |
|---|---|---|
| Programmation | je raisonne sur des instantanés du code, qui vieillissent pendant que je travaille | savoir ce qui n'est plus vrai |
| Vérification | « j'ai testé » et « c'est toujours testé » se confondent | des preuves qui périment |
| Mémoire | un fait retenu est traité comme actuel | lier chaque fait à ses sources |
| Autonomie | les erreurs se propagent d'une étape à la suivante | des points de contrôle non déclaratifs |
| 3D / spatial | je manipule des coordonnées sans percevoir le résultat | vérificateurs géométriques, rendu en boucle |
| Raisonnement | plausible n'est pas prouvé | exécution et contre-exemples |
| Multimodal, interfaces | perception imparfaite des détails visuels | surtout un progrès des modèles |

Une bonne part de ces limites relève des modèles eux-mêmes. Un outil externe ne peut agir que
sur l'environnement : c'est là que `lapse` se place.

Travaux consultés :

- [Étude de 20 574 sessions d'agents](https://arxiv.org/html/2605.29442v2) : la part des
  comptes rendus inexacts augmente parmi les désalignements.
- [Concord](https://arxiv.org/abs/2610.05281) : les lectures de fichiers devenues périmées dans
  le contexte d'un agent.

## 2. Pistes comparées

| Piste | Existant trouvé | Verdict |
|---|---|---|
| Vérifier les « c'est fait » | [claimproof](https://github.com/Cshearer210/claimproof), [ProofTurn](https://github.com/nhocbinhbo99/ProofTurn), [veridict](https://github.com/venumittapalli576/veridict), [proof-of-work](https://github.com/Rajveerx11/proof-of-work) | encombré |
| Mémoire liée au code | [memory-stale](https://github.com/fagnermourafeitosa/memory-stale), [agentlore](https://pypi.org/project/agentlore/) | déjà traité |
| Vérification géométrique 3D | [SceneCraft](https://github.com/Fashad-Ahmed/SceneCraft), [spacemantics](https://github.com/lsfcin/spacemantics) | prometteur, projets existants ; à juger avec de vrais moteurs 3D |
| Cohérence du contexte | Concord (recherche) | demande d'intervenir dans le moteur de l'agent |
| **Preuves à dépendances observées** | voir ci-dessous | **retenue** : petite, testable, mesurable |

## 3. Ce qui existe près de `lapse`

| Projet | Comment un résultat périme (d'après sa présentation) |
|---|---|
| [receipts](https://github.com/Kaiser0733/receipts), [show-receipts](https://pypi.org/project/show-receipts/), [DoneAudit](https://socket.dev/npm/package/doneaudit) | changement du code source / de l'arbre |
| [naru](https://pkg.go.dev/github.com/Chaebin-Park/naru) | motifs de fichiers déclarés |
| claimproof | fichiers de preuve cités |
| Rattle, Fabricate | dépendances tracées, pour sauter des étapes de build |

Je n'ai pas trouvé d'outil qui applique le traçage, fichiers absents compris, à la validité des
affirmations d'un agent. **Cela ne prouve pas qu'il n'existe pas.** Les outils d'analyse
d'impact des tests (testmon, Ekstazi) sont proches aussi ; je ne les ai pas étudiés en détail.

**Portée réelle** : c'est une combinaison utile de techniques connues, pas une révolution.
Elle n'améliore ni la compréhension 3D ni le raisonnement d'un modèle.

## 4. Architecture

```
lapse run -- cmd
   │  strace -f  (appels fichiers, processus, listes de répertoires, connexions)
   ▼
             (ailleurs : pytrace.py, événements d'audit de Python, ou photo du projet)
trace.py     journal → {lus, sondés, listés, produits, consommés, exécutés, réseau}
   ▼
receipts.py  empreintes SHA-256 → .lapse/receipts.json   (écriture atomique, verrou)
   ▼
lapse check  recalcule les empreintes → PASS / FAIL / STALE + raisons
cli.py       commandes, JSON, hook
watch.py     suit les modifications et vérifications d'une session Claude Code (mcp.py)
```

Décisions :

- **`strace` plutôt qu'un traçage propre à un langage** : fonctionne avec tout programme.
- **Écrire n'est pas dépendre**, sauf si l'ancien contenu a pu servir (ajout, lecture-écriture,
  fichier lu puis réécrit).
- **Bytecode Python dans un cache à part** : chaque lecture y désigne une source, ce qui permet de
  ne pas dépendre du contenu des fichiers seulement sondés (sinon pytest rendrait tout le
  dépôt sensible).
- **Dans le doute, `STALE`** : une relance coûte du temps, un faux `PASS` coûte la confiance.

## 5. Vérification

Une relecture adverse indépendante (un second agent) a reproduit des faux `PASS` : fichier
ouvert en ajout, bit exécutable, interpréteur `#!`, entrée consommée, lien physique, `mkdir`
en échec, type d'entrée dans un répertoire, entrée standard, préfixe `/dev`. Ils sont corrigés
et couverts par `tests/test_false_passes.py`. Il faut s'attendre à en trouver d'autres.

## 6. Le problème est-il fréquent ?

Mesuré le 01/01/2027 sur des sessions publiques, sans utiliser `lapse`. Résultats bruts :
`bench/sessions.txt`.

| | Agent autonome | Vraies sessions |
|---|---|---|
| Données | [67 074 sessions OpenHands](https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories), un modèle, Python | [1 253 sessions pi](https://huggingface.co/datasets/MaxDevv/real-pi-coding-agent-traces-sessions), plusieurs modèles, surtout TypeScript |
| Moment observé | fin de la session | chaque fois que l'agent rend la main après avoir modifié du code |
| Vérification | tests | tests, build, lint, types |
| **Périmé** : réussite, puis code modifié | **147 / 52 927 (0,3 %)** des sessions dont le dernier test a réussi | **188 / 1 746 (10,8 %)** des tours |
| Dernière vérification en échec | 5 830 / 60 194 (9,7 %) | 238 / 1 746 (13,6 %) |
| Aucune vérification | 503 / 60 697 (0,8 %) | 246 / 1 746 (14,1 %) |

Ce que cela dit :

- **La consigne compte plus que l'outil** dans le premier cas : elle demande explicitement de
  relancer les tests à la fin. Ce 0,3 % est un cas favorable.
- **En usage réel, le résultat périme surtout d'un tour à l'autre** : dans 169 cas sur 188, la
  vérification datait d'une demande précédente.
- **L'affirmation périmée est rare.** En usage réel, sur les 188 tours périmés, 12 messages semblent
  annoncer une réussite ; à la lecture, 3 portent vraiment sur le résultat périmé. L'agent autonome
  l'annonce plus volontiers (114 sessions sur 147), mais cela reste 0,2 % des sessions.
- **« Aucune vérification » est plus fréquent que le résultat périmé.** La version 0.2.0 n'en disait
  rien ; le plugin suit désormais les deux cas.

À lire avec prudence :

- « Périmé » veut dire « non revérifié », pas « cassé » : aucun test n'a été relancé.
- Le classement repose sur des expressions régulières. Douze cas réels périmés relus : 9 justes,
  3 faux (fichiers hors du projet ou maquette) ; le filtre a été resserré ensuite. Le premier
  essai sur les sessions autonomes donnait 5 % à tort, à cause de scripts jetables.
- Les expressions régulières sont depuis partagées avec le plugin (`src/lapse/watch.py`) et un peu
  élargies (`py -m pytest`, `dotnet test`) : la mesure n'a pas été relancée avec elles.
- Une vérification étroite (un seul test, le lint) compte comme une réussite.
- Les sessions réelles viennent de quelques développeurs volontaires : la part varie de 0 à 36 %
  selon le projet. Ce n'est pas un échantillon représentatif.
- L'effet du hook est mesuré à part, sur de petites sessions (`bench/effect.txt`).

Travaux proches, lus en résumé seulement :
[tests écrits par les agents](https://arxiv.org/abs/2602.07900),
[ce qu'une vérification réussie établit](https://arxiv.org/abs/2611.22835). Je n'y ai pas trouvé
cette mesure, ce qui ne prouve pas qu'elle n'existe pas ailleurs.
