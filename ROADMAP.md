# Feuille de route

Par ordre de priorité.

1. **Valider l'idée sur de vraies sessions d'agents.**
   - Fait : à quelle fréquence un résultat est-il périmé ? Environ un tour sur dix en usage réel,
     0,3 % quand la consigne impose de retester ([mesure](docs/ANALYSE.md#6-le-problème-est-il-fréquent-)).
   - **Reste à faire** : le hook change-t-il le comportement, et gêne-t-il ? Il faut de vraies
     sessions avec et sans `lapse`. Sans cette mesure, le reste attend.
2. **Élargir le banc** à des dépôts réels et à des mutations que l'auteur n'a pas choisies
   (historique git : rejouer des commits et comparer à la vérité terrain).
3. **Réduire le surcoût** : filtrage `seccomp-bpf` (`strace --seccomp-bpf`), cache de hachage.
4. **Dépendances plus fines** : au niveau de la fonction pour Python, afin qu'un commentaire
   ne périme plus rien.
5. **Autres langages** : vérifier Node, Go, Rust (leurs caches peuvent rendre le mode prudent
   trop bruyant). Non testés à ce jour.
6. **Étendre aux observations de l'agent** : périmer aussi « j'ai lu ce fichier » ou
   « aucun appelant trouvé » (un `grep` passé par `lapse` l'est déjà).
7. **Windows et macOS : observer au lieu de tout photographier** (ETW, `fs_usage`), et essayer
   l'extension dans Claude Desktop sur une vraie machine.
