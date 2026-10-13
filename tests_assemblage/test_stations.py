"""Tests réels de stations.py (Xavier), au-delà du vérificateur.

Lancement : uv run python tests_assemblage/test_stations.py
Il faut internet : on interroge l'API officielle en direct.
"""

import time
from datetime import datetime, timedelta

import pandas as pd
import requests

from outils import (CARBURANTS, COLONNES_STATIONS, controle, fin, info,
                    maintenant_paris, titre)
import stations

# Codes postaux relevés sur geo.api.gouv.fr le 07/10/2026 (communes.py est
# encore provisoire et ne connaît que Bastia).
VILLES = {
    "Bastia": ["20200", "20600"],
    "Ajaccio": ["20000", "20090", "20167"],
    "Lyon": [f"6900{i}" for i in range(1, 10)],
    "Saint-Denis (93)": ["93200", "93210", "93380"],
    "Saint-Denis (974, La Réunion)": ["97400", "97417", "97490"],
    "Bourg-en-Bresse (01000, zéro devant)": ["01000"],
}


def verifier_tableau(nom: str, codes: list[str]) -> pd.DataFrame:
    """Contrôles du contrat sur une vraie ville, plus doublons et heures."""
    titre(f"{nom} {codes}")
    debut = time.perf_counter()
    df = stations.charger_stations(codes)
    duree = time.perf_counter() - debut
    info(f"{len(df)} lignes, {df['id'].nunique()} stations, en {duree:.2f} s")
    controle(list(df.columns) == COLONNES_STATIONS, "colonnes exactes et dans l'ordre")
    if df.empty:
        info("aucune station : tableau vide")
        return df
    controle(df["cp"].isin(codes).all(), "seulement les codes postaux demandés")
    controle(df["cp"].str.len().eq(5).all(), "cp sur 5 caractères (zéro devant gardé)")
    controle(df["carburant"].isin(CARBURANTS).all(), "noms de carburant conformes")
    controle(df["disponible"].dtype == bool and df["automate_24_24"].dtype == bool,
             "disponible et automate_24_24 en booléen")
    controle(not df.duplicated(["id", "carburant"]).any(),
             "pas de doublon (même station, même carburant)")
    controle(df.loc[df["disponible"], "prix"].notna().all(), "chaque ligne disponible a un prix")
    controle(df["horaires"].astype(str).str.len().gt(0).all(), "horaires toujours remplis")
    # Heures : naïves (sans fuseau) et jamais dans le futur à l'heure de Paris.
    controle(df["maj_prix"].dt.tz is None, "maj_prix sans fuseau horaire")
    plus_recent = df["maj_prix"].max()
    controle(plus_recent <= maintenant_paris() + timedelta(minutes=5),
             f"maj_prix jamais dans le futur à l'heure de Paris (max {plus_recent})")
    info(f"prix le plus ancien : {df['maj_prix'].min()}")
    temporaires = df[df["rupture_type"] == "temporaire"]
    if len(temporaires):
        age = (maintenant_paris() - temporaires["rupture_debut"]).dt.days
        info(f"{len(temporaires)} ruptures temporaires, dont {int((age > 30).sum())} "
             f"de plus de 30 jours (la plus vieille : {int(age.max())} jours)")
    return df


# 1. Plusieurs vraies villes
tableaux = {nom: verifier_tableau(nom, codes) for nom, codes in VILLES.items()}

# 2. Bastia : stations de Furiani incluses (20600 est partagé par Bastia et Furiani)
titre("Code postal partagé : 20600 (Bastia et Furiani)")
villes_bastia = tableaux["Bastia"].drop_duplicates("id")["ville"].value_counts().to_dict()
info(f"villes écrites par les stations de 20200 + 20600 : {villes_bastia}")

# 3. Station en double sous deux codes postaux (Rungis, repérée sur le flux national)
titre("Doublon sous deux codes postaux : Rungis 94000 / 94150")
rungis = stations.charger_stations(["94000", "94150"])
meme_position = rungis.drop_duplicates("id").groupby(["lat", "lon"])["id"].apply(list)
doublons = meme_position[meme_position.str.len() > 1]
info(f"positions partagées par plusieurs identifiants : {doublons.to_dict()}")

# 4. Codes postaux faux ou vides
titre("Saisies anormales")
vide = stations.charger_stations(["99999"])
controle(vide.empty and list(vide.columns) == COLONNES_STATIONS,
         "code postal inexistant : tableau vide avec les bonnes colonnes")
controle(vide["disponible"].dtype == bool, "tableau vide : disponible reste booléen")
try:
    sans_cp = stations.charger_stations([])
    controle(sans_cp.empty, "liste vide : tableau vide")
except Exception as erreur:
    controle(False, f"liste vide : plante ({erreur!r:.120})")
try:
    piege = stations.charger_stations(['20200") or ("1"="1'])
    controle(piege.empty, f"texte piégé dans un code postal : rien de renvoyé ({len(piege)} lignes)")
except Exception as erreur:
    info(f"texte piégé dans un code postal : exception {type(erreur).__name__}")

# 5. Heure de mise à jour
titre("derniere_mise_a_jour")
maj = stations.derniere_mise_a_jour()
info(f"valeur : {maj}, maintenant à Paris : {maintenant_paris():%Y-%m-%d %H:%M:%S}")
controle(maj.tzinfo is None, "sans fuseau horaire")
ecart = maintenant_paris() - maj
controle(timedelta(0) <= ecart <= timedelta(hours=1),
         f"entre maintenant et il y a 1 h, heure de Paris (écart {ecart})")

# 6. Panne réseau : message clair ou plantage ?
titre("Panne réseau")
vrai_get = requests.get


def get_en_panne(*args, **kwargs):
    raise requests.exceptions.ConnectionError("réseau coupé (simulation)")


stations.requests.get = get_en_panne
for nom_fonction, appel in [("charger_stations", lambda: stations.charger_stations(["20200"])),
                            ("derniere_mise_a_jour", stations.derniere_mise_a_jour)]:
    try:
        appel()
        controle(False, f"{nom_fonction} : aucune erreur signalée")
    except RuntimeError as erreur:
        controle("connexion" in str(erreur), f"{nom_fonction} : RuntimeError claire : « {erreur} »")
    except Exception as erreur:
        controle(False, f"{nom_fonction} : autre erreur {erreur!r}")
stations.requests.get = vrai_get

# 7. Temps de réponse (5 appels Bastia, 3 appels Lyon)
titre("Temps de réponse")
for nom, nb in [("Bastia", 5), ("Lyon", 3)]:
    durees = []
    for _ in range(nb):
        debut = time.perf_counter()
        stations.charger_stations(VILLES[nom])
        durees.append(time.perf_counter() - debut)
    info(f"{nom} : min {min(durees):.2f} s, max {max(durees):.2f} s")
    controle(max(durees) < 5, f"{nom} : moins de 5 s par appel")
debut = time.perf_counter()
stations.derniere_mise_a_jour()
info(f"derniere_mise_a_jour : {time.perf_counter() - debut:.2f} s")

fin()
