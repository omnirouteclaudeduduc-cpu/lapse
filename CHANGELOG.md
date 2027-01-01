# Journal des versions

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
