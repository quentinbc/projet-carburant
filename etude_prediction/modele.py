"""Module modèle de prédiction (action 9) : risque de pénurie d'ici 48 heures.

Fonction du contrat (CONTRAT.md) :
    predire_risque(code_departement, carburant) -> {"probabilite", "couleur", "horizon_h", ...}

Comment ça marche, en direct :
1. On télécharge le flux officiel de toute la France (data.economie.gouv.fr, environ
   4 Mo, gardé 10 minutes en mémoire) : pour chaque station, prix et ruptures en cours.
2. On calcule les 3 indices du modèle, comme à l'entraînement (« photo » du moment) :
   part des stations à sec dans le département, en France et chez les voisins (120 km).
   Les stations au prix bloqué (ruée sur les prix bas) sont mises à part : la prédiction
   porte sur la disponibilité réelle du carburant (décision du groupe du 07/10/2026).
3. Le modèle (régression logistique calibrée, models/modele_risque.joblib, produit par
   entrainer_modele.py) donne la probabilité d'un rouge (>= 20 % de stations à sec) d'ici 48 h.
   S'il est absent, une règle simple prend le relais au lieu de planter.

Clés ajoutées au contrat (autorisé : on peut ajouter des clés) : prediction_possible,
message, methode, taux_rupture_jour, couleur_jour, nb_stations, nb_a_sec,
taux_national, taux_voisins.
Fonctions en plus, proposées au groupe : tension_prix_bas et stations_prix_bloque.
"""

import math
import time
from pathlib import Path

import joblib
import pandas as pd
import requests

URL_FLUX = ("https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
            "prix-des-carburants-en-france-flux-instantane-v2/exports/json")
DELAI_RESEAU = (5, 30)        # 5 s pour se connecter, 30 s pour recevoir
DUREE_CACHE_S = 600           # le flux officiel change toutes les 10 minutes environ
FICHIER_MODELE = Path(__file__).parent / "models" / "modele_risque.joblib"

# Groupes de carburants interchangeables (comme à l'entraînement).
GROUPE_DU_CARBURANT = {"Gazole": "gazole", "SP95": "essence", "E10": "essence", "SP98": "essence"}
CARBURANTS_DU_GROUPE = {"gazole": ["gazole"], "essence": ["sp95", "e10", "sp98"]}
NOM_CONTRAT = {"gazole": "Gazole", "sp95": "SP95", "e10": "E10", "sp98": "SP98"}  # préfixe du flux -> nom du contrat
CHAMPS_FLUX = ["id", "code_departement", "latitude", "longitude"] + [
    f"{carburant}_{champ}" for carburant in ["gazole", "sp95", "e10", "sp98"]
    for champ in ["prix", "rupture_type", "rupture_debut"]
]

DEPARTEMENTS = [f"{numero:02d}" for numero in range(1, 96) if numero != 20] + ["2A", "2B"]
MIN_STATIONS = 20             # en dessous, le taux d'un département n'est pas fiable
DUREE_MAX_RUPTURE_J = 30      # rupture plus ancienne : ignorée (décision du groupe du 07/10/2026)
RAYON_VOISINS_KM = 120
SEUILS_TENSION = (0.05, 0.20)  # mêmes seuils que tension.py : jaune puis rouge

# Valeurs mesurées par entrainer_modele.py le 08/10/2026 (années 2010 à 2025),
# utilisées si le fichier du modèle manque.
REGLE_SECOURS = {"seuil": 0.07, "contexte": 0.03,
                 "probabilite_si_alerte": 0.42, "probabilite_sinon": 0.0003}
SEUILS_COULEUR = {"jaune": 0.02, "rouge": 0.3}

_cache_flux = {"heure": 0.0, "donnees": None}
_cache_modele = {"charge": False, "contenu": None}


# --- Données en direct -----------------------------------------------------------


