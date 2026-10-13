"""Télécharge le nom des stations-service de France depuis OpenStreetMap.

Le flux officiel des prix ne donne pas le nom des stations (« Esso »,
« E.Leclerc »...). OpenStreetMap les a, et la plupart des stations y portent
l'identifiant officiel (étiquette ref:FR:prix-carburants) : on peut donc
relier les deux sans se tromper.

Résultat : data/noms_stations.json, un dictionnaire identifiant -> nom, lu par
app.py. À relancer de temps en temps (une fois par mois suffit) :
    uv run python telecharger_noms_stations.py
Il faut internet ; le téléchargement prend environ une minute.
Données © contributeurs OpenStreetMap, licence ODbL (citer la source).
"""

import json
import sys
from datetime import date
from pathlib import Path

import requests

URLS_OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
FICHIER = Path(__file__).parent / "data" / "noms_stations.json"
REQUETE = (
    "[out:json][timeout:180];"
    'area["ISO3166-1"="FR"][admin_level=2]->.france;'
    'nwr["amenity"="fuel"]["ref:FR:prix-carburants"](area.france);'
    "out tags;"
)


def telecharger():
    """Interroge OpenStreetMap ; essaie le second serveur si le premier refuse."""
    for url in URLS_OVERPASS:
        print(f"Téléchargement depuis {url}…")
        try:
            reponse = requests.post(url, data={"data": REQUETE}, timeout=240,
                                    headers={"User-Agent": "projet-carburant (MBA)"})
            reponse.raise_for_status()
            return reponse.json()["elements"]
        except (requests.RequestException, ValueError, KeyError) as erreur:
            print(f"  échec : {erreur}")
    sys.exit("Aucun serveur OpenStreetMap n'a répondu. Réessayez plus tard.")


noms = {}
for element in telecharger():
    etiquettes = element.get("tags", {})
    nom = etiquettes.get("name") or etiquettes.get("brand")
    if not nom:
        continue
    # Une même station OSM peut porter plusieurs identifiants : « 1;2 ».
    for identifiant in etiquettes["ref:FR:prix-carburants"].split(";"):
        noms[identifiant.strip()] = nom

FICHIER.parent.mkdir(exist_ok=True)
FICHIER.write_text(
    json.dumps({"date": date.today().isoformat(), "noms": noms}, ensure_ascii=False),
    encoding="utf-8",
)
print(f"{len(noms)} noms enregistrés dans {FICHIER}")
