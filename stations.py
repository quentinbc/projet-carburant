"""Module stations (actions 3 et 4).

Télécharge en direct, sur l'API officielle des prix des carburants, les
stations-service d'une liste de codes postaux, avec leurs prix et leurs
ruptures de stock (voir CONTRAT.md pour le format exact attendu).
"""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests

# Dataset officiel, gratuit et sans clé, mis à jour toutes les 10 minutes.
URL_BASE = (
    "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
    "prix-des-carburants-en-france-flux-instantane-v2"
)
URL_EXPORT = f"{URL_BASE}/exports/json"

# Au-delà de ce délai, on abandonne la requête plutôt que d'attendre indéfiniment.
DELAI_MAX_SECONDES = 15

# Le flux garde des ruptures "temporaires" jamais refermées, parfois vieilles
# de plusieurs années : au-delà de ce nombre de jours, on les ignore pour ne
# pas déclarer une station à sec, ou une ville en tension, à tort.
RUPTURE_PERIMEE_JOURS = 30

CARBURANTS_DU_CONTRAT = {"Gazole", "SP95", "SP98", "E10", "E85", "GPLc"}

COLONNES_DU_CONTRAT = [
    "id", "adresse", "ville", "cp", "lat", "lon", "carburant", "prix",
    "maj_prix", "disponible", "rupture_type", "rupture_debut",
    "automate_24_24", "horaires",
]

JOURS_ABREGES = {
    "Lundi": "Lun", "Mardi": "Mar", "Mercredi": "Mer", "Jeudi": "Jeu",
    "Vendredi": "Ven", "Samedi": "Sam", "Dimanche": "Dim",
}


def _interroger_api(url: str, parametres: dict | None = None) -> dict:
    """Appelle l'API et renvoie le JSON, avec un message clair en cas de panne réseau."""
    try:
        reponse = requests.get(url, params=parametres, timeout=DELAI_MAX_SECONDES)
        reponse.raise_for_status()
    except requests.exceptions.RequestException as erreur:
        raise RuntimeError(
            "Impossible de contacter l'API des prix des carburants "
            "(data.economie.gouv.fr). Vérifiez votre connexion internet."
        ) from erreur
    return reponse.json()


def _en_liste(valeur: dict | list | None) -> list[dict]:
    """L'API renvoie tantôt un objet seul, tantôt une liste d'objets : on uniformise."""
    if not valeur:
        return []
    if isinstance(valeur, dict):
        return [valeur]
    return valeur


def _parser_prix(prix_brut: str | None) -> dict[str, tuple[float, str]]:
    """Décode le champ JSON 'prix' en {carburant: (prix, date_maj_texte)}."""
    if not prix_brut:
        return {}
    return {
        entree["@nom"]: (float(entree["@valeur"]), entree["@maj"])
        for entree in _en_liste(json.loads(prix_brut))
    }


def _parser_rupture(rupture_brute: str | None, maintenant: datetime) -> dict[str, tuple[str, str]]:
    """Décode le champ JSON 'rupture' en {carburant: (type_rupture, date_debut)}.

    Une rupture "temporaire" plus vieille que RUPTURE_PERIMEE_JOURS est
    ignorée (traitée comme si le carburant n'était plus en rupture) : le
    flux officiel ne referme pas toujours ces ruptures à temps.
    """
    if not rupture_brute:
        return {}
    resultat = {}
    for entree in _en_liste(json.loads(rupture_brute)):
        type_rupture, debut = entree["@type"], entree["@debut"]
        if type_rupture == "temporaire" and debut:
            age_jours = (maintenant - datetime.fromisoformat(debut)).days
            if age_jours > RUPTURE_PERIMEE_JOURS:
                continue  # rupture périmée : on l'ignore
        resultat[entree["@nom"]] = (type_rupture, debut)
    return resultat


def _parser_horaires(horaires_bruts: str | None, automate_24_24: bool) -> str:
    """Transforme le champ JSON 'horaires' en texte lisible, par exemple
    'Lun 07:00-20:00; Mar 07:00-20:00'. À défaut d'horaires détaillés
    (seules 42 % des stations en ont), on se rabat sur l'automate ou
    sur 'Non renseigné'."""
    if not horaires_bruts:
        return "24/24 (automate)" if automate_24_24 else "Non renseigné"

    morceaux = []
    for jour in _en_liste(json.loads(horaires_bruts).get("jour")):
        if jour.get("@ferme") == "1":
            continue
        nom_jour = JOURS_ABREGES.get(jour.get("@nom", ""), jour.get("@nom", ""))
        for creneau in _en_liste(jour.get("horaire")):
            ouverture = creneau.get("@ouverture", "").replace(".", ":")
            fermeture = creneau.get("@fermeture", "").replace(".", ":")
            if ouverture and fermeture:
                morceaux.append(f"{nom_jour} {ouverture}-{fermeture}")

    if morceaux:
        return "; ".join(morceaux)
    return "24/24 (automate)" if automate_24_24 else "Non renseigné"