def charger_flux() -> pd.DataFrame | None:
    """Flux officiel de toute la France, ou None si l'API ne répond pas.

    Gardé 10 minutes en mémoire : l'app peut appeler predire_risque plusieurs fois
    sans retélécharger.
    """
    if _cache_flux["donnees"] is not None and time.time() - _cache_flux["heure"] < DUREE_CACHE_S:
        return _cache_flux["donnees"]
    try:
        reponse = requests.get(URL_FLUX, params={"select": ",".join(CHAMPS_FLUX)}, timeout=DELAI_RESEAU)
        reponse.raise_for_status()
        flux = pd.DataFrame(reponse.json())
    except (requests.RequestException, ValueError) as erreur:
        print(f"modele.py : le flux officiel ne répond pas ({erreur})")
        return None
    flux = flux[flux["code_departement"].isin(DEPARTEMENTS)].copy()
    flux["id"] = flux["id"].astype(str)
    _cache_flux.update(heure=time.time(), donnees=flux)
    return flux


def charger_modele() -> dict | None:
    """Contenu de models/modele_risque.joblib, ou None s'il est absent ou illisible."""
    if not _cache_modele["charge"]:
        try:
            _cache_modele["contenu"] = joblib.load(FICHIER_MODELE)
        except Exception as erreur:  # fichier absent, abîmé, ou version de scikit-learn différente
            print(f"modele.py : modèle non chargé ({erreur!r}), règle de secours utilisée")
            _cache_modele["contenu"] = None
        _cache_modele["charge"] = True
    return _cache_modele["contenu"]


def rupture_recente(flux: pd.DataFrame, carburant: str) -> pd.Series:
    """True si le carburant est en rupture temporaire commencée il y a 30 jours au plus."""
    debut = pd.to_datetime(flux[f"{carburant}_rupture_debut"], utc=True, errors="coerce")
    limite = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=DUREE_MAX_RUPTURE_J)
    return (flux[f"{carburant}_rupture_type"] == "temporaire") & (debut >= limite)


def prix_bloque_du_jour(flux: pd.DataFrame, carburant: str) -> float | None:
    """Prix bloqué d'un carburant aujourd'hui, ou None s'il n'y en a pas.

    Critère mesuré le 07/10/2026 : le prix exact le plus fréquent parmi les stations qui
    (a) partagent ce prix exact avec au moins 5 % des stations du pays et
    (b) sont au moins 5 cts sous la médiane de leur département.
    """
    avec_prix = flux.dropna(subset=[f"{carburant}_prix"])
    if avec_prix.empty:
        return None
    prix = avec_prix[f"{carburant}_prix"].round(3)
    part_meme_prix = prix.groupby(prix).transform("size") / len(prix)
    ecart = prix - prix.groupby(avec_prix["code_departement"]).transform("median")
    candidats = prix[(part_meme_prix >= 0.05) & (ecart <= -0.05)]
    if len(candidats) < 0.02 * len(prix):
        return None
    return float(candidats.mode().iloc[0])


def masque_prix_bloque(flux: pd.DataFrame, carburant: str, modele: dict | None) -> pd.Series:
    """Stations au prix bloqué pour un carburant.

    Une station à sec n'affiche plus de prix : on la reconnaît alors grâce à la liste
    des stations au prix bloqué enregistrée lors de l'entraînement.
    """
    prix = prix_bloque_du_jour(flux, carburant)
    if prix is None:
        return pd.Series(False, index=flux.index)
    masque = flux[f"{carburant}_prix"].round(3) == prix
    connues = (modele or {}).get("prix_bloques", {}).get(NOM_CONTRAT[carburant], {})
    if connues and abs(connues.get("prix", 0) - prix) < 0.0005:
        masque |= flux["id"].isin(set(connues["ids"])) & flux[f"{carburant}_prix"].isna()
    # Le prix bloqué n'attire la foule que là où il est nettement moins cher (>= 5 cts)
    # que les autres stations. Exemple, le 08/10/2026 en Haute-Corse : médiane de 2,259 €,
    # 20 stations à 2,25 € et aucune à sec. On n'y met donc aucune station à part.
    mediane = flux.groupby("code_departement")[f"{carburant}_prix"].median()
    concernes = mediane[mediane - prix >= 0.05].index
    return masque & flux["code_departement"].isin(concernes)


