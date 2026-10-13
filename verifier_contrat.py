"""Vérifie qu'un module respecte le contrat commun (voir CONTRAT.md).

Usage :
    uv run python verifier_contrat.py            # vérifie tous les modules
    uv run python verifier_contrat.py tension    # vérifie un seul module

Chaque module est vérifié avec les données d'exemple de Bastia (dossier data).
"""

import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

CARBURANTS = {"Gazole", "SP95", "SP98", "E10", "E85", "GPLc"}
COULEURS = {"vert", "jaune", "rouge"}
COLONNES_STATIONS = [
    "id", "adresse", "ville", "cp", "lat", "lon", "carburant", "prix",
    "maj_prix", "disponible", "rupture_type", "rupture_debut",
    "automate_24_24", "horaires",
]
erreurs = 0


def controle(condition: bool, message: str) -> None:
    """Affiche OK ou ERREUR pour une vérification."""
    global erreurs
    if condition:
        print(f"  OK      {message}")
    else:
        erreurs += 1
        print(f"  ERREUR  {message}")


def exemple_stations() -> pd.DataFrame:
    """Les données d'exemple figées, lues directement (sans passer par stations.py)."""
    df = pd.read_csv(
        Path(__file__).parent / "data" / "exemple_stations.csv",
        dtype={"id": str, "cp": str},
        parse_dates=["maj_prix", "rupture_debut"],
    )
    df["rupture_type"] = df["rupture_type"].fillna("")
    return df


def verifier_communes() -> None:
    import communes
    print("communes.py")
    c = communes.chercher_commune("Bastia")
    controle(isinstance(c, dict), "chercher_commune('Bastia') renvoie un dictionnaire")
    if isinstance(c, dict):
        for cle in ["nom", "code_insee", "codes_postaux", "code_departement", "lat", "lon"]:
            controle(cle in c, f"clé '{cle}' présente")
        controle(sorted(c.get("codes_postaux", [])) == ["20200", "20600"], "codes postaux de Bastia : 20200 et 20600")
        controle(c.get("code_departement") == "2B", "département de Bastia : 2B")
        controle(isinstance(c.get("lat"), float) and isinstance(c.get("lon"), float), "lat et lon sont des nombres décimaux")
    c2 = communes.chercher_commune("20600")
    controle(isinstance(c2, dict) and c2.get("nom") == "Bastia", "chercher_commune('20600') trouve Bastia")
    controle(communes.chercher_commune("zzzzzz") is None, "une ville inconnue renvoie None")
    if hasattr(communes, "communes_voisines") and isinstance(c, dict):
        v = communes.communes_voisines(c, 10)
        controle(isinstance(v, list), "communes_voisines renvoie une liste (phase 2)")
        if v:
            controle(all({"nom", "codes_postaux", "distance_km"} <= set(x) for x in v), "chaque voisine a nom, codes_postaux, distance_km")


def verifier_stations() -> None:
    import stations
    print("stations.py")
    df = stations.charger_stations(["20200", "20600"])
    controle(isinstance(df, pd.DataFrame), "charger_stations renvoie un DataFrame pandas")
    controle(list(df.columns) == COLONNES_STATIONS, "colonnes exactes et dans l'ordre du contrat")
    controle(len(df) > 0, "au moins une station trouvée pour Bastia")
    if len(df):
        controle(df["cp"].isin(["20200", "20600"]).all(), "seulement les codes postaux demandés")
        controle(df["carburant"].isin(CARBURANTS).all(), "noms de carburant conformes")
        controle(df["disponible"].dtype == bool, "colonne disponible en booléen")
        controle(pd.api.types.is_datetime64_any_dtype(df["maj_prix"]), "maj_prix en date")
        controle(df["lat"].between(41, 51.5).all() and df["lon"].between(-5.5, 10).all(), "positions en degrés, en France métropolitaine")
        controle(set(df["rupture_type"]) <= {"", "temporaire"}, "pas de rupture définitive (carburant plus vendu) dans le résultat")
        controle(not (df["disponible"] & (df["rupture_type"] == "temporaire")).any(), "une station en rupture n'est pas disponible")
    controle(isinstance(stations.derniere_mise_a_jour(), datetime), "derniere_mise_a_jour renvoie une date")


def verifier_correspondance() -> None:
    import correspondance
    print("correspondance.py")
    res = correspondance.filtrer(exemple_stations(), "Gazole")
    controle(isinstance(res, pd.DataFrame), "filtrer renvoie un DataFrame pandas")
    controle("lien_carte" in res.columns, "colonne lien_carte ajoutée")
    controle(len(res) == 15, "15 stations au gazole disponibles à Bastia dans l'exemple")
    controle((res["carburant"] == "Gazole").all(), "seulement le carburant demandé")
    controle(res["disponible"].all(), "seulement les stations disponibles")
    controle(res["prix"].is_monotonic_increasing, "trié du moins cher au plus cher")
    controle(res["lien_carte"].astype(str).str.startswith("http").all(), "chaque station a un lien carte")
    controle(len(correspondance.filtrer(exemple_stations(), "SP98")) == 0, "aucune station SP98 disponible dans l'exemple")


def verifier_tension() -> None:
    import tension
    print("tension.py")
    t = tension.calculer_tension(exemple_stations(), "Gazole")
    controle(isinstance(t, dict), "calculer_tension renvoie un dictionnaire")
    for cle in ["nb_disponibles", "nb_total", "taux_rupture", "couleur"]:
        controle(cle in t, f"clé '{cle}' présente")
    controle(t.get("nb_total") == 15 and t.get("nb_disponibles") == 15, "gazole à Bastia : 15 disponibles sur 15")
    controle(t.get("couleur") == "vert", "gazole à Bastia : vert")
    t2 = tension.calculer_tension(exemple_stations(), "SP98")
    controle(t2.get("nb_total") == 2 and t2.get("nb_disponibles") == 0, "SP98 à Bastia : 0 disponible sur 2")
    controle(t2.get("taux_rupture") == 1.0 and t2.get("couleur") == "rouge", "SP98 à Bastia : taux 1.0, rouge")
    t3 = tension.calculer_tension(exemple_stations(), "E85")
    controle(t3.get("couleur") in COULEURS, "la couleur est vert, jaune ou rouge")


VERIFS = {
    "communes": verifier_communes,
    "stations": verifier_stations,
    "correspondance": verifier_correspondance,
    "tension": verifier_tension,
}

if __name__ == "__main__":
    choix = sys.argv[1:] or list(VERIFS)
    for nom in choix:
        try:
            VERIFS[nom]()
        except Exception as exc:  # le module plante : on le signale sans arrêter les autres
            erreurs += 1
            print(f"  ERREUR  le module {nom} plante : {exc!r}")
    print(f"\n{'Tout est conforme.' if erreurs == 0 else f'{erreurs} erreur(s) à corriger.'}")
    sys.exit(1 if erreurs else 0)
