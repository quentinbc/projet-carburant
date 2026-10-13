"""Module correspondance (action 6, et lien carte de l'action 8G).

Rôle : à partir du tableau de toutes les stations (renvoyé par stations.py),
garder seulement celles où le carburant demandé est disponible, les trier du
moins cher au plus cher, et ajouter un lien web vers la position de chacune.

Pourquoi pandas : le tableau des stations est un DataFrame pandas (voir
CONTRAT.md). Filtrer, trier et ajouter une colonne se font en une ligne
chacun, de façon lisible et reproductible, sans boucle à écrire à la main.

Pourquoi Google Maps pour le lien (choix du groupe) : c'est la carte que tout
le monde a déjà sur son téléphone, le lien ouvre directement l'application
avec un marqueur sur la station, sans clé d'API (format « search » officiel).
Le format OpenStreetMap, libre et sans compte, reste disponible en option.
"""

from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

import pandas as pd

# Format Google Maps « Maps URLs » : une recherche sur des coordonnées, qui
# affiche un marqueur à la position de la station. Aucune clé d'API requise.
FORMAT_LIEN_GOOGLE = "https://www.google.com/maps/search/?api=1&query={lat},{lon}"
# Option : OpenStreetMap, un marqueur (mlat/mlon) centré au zoom 17 (un quartier).
FORMAT_LIEN_OSM = "https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=17/{lat}/{lon}"
# Recherche Google Maps par texte : ouvre la fiche de la station (nom,
# horaires, avis) quand Google la connaît, là où lien_carte ne montre qu'un
# point GPS. Le texte est encodé avec quote_plus (espaces, accents, virgules).
FORMAT_RECHERCHE_GOOGLE = "https://www.google.com/maps/search/?api=1&query={requete}"
# Itinéraire Google Maps : sans point de départ, Maps part de la position
# actuelle de l'utilisateur et, sur téléphone, ouvre l'application en mode
# guidage. travelmode=driving : on y va en voiture, c'est pour faire le plein.
FORMAT_ITINERAIRE_GOOGLE = (
    "https://www.google.com/maps/dir/?api=1&destination={lat},{lon}&travelmode=driving"
)


def construire_lien_carte(lat: float, lon: float, fournisseur: str = "google") -> str:
    """Construit un lien web vers une position (latitude, longitude).

    `fournisseur` vaut "google" (Google Maps, par défaut) ou "osm" (OpenStreetMap).
    Les coordonnées sont arrondies au 100 000e de degré (environ 1 mètre),
    la précision des données officielles.
    """
    gabarit = FORMAT_LIEN_OSM if fournisseur == "osm" else FORMAT_LIEN_GOOGLE
    return gabarit.format(lat=round(float(lat), 5), lon=round(float(lon), 5))


def construire_lien_itineraire(lat: float, lon: float) -> str:
    """Construit un lien Google Maps qui lance l'itinéraire vers une position."""
    return FORMAT_ITINERAIRE_GOOGLE.format(lat=round(float(lat), 5), lon=round(float(lon), 5))


def construire_lien_station(adresse: str, cp: str, ville: str) -> str:
    """Construit un lien Google Maps qui recherche la station par son adresse.

    Exemple de requête : « Station service 37 ROUTE DU CAP, 20200 SAN-MARTINO-DI-LOTA ».
    """
    requete = f"Station service {adresse}, {cp} {ville}"
    return FORMAT_RECHERCHE_GOOGLE.format(requete=quote_plus(requete))


def filtrer(stations: pd.DataFrame, carburant: str) -> pd.DataFrame:
    """Stations où le carburant est disponible, de la moins chère à la plus chère.

    Reçoit le tableau de `charger_stations` (une ligne par station et par
    carburant) et le nom exact d'un carburant (Gazole, SP95, SP98, E10, E85, GPLc).

    Renvoie un nouveau DataFrame, avec les mêmes colonnes plus :
    - `lien_carte` : lien web vers la position de la station ;
    - `lien_station` : recherche Google Maps par adresse, qui ouvre la fiche
      de la station (enseigne, horaires, avis) quand elle existe ;
    - `lien_itineraire` : lien Google Maps qui lance le guidage vers la station,
      depuis la position actuelle de l'utilisateur ;
    - `anciennete_prix_jours` : nombre de jours écoulés depuis `maj_prix`,
      pour signaler dans l'interface un prix qui date (aucune station n'est
      retirée pour cette raison).
    """
    # 1. Seulement le carburant demandé.
    # 2. Seulement les stations où il est disponible (un prix existe et pas de
    #    rupture temporaire : c'est stations.py qui a calculé ce booléen).
    masque = (stations["carburant"] == carburant) & (stations["disponible"] == True)  # noqa: E712
    resultat = stations.loc[masque].copy()

    # 3. Tri du moins cher au plus cher. Les prix manquants (ne devrait pas
    #    arriver si disponible vaut True) partent en fin de liste.
    resultat = resultat.sort_values("prix", na_position="last")

    # 4. Lien carte construit depuis lat et lon, ligne par ligne.
    resultat["lien_carte"] = [
        construire_lien_carte(lat, lon) for lat, lon in zip(resultat["lat"], resultat["lon"])
    ]
    # Lien vers la fiche de la station, par recherche sur l'adresse.
    resultat["lien_station"] = [
        construire_lien_station(adresse, cp, ville)
        for adresse, cp, ville in zip(resultat["adresse"], resultat["cp"], resultat["ville"])
    ]
    # Lien itinéraire (pour s'y rendre), même principe.
    resultat["lien_itineraire"] = [
        construire_lien_itineraire(lat, lon) for lat, lon in zip(resultat["lat"], resultat["lon"])
    ]

    # Bonus : ancienneté du prix en jours (entier), vide si maj_prix manque.
    maintenant = datetime.now()
    maj = pd.to_datetime(resultat["maj_prix"], errors="coerce")
    resultat["anciennete_prix_jours"] = (maintenant - maj).dt.days

    return resultat.reset_index(drop=True)


if __name__ == "__main__":
    # Démonstration avec les données d'exemple de Bastia (7 octobre 2026).
    chemin = Path(__file__).parent / "data" / "exemple_stations.csv"
    exemple = pd.read_csv(
        chemin, dtype={"id": str, "cp": str}, parse_dates=["maj_prix", "rupture_debut"]
    )
    exemple["rupture_type"] = exemple["rupture_type"].fillna("")

    for carb in ["Gazole", "SP98"]:
        dispo = filtrer(exemple, carb)
        print(f"\n{carb} : {len(dispo)} station(s) disponible(s) à Bastia")
        if len(dispo):
            colonnes = ["adresse", "ville", "prix", "anciennete_prix_jours", "lien_station"]
            print(dispo[colonnes].to_string(index=False))
