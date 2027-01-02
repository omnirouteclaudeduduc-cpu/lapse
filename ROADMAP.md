# Feuille de route

## Fait

- Mesurer à quelle fréquence un résultat est périmé ([mesure](docs/ANALYSE.md#6-le-problème-est-il-fréquent-)).
- Suivre seul les modifications et les vérifications, sans bloquer Claude.
- Mesurer l'effet avec et sans `lapse` sur de petites sessions (`bench/effect.py`).
- Élargir le banc à des changements réels, entre deux versions publiées (`bench/replay.py`).
- Réduire le surcoût (`strace --seccomp-bpf`, bytecode conservé).
- Mode `python` pour Windows et macOS.
- Ignorer les commentaires Python.
- Essayer les hooks dans une vraie session sous Windows 11 (0.5.1).

## Essayé et abandonné

- Résumer les erreurs de test pour Claude : pas plus rapide, et plus cher avec Haiku.
- Ne relancer que les tests touchés (`pytest-testmon`) : rapide, mais il manque les changements de
  fichiers de données.
- Se taire quand Claude dit lui-même que le test échoue : Haiku s'arrête alors sans corriger (4 sessions
  sur 30, contre aucune).
- Demander de ne lancer que les tests utiles si la suite est lente : Claude n'en tient pas compte.
- Lancer les tests par le plugin lui-même à la fin du tour : plus cher que de les joindre à la modification.
- Donner d'emblée les commandes de tous les paquets d'un dépôt : 2 à 4 % de gain, mais moins d'erreurs
  réparées dans les paquets voisins.
- Répéter la commande de test à chaque demande : aucun gain mesuré.

## À faire, par ordre de priorité

1. **Mesurer l'effet sur du vrai travail** : sessions longues, projets réels, et gêne ressentie. La
   mesure actuelle porte sur un petit projet choisi par l'auteur.
2. **Finir l'essai sous Windows** (outil PowerShell, modifications par Edit ou Write ; le reste marche) et
   essayer l'extension `.mcpb` dans Claude Desktop.
3. **Node sous Windows et macOS**, seulement si le besoin apparaît : la plupart des outils Node lancent
   un programme natif (esbuild, swc), que ce principe ne peut pas suivre.
4. **Étendre aux observations de l'agent** : périmer aussi « j'ai lu ce fichier » ou
   « aucun appelant trouvé » (un `grep` passé par `lapse` l'est déjà).
