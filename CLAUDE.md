# lapse

Répondre en français. Ne présenter comme fait que ce qui a été vérifié.

## À chaque version

Une version qui arrive sur `main` est publiée toute seule (`.github/workflows/release.yml`). Dans la même PR :

1. Changer le numéro dans `.claude-plugin/plugin.json`, `mcpb/manifest.json`, `pyproject.toml` et `src/lapse/__init__.py`.
2. Ajouter au `CHANGELOG.md` une section `## X.Y.Z (date)` : ce sont les notes publiées.
3. Relire le `README.md` : ce que fait `lapse`, ses limites, et les mesures. Dire de quelle version date chaque mesure,
   et garder les résultats bruts dans `bench/*.txt`. Ne pas reprendre un chiffre qui n'a pas été remesuré.
4. Mettre à jour `ROADMAP.md`, et la description courte du dépôt (encadré « About ») si l'outil a changé.
