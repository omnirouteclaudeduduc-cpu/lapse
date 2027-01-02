# Journal des versions

## 0.5.2 (02/01/2027)

- S'il ne reste aucun test dans le projet (`pytest` ou `unittest`, code de sortie 5), le plugin ne le prend
  plus pour un échec à corriger : il poussait Claude à ajouter un test sans attendre votre réponse.

## 0.5.1 (02/01/2027)

- Si vous demandez de ne pas lancer les tests, ou si vous refusez la commande, le plugin n'insiste plus.
- Windows : la commande donnée pour un environnement `.venv` marche aussi dans Git Bash.
- Après `/clear` ou un résumé de la conversation, la commande de test est redonnée.

## 0.5.0 (02/01/2027)

- Le plugin donne la commande de test avec la demande : Claude lance les tests dans la même réponse que
  sa dernière modification. Surcoût moyen : 7 % avec Sonnet (15 % avant), 15 % avec Haiku (25 % avant).

## 0.4.0 (02/01/2027)

- Le plugin donne à Claude la commande de test du projet dès la première modification : moins
  d'allers-retours, donc moins de temps et de coût.
- Il se tait si le projet n'a pas de test ou si seuls des commentaires Python ont changé.
- Dans un dépôt Git, il voit aussi les sources réécrites par un script lancé dans le terminal.
- Il reconnaît bien plus de commandes de test : Django, `tox`, `nox`, `poetry run`, Gradle et Maven sous
  Windows, `docker compose run`, `python run_tests.py`, PHP, Ruby, CMake…
- Un échec masqué par `| tail` est reconnu pour une vingtaine d'outils de plus (`unittest`, Go, Rust,
  Gradle, Maven, .NET, PHP, Ruby…) ; il passait pour une réussite.
- Dans un projet à plusieurs langages ou plusieurs paquets, un test ne valide que les parties qu'il
  couvre, et Claude reçoit la commande de chacune.
- Dans un dépôt à plusieurs paquets, il rappelle de tester aussi ceux qui utilisent le paquet modifié.
- Des tests trop longs que Claude Code bascule en arrière-plan ne passent plus pour une réussite : leur
  résultat est relu à la fin du tour.
- Les projets rangés sous `/var` ou `/tmp` sont suivis.
- Modifier un commentaire Python ne périme plus un résultat.
- Mode `python` : reste précis avec `numpy`, `pandas`, `psutil` et d'autres modules compilés.
- Mode `observe` : un test qui réécrit un fichier à l'identique est certifié à la seconde exécution.

## 0.3.0 (01/01/2027)

- Le plugin repère seul les modifications de code et les vérifications lancées par Claude.
- Le hook `Stop` ne bloque plus : il demande une fois à Claude de revérifier et de corriger.
  `lapse check --hook` renvoie donc toujours 0, avec sa demande en JSON.
- Mode `python` pour Windows et macOS : seul ce que Python a ouvert périme le résultat.
- Mode `observe` nettement plus rapide.
- Go : les compteurs d'usage ne rendent plus chaque résultat périmé.
- Mesures : `bench/sessions.py`, `bench/turns.py`, `bench/replay.py`, `bench/effect.py`.

## 0.2.0 (31/12/2026)

- Plugin Claude (outils, skill, hook `Stop`) et extension Claude Desktop (`.mcpb`).
- Serveur MCP, sans dépendance.
- Windows et macOS, en mode `snapshot` (plus prudent, moins fin).
- `--ignore` pour écarter des journaux ou des fichiers de build.

## 0.1.0 (31/12/2026)

- Première version : `run`, `check`, `forget` sous Linux avec `strace`.