def etat_stations(flux: pd.DataFrame, groupe: str, modele: dict | None) -> pd.DataFrame:
    """Pour chaque station : vend-elle le groupe ? est-elle à sec ? est-elle au prix bloqué ?

    « À sec » = tous les carburants du groupe qu'elle vend sont en rupture (point de vue
    de l'automobiliste, comme à l'entraînement).
    """
    vend, a_sec, bloque = [], [], []
    for carburant in CARBURANTS_DU_GROUPE[groupe]:
        en_rupture = rupture_recente(flux, carburant)
        vend_ce_carburant = flux[f"{carburant}_prix"].notna() | en_rupture
        vend.append(vend_ce_carburant)
        a_sec.append(~vend_ce_carburant | en_rupture)  # vrai aussi s'il ne le vend pas
        bloque.append(masque_prix_bloque(flux, carburant, modele))
    vend_groupe = pd.concat(vend, axis=1).any(axis=1)
    return pd.DataFrame({
        "id": flux["id"],
        "departement": flux["code_departement"],
        "vend": vend_groupe,
        "a_sec": vend_groupe & pd.concat(a_sec, axis=1).all(axis=1),
        "prix_bloque": pd.concat(bloque, axis=1).any(axis=1),
    })


def lire_coordonnee(texte) -> float | None:
    """Position du flux, écrite × 100 000 (4377300 = 43.773)."""
    try:
        return float(texte) / 100_000
    except (TypeError, ValueError):
        return None


