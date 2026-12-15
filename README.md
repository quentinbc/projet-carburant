# Info Carburant

Application web qui montre où trouver du carburant près de chez soi, maintenant : les stations qui en ont, les 5 moins chères, la tension dans la zone, une carte et la liste complète, à partir des données officielles de l'État (France métropolitaine).

**Essayer l'application : https://info-carburant.streamlit.app/** (sans compte, sur ordinateur ou téléphone).

Projet de groupe de l'atelier « Réalisation d'un projet Python », MBA IA De Vinci Executive, 2026. Présentation le 16 décembre 2026.

## L'équipe

Le projet est découpé en modules, un par personne. Un contrat commun (`CONTRAT.md`) fixe ce que chaque module reçoit et renvoie : chacun peut travailler sur son module, seul et en même temps que les autres.

| Module | Rôle | Auteur |
| --- | --- | --- |
| `communes.py` | Recherche des communes (nom ou code postal) | Michel Blominao |
| `stations.py` | Téléchargement des stations, des prix et des ruptures | Xavier Morel |
| `correspondance.py` | Stations qui ont le carburant, tri par prix, liens carte et itinéraire | Mohamed Mehdi Atallah |
| `tension.py` | Tension sur un carburant : vert, jaune ou rouge | Mohamed Mehdi Atallah |
| `voisines.py` | Communes voisines (rayon en km) | Mohamed Mehdi Atallah |
| `app.py` | Interface de l'application (Streamlit) | Mathieu Léo |
| Orchestration | Contrat, vérificateur, tests d'assemblage, localisation, noms des stations, étude de la prévision | Quentin Blondel-Chapron |

## Lancer l'application

Il faut [uv](https://docs.astral.sh/uv/) (gestionnaire Python). Dans le dossier du projet :

```bash
uv sync
uv run streamlit run app.py
```

La première commande installe tout (une seule fois). La seconde ouvre l'application dans le navigateur.

## Contenu du dossier

| Fichier ou dossier | Rôle |
| --- | --- |
| `CONTRAT.md` | Le contrat commun entre les modules. À lire en premier. |
| `app.py` | L'application, qui appelle les modules |
| `communes.py`, `stations.py`, `correspondance.py`, `tension.py`, `voisines.py` | Les modules de l'équipe |
| `verifier_contrat.py` | Vérifie qu'un module respecte le contrat |
| `tests_assemblage/` | Les tests de l'assemblage (chaque module, puis l'application) |
| `telecharger_noms_stations.py` | Met à jour le nom des stations (OpenStreetMap) |
| `docs/` | La documentation : fonctionnement général, un guide par module, étude de la prévision |
| `etude_prediction/` | Le code et le modèle de l'étude de la prévision, retirée de l'application |
| `data/` | Données d'exemple (Bastia), noms des stations, liste des communes |
| `.streamlit/config.toml`, `logo.svg`, `logo.png` | Couleurs, polices et logo de l'application |
| `pyproject.toml`, `uv.lock` | Les bibliothèques et leurs versions |

## La documentation

- `docs/Info_Carburant_fonctionnement.pdf` : le projet, l'équipe, l'orchestration, les technologies et le fonctionnement.
- `docs/guides/` : un guide par module, avec des exemples et le code expliqué.
- `docs/Etude_prediction_penurie.pdf` : l'étude de la prévision de pénurie à 48 h, retirée de l'application (trop d'alertes fausses). Son code est dans `etude_prediction/` (voir `etude_prediction/LISEZMOI.md`).

## Vérifier et tester

```bash
uv run python verifier_contrat.py                 # le contrat, tous les modules
uv run python verifier_contrat.py tension         # un seul module
uv run python tests_assemblage/lancer_tous.py     # tous les tests (il faut internet)
```

Le vérificateur utilise les données d'exemple de Bastia (dossier `data`) : il marche sans internet et doit afficher « Tout est conforme ».

## Modifier un module

1. Lire `CONTRAT.md`.
2. Modifier son module, puis le tester tout seul : `uv run python verifier_contrat.py <module>`.
3. Tester dans l'application : `uv run streamlit run app.py`.
4. Travailler sur une branche à son nom, puis proposer ses changements (pull request) : ils sont relus avant d'être ajoutés.

Règle d'or : on ne change jamais un nom de fonction, une colonne ou une clé du contrat sans en parler d'abord au groupe, puis mettre `CONTRAT.md` à jour.

## Les données

- **Prix et ruptures** : API officielle des prix des carburants (data.economie.gouv.fr), téléchargés à la demande pour la zone cherchée, et gardés 10 minutes en mémoire.
- **Communes** : API Découpage administratif (geo.api.gouv.fr), gardées dans `communes_france.json` et `data/communes_france.json`.
- **Noms des stations** : OpenStreetMap (© contributeurs OpenStreetMap, licence ODbL), dans `data/noms_stations.json`.
- **Données d'exemple** : `data/exemple_stations.csv`, extrait réel du flux officiel du 7 octobre 2026 à 10 h 10 pour Bastia (20200 et 20600).
