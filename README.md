# Projet carburant : kit de travail en modules

Kit préparé le 7 octobre 2026. Chacun code son module de son côté, puis on assemble tout sur le poste de Quentin.

L'application fonctionne déjà avec des modules provisoires : chacun remplace le sien, et l'app s'améliore au fur et à mesure.

## Contenu du dossier

| Fichier | Rôle |
| --- | --- |
| CONTRAT.md | Le contrat commun : noms de fonctions, entrées, sorties. À lire en premier. |
| app.py | L'interface Streamlit qui appelle tous les modules |
| communes.py, stations.py, correspondance.py, tension.py | Les modules, en version provisoire. Chacun remplace le sien. |
| verifier_contrat.py | Vérifie qu'un module respecte le contrat |
| data/ | Données d'exemple figées (Bastia, 7 octobre 2026) |
| pyproject.toml | Les bibliothèques du projet, pour uv |

## Qui fait quoi

| Module | Actions | Prompt | Volontaire | Choisi |
| --- | --- | --- | --- | --- |
| communes.py | 1, et 13 en phase 2 | prompts/01_communes.md |  |  |
| stations.py | 3 et 4 | prompts/02_stations.md |  |  |
| correspondance.py | 6 et 8G | prompts/03_correspondance.md |  |  |
| tension.py | 7 | prompts/04_tension.md |  |  |
| modele.py et entrainer_modele.py | 9 | retiré, voir l'étude (docs/Etude_prediction_penurie.pdf) | Quentin |  |
| app.py | 2 et 8 | prompts/06_interface.md |  |  |
| suivi_maj.py (optionnel) | 5 | prompts/07_suivi_maj.md |  |  |
| Assemblage | 10 | ce fichier | Quentin |  |

## Installation (une fois)

Il faut uv (gestionnaire Python). Dans le dossier du projet :

```bash
uv sync
uv run python verifier_contrat.py
uv run streamlit run app.py
```

Au départ, le vérificateur affiche 6 erreurs : elles concernent correspondance.py et tension.py, encore provisoires. C'est normal.

## Comment travailler sur son module

1. Copier tout le dossier sur son ordinateur.
2. Ouvrir son IA (Claude, ChatGPT…) et lui donner : le prompt de son module, CONTRAT.md, son fichier provisoire et data/exemple_stations.csv.
3. Lire et comprendre le code proposé : il faudra l'expliquer au professeur.
4. Tester : `uv run python verifier_contrat.py <module>`, par exemple `uv run python verifier_contrat.py tension`. Il faut obtenir « Tout est conforme ».
5. Tester aussi dans l'app : `uv run streamlit run app.py`.
6. Envoyer son fichier .py à Quentin (Teams ou GitHub), avec deux lignes sur ses choix.

Règle d'or : on ne change jamais un nom de fonction, une colonne ou une clé du contrat sans en parler au groupe.

## Assemblage sur le poste de Quentin

1. Remplacer chaque fichier provisoire par la version reçue.
2. Lancer `uv run python verifier_contrat.py` : tout doit être conforme.
3. Lancer `uv run streamlit run app.py` et tester Bastia, une grande ville, un code postal inconnu.
4. En cas d'erreur, le vérificateur indique le module et la vérification en défaut : on la renvoie à la personne concernée.

## Données d'exemple

`data/exemple_stations.csv` est un extrait réel du flux officiel du 7 octobre 2026 à 10 h 10, pour Bastia (20200 et 20600). Il permet de coder sans dépendre des autres ni d'internet. Dans cet extrait : 15 stations sur 15 ont du gazole, 0 sur 2 a du SP98.