def voisins_en_direct(flux: pd.DataFrame) -> dict[str, list[str]]:
    """Voisins (centres à moins de 120 km) calculés depuis le flux, si le modèle est absent."""
    positions = pd.DataFrame({
        "departement": flux["code_departement"],
        "lat": flux["latitude"].map(lire_coordonnee),
        "lon": flux["longitude"].map(lire_coordonnee),
    }).dropna()
    positions = positions[positions["lat"].between(41, 51.5) & positions["lon"].between(-5.5, 10)]
    centres = positions.groupby("departement")[["lat", "lon"]].median()

    def distance_km(a, b) -> float:
        lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
        h = (math.sin((lat2 - lat1) / 2) ** 2
             + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
        return 6371 * 2 * math.asin(math.sqrt(h))

    return {dept: [autre for autre in centres.index
                   if autre != dept and distance_km(centres.loc[dept], centres.loc[autre]) < RAYON_VOISINS_KM]
            for dept in centres.index}


def couleur_tension(taux: float) -> str:
    """Couleur d'un taux de rupture, avec les seuils de tension.py."""
    if taux >= SEUILS_TENSION[1]:
        return "rouge"
    return "jaune" if taux >= SEUILS_TENSION[0] else "vert"


# --- Fonction du contrat -------------------------------------------------------------


def predire_risque(code_departement: str, carburant: str) -> dict:
    """Risque que le département passe au rouge d'ici 48 heures : voir CONTRAT.md.

    Si la prédiction est impossible (carburant non suivi, flux injoignable, trop peu
    de stations), prediction_possible vaut False et message explique pourquoi.
    La couleur est alors celle du taux du jour, quand il est connu.
    """
    resultat = {
        "probabilite": 0.0, "couleur": "vert", "horizon_h": 48,
        "prediction_possible": False, "message": "", "methode": "",
        "taux_rupture_jour": None, "couleur_jour": None,
        "nb_stations": 0, "nb_a_sec": 0, "taux_national": None, "taux_voisins": None,
    }
    groupe = GROUPE_DU_CARBURANT.get(carburant)
    if groupe is None:
        resultat["message"] = f"Pas de prédiction pour le {carburant} : trop peu de stations pour un taux fiable."
        return resultat

    flux = charger_flux()
    if flux is None:
        resultat["message"] = "Prédiction indisponible : le flux officiel ne répond pas."
        return resultat

    modele = charger_modele()
    stations = etat_stations(flux, groupe, modele)
    # Disponibilité réelle : les stations au prix bloqué sont mises à part (décision du 07/10/2026).
    disponibles = stations[stations["vend"] & ~stations["prix_bloque"]]
    par_dept = disponibles.groupby("departement").agg(nb_stations=("id", "size"), nb_a_sec=("a_sec", "sum"))

    if code_departement not in par_dept.index:
        resultat["message"] = f"Aucune station trouvée pour le département {code_departement}."
        return resultat
    nb_stations, nb_a_sec = (int(x) for x in par_dept.loc[code_departement])
    taux = nb_a_sec / nb_stations
    resultat.update(taux_rupture_jour=round(taux, 4), couleur_jour=couleur_tension(taux),
                    couleur=couleur_tension(taux), nb_stations=nb_stations, nb_a_sec=nb_a_sec)
    if nb_stations < MIN_STATIONS:
        resultat["message"] = (f"Prédiction indisponible : seulement {nb_stations} stations dans le "
                               f"département (il en faut {MIN_STATIONS} pour un taux fiable).")
        return resultat

    national = par_dept["nb_a_sec"].sum() / par_dept["nb_stations"].sum()
    voisins = (modele or {}).get("voisins") or voisins_en_direct(flux)
    autour = par_dept.reindex(voisins.get(code_departement, [])).dropna()
    taux_voisins = autour["nb_a_sec"].sum() / autour["nb_stations"].sum() if len(autour) else national
    resultat.update(taux_national=round(float(national), 4), taux_voisins=round(float(taux_voisins), 4))

    if modele is not None:
        indices = pd.DataFrame([[taux, national, taux_voisins]], columns=modele["indices"])
        probabilite = float(modele["modele"].predict_proba(indices)[0, 1])
        seuils = modele["seuils_couleur"]
        resultat["methode"] = "régression logistique calibrée"
    else:
        regle = REGLE_SECOURS
        alerte = taux >= regle["seuil"] and max(national, taux_voisins) >= regle["contexte"]
        probabilite = regle["probabilite_si_alerte"] if alerte else regle["probabilite_sinon"]
        seuils = SEUILS_COULEUR
        resultat["methode"] = "règle de secours (fichier du modèle absent)"

    probabilite = min(max(probabilite, 0.0), 1.0)
    if probabilite >= seuils["rouge"]:
        couleur = "rouge"
    else:
        couleur = "jaune" if probabilite >= seuils["jaune"] else "vert"
    resultat.update(probabilite=round(probabilite, 4), couleur=couleur, prediction_possible=True,
                    message=f"{nb_a_sec} stations à sec sur {nb_stations} aujourd'hui (hors prix bloqués).")
    return resultat


# --- Fonctions en plus, proposées au groupe (pas encore dans le contrat) ----------------


def tension_prix_bas(code_departement: str, carburant: str) -> dict:
    """Tension sur les stations au prix bloqué du département, pour un carburant.

    Renvoie {"prix_bloque", "nb_total", "nb_a_sec", "taux_rupture", "couleur"}.
    prix_bloque vaut None s'il n'y a pas de prix bloqué aujourd'hui.
    """
    resultat = {"prix_bloque": None, "nb_total": 0, "nb_a_sec": 0, "taux_rupture": 0.0, "couleur": "vert"}
    code_carburant = carburant.lower()
    flux = charger_flux()
    if flux is None or code_carburant not in ["gazole", "sp95", "e10", "sp98"]:
        return resultat
    prix = prix_bloque_du_jour(flux, code_carburant)
    if prix is None:
        return resultat
    dans_dept = flux["code_departement"] == code_departement
    bloquees = masque_prix_bloque(flux, code_carburant, charger_modele()) & dans_dept
    a_sec = bloquees & rupture_recente(flux, code_carburant)
    nb_total, nb_a_sec = int(bloquees.sum()), int(a_sec.sum())
    taux = nb_a_sec / nb_total if nb_total else 0.0
    return {"prix_bloque": prix, "nb_total": nb_total, "nb_a_sec": nb_a_sec,
            "taux_rupture": round(taux, 4), "couleur": couleur_tension(taux)}


def stations_prix_bloque(carburant: str) -> set[str]:
    """Identifiants des stations au prix bloqué pour ce carburant (vide s'il n'y en a pas)."""
    flux = charger_flux()
    code_carburant = carburant.lower()
    if flux is None or code_carburant not in ["gazole", "sp95", "e10", "sp98"]:
        return set()
    return set(flux.loc[masque_prix_bloque(flux, code_carburant, charger_modele()), "id"])


if __name__ == "__main__":
    for departement_test, carburant_test in [("2B", "Gazole"), ("2B", "SP98"), ("67", "Gazole"), ("2B", "E85")]:
        print(f"\npredire_risque({departement_test!r}, {carburant_test!r}) :")
        print(predire_risque(departement_test, carburant_test))
    print("\ntension_prix_bas('67', 'Gazole') :", tension_prix_bas("67", "Gazole"))
    print("Stations au gazole bloqué en France :", len(stations_prix_bloque("Gazole")))