def _lignes_station(enregistrement: dict, maintenant: datetime) -> list[dict]:
    """Construit, pour une station de l'API, une ligne par carburant qu'elle
    vend réellement (contrat : une ligne par station ET par carburant)."""
    prix_par_carburant = _parser_prix(enregistrement.get("prix"))
    rupture_par_carburant = _parser_rupture(enregistrement.get("rupture"), maintenant)
    automate = enregistrement.get("horaires_automate_24_24") == "Oui"
    horaires = _parser_horaires(enregistrement.get("horaires"), automate)
    position = enregistrement.get("geom") or {}

    # Un carburant apparaît s'il a un prix, ou s'il est en rupture temporaire
    # (la station le vend normalement, mais est à sec en ce moment).
    # Une rupture "definitive" (la station ne le vend plus) ne crée pas de ligne.
    carburants_a_garder = set(prix_par_carburant) | {
        carburant for carburant, (type_rupture, _) in rupture_par_carburant.items()
        if type_rupture == "temporaire"
    }

    lignes = []
    for carburant in carburants_a_garder & CARBURANTS_DU_CONTRAT:
        prix_maj = prix_par_carburant.get(carburant)
        type_rupture, debut_rupture = rupture_par_carburant.get(carburant, ("", ""))
        lignes.append({
            "id": str(enregistrement["id"]),
            "adresse": enregistrement.get("adresse", ""),
            "ville": enregistrement.get("ville", ""),
            "cp": str(enregistrement["cp"]),
            "lat": position.get("lat"),
            "lon": position.get("lon"),
            "carburant": carburant,
            "prix": prix_maj[0] if prix_maj else None,
            "maj_prix": prix_maj[1] if prix_maj else None,
            "disponible": bool(prix_maj) and type_rupture != "temporaire",
            "rupture_type": type_rupture if type_rupture == "temporaire" else "",
            "rupture_debut": debut_rupture or None,
            "automate_24_24": automate,
            "horaires": horaires,
        })
    return lignes


def charger_stations(codes_postaux: list[str]) -> pd.DataFrame:
    """Télécharge en direct les stations de ces codes postaux, avec prix et
    ruptures, et renvoie le tableau pandas décrit dans CONTRAT.md : une ligne
    par station et par carburant.

    Les codes qui ne sont pas 5 chiffres sont ignorés : ça évite d'envoyer
    à l'API un texte qui ne serait pas un vrai code postal, et ça couvre
    aussi le cas d'une liste vide (aucun appel réseau n'est alors fait)."""
    codes_postaux = [cp for cp in codes_postaux if cp.isdigit() and len(cp) == 5]

    lignes = []
    if codes_postaux:
        condition_cp = ", ".join(f'"{cp}"' for cp in codes_postaux)
        donnees = _interroger_api(URL_EXPORT, {"where": f"cp in ({condition_cp})"})
        maintenant = datetime.now(ZoneInfo("Europe/Paris")).replace(tzinfo=None)
        for enregistrement in donnees:
            lignes.extend(_lignes_station(enregistrement, maintenant))

    df = pd.DataFrame(lignes, columns=COLONNES_DU_CONTRAT)
    df["maj_prix"] = pd.to_datetime(df["maj_prix"])
    df["rupture_debut"] = pd.to_datetime(df["rupture_debut"])
    df["disponible"] = df["disponible"].astype(bool)
    df["automate_24_24"] = df["automate_24_24"].astype(bool)
    return df


def derniere_mise_a_jour() -> datetime:
    """Renvoie l'heure de mise à jour des données, heure de Paris."""
    meta = _interroger_api(URL_BASE)["metas"]["default"]
    date_utc = datetime.fromisoformat(meta["data_processed"])
    return date_utc.astimezone(ZoneInfo("Europe/Paris")).replace(tzinfo=None)


if __name__ == "__main__":
    stations_bastia = charger_stations(["20200", "20600"])
    print(stations_bastia.head())
    print(f"\n{len(stations_bastia)} lignes station/carburant pour Bastia")
    print("Dernière mise à jour :", derniere_mise_a_jour())
