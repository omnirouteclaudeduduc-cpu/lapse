# Feuille de route

## Fait

- Mesurer à quelle fréquence un résultat est périmé ([mesure](docs/ANALYSE.md#6-le-problème-est-il-fréquent-)).
- Suivre seul les modifications et les vérifications, sans bloquer Claude.
- Mesurer l'effet avec et sans `lapse` sur de petites sessions (`bench/effect.py`).
- Élargir le banc à des changements réels, entre deux versions publiées (`bench/replay.py`).
- Réduire le surcoût (`strace --seccomp-bpf`, bytecode conservé).
- Mode `python` pour Windows et macOS.

## À faire, par ordre de priorité

1. **Mesurer l'effet sur du vrai travail** : sessions longues, projets réels, et gêne ressentie. La
   mesure actuelle porte sur un petit projet choisi par l'auteur.
2. **Essayer les hooks sous Windows et l'extension dans Claude Desktop**, sur une vraie machine.
3. **Node sous Windows et macOS** : même principe que le mode `python`, avec un module préchargé.
4. **Dépendances plus fines** : au niveau de la fonction pour Python, afin qu'un commentaire
   ne périme plus rien. C'est la principale source de relances inutiles restante sous Linux.
5. **Étendre aux observations de l'agent** : périmer aussi « j'ai lu ce fichier » ou
   « aucun appelant trouvé » (un `grep` passé par `lapse` l'est déjà).
