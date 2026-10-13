# Contrat commun entre les modules

Ce fichier fixe les noms de fonctions, ce qu'elles reçoivent et ce qu'elles renvoient.
Chacun peut coder son module comme il veut à l'intérieur, mais ne change jamais ce qui est écrit ici.
Si un changement est nécessaire, on en parle d'abord au groupe, puis on met ce fichier à jour.

Règles communes :

- Python 3.12 ou plus, bibliothèques autorisées : pandas, requests, streamlit, scikit-learn, joblib, et la bibliothèque standard.
- Heures : heure de Paris, sans fuseau horaire.
- Noms de carburant, écrits exactement ainsi : Gazole, SP95, SP98, E10, E85, GPLc.
- Couleurs de tension, écrites exactement ainsi : vert, jaune, rouge.
- Positions : latitude et longitude en degrés décimaux (exemple : 42.6861 et 9.424).
- On peut ajouter des colonnes ou des clés en plus. On ne retire et on ne renomme jamais celles du contrat.

## communes.py (actions 1 et 13)

```python
def chercher_commune(texte: str) -> dict | None
```

Reçoit un nom de ville ou un code postal. Renvoie None si rien n'est trouvé, sinon :

```python
{"nom": "Bastia", "code_insee": "2B033", "codes_postaux": ["20200", "20600"],
 "code_departement": "2B", "lat": 42.6861, "lon": 9.424}
```

`lat` et `lon` sont le centre de la commune.

```python
def communes_voisines(commune: dict, rayon_km: float) -> list[dict]   # phase 2, optionnel
```

Reçoit le dictionnaire d'une commune et un rayon. Renvoie la liste des communes du rayon, la commune elle-même exclue, chacune avec au moins `nom`, `codes_postaux` et `distance_km`.

## stations.py (actions 3 et 4)

```python
def charger_stations(codes_postaux: list[str]) -> pd.DataFrame
def derniere_mise_a_jour() -> datetime
```

`charger_stations` renvoie une ligne par station et par carburant, avec exactement ces colonnes, dans cet ordre :

| Colonne | Type | Contenu |
| --- | --- | --- |
| id | texte | Identifiant officiel de la station |
| adresse | texte | Adresse |
| ville | texte | Ville telle qu'écrite par la station |
| cp | texte | Code postal sur 5 caractères |
| lat, lon | décimal | Position en degrés |
| carburant | texte | Gazole, SP95, SP98, E10, E85 ou GPLc |
| prix | décimal | Prix en euros par litre, vide si aucun prix |
| maj_prix | date | Date et heure du prix |
| disponible | booléen | True si un prix existe et qu'il n'y a pas de rupture temporaire |
| rupture_type | texte | "temporaire" ou "" (vide) |
| rupture_debut | date | Début de la rupture, vide sinon |
| automate_24_24 | booléen | True si la station a un automate 24/24 |
| horaires | texte | Exemple : "Lun 07:00-19:00; Mar 07:00-19:00", ou "24/24 (automate)", ou "Non renseigné" |

Les carburants en rupture « définitive » ne sont pas renvoyés : la station ne les vend plus.

Une rupture « temporaire » commencée il y a plus de 30 jours est ignorée, comme si elle n'existait pas : le flux officiel ne referme pas toujours ces ruptures (certaines datent de plusieurs années). Si le carburant n'a pas de prix, la ligne n'est pas renvoyée ; s'il a un prix, il est disponible. Décision du groupe du 7 octobre 2026.

`derniere_mise_a_jour` renvoie la date et l'heure de mise à jour des données, heure de Paris.

## correspondance.py (actions 6 et 8G)

```python
def filtrer(stations: pd.DataFrame, carburant: str) -> pd.DataFrame
```

Reçoit le tableau de `charger_stations` et un carburant. Renvoie seulement les lignes de ce carburant où `disponible` vaut True, triées du moins cher au plus cher, avec une colonne en plus : `lien_carte`, un lien web vers la position de la station.

## tension.py (action 7)

```python
def calculer_tension(stations: pd.DataFrame, carburant: str) -> dict
```

Reçoit le tableau de `charger_stations` et un carburant. Renvoie :

```python
{"nb_disponibles": 15, "nb_total": 15, "taux_rupture": 0.0, "couleur": "vert"}
```

- `nb_total` : stations qui vendent ce carburant dans le tableau.
- `nb_disponibles` : parmi elles, celles où il est disponible.
- `taux_rupture` : 1 - nb_disponibles / nb_total, entre 0 et 1, et 0.0 si nb_total vaut 0.
- `couleur` : vert sous 0.05, jaune de 0.05 à moins de 0.20, rouge à 0.20 ou plus. Ces seuils viennent des crises de 2010, 2016 et 2022.

## modele.py (action 9)

Retiré : prévision trop peu fiable (82 % d'alertes fausses), voir docs/Etude_prediction_penurie.pdf

## Données d'exemple (dossier data)

- `exemple_stations.csv` : extrait figé du flux officiel du 7 octobre 2026 à 10 h 10, codes postaux 20200 et 20600 (Bastia), au format du contrat. 38 lignes.
- `exemple_communes.json` : Bastia, au format de `chercher_commune`.
- `exemple_meta.json` : l'heure de mise à jour de l'extrait.

Dans cet extrait : 15 stations sur 15 ont du gazole, 0 sur 2 a du SP98. Le vérificateur s'en sert.
