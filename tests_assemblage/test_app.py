"""Test de l'app assemblée, sans navigateur (streamlit.testing.v1.AppTest).

Lancement : uv run python tests_assemblage/test_app.py

AppTest exécute app.py comme Streamlit le ferait, puis on lit ce qui
s'affiche : erreurs, avertissements, messages, encart, tableau.

La recherche est passée par l'adresse de la page (?ville=...&carburant=...),
comme un lien partagé : ça marche aussi pour un texte hors de la liste des
communes (« zzzz », « 20600 »), ce qu'AppTest ne sait pas saisir dans la liste.
Le bouton « Me localiser » n'est pas testé ici : il demande la position au
navigateur (testé à la main, avec une position simulée).
"""

import re
import time

import requests
from streamlit.testing.v1 import AppTest

from outils import CARBURANTS, RACINE, controle, fin, info, titre

APP = str(RACINE / "app.py")


def lancer(ville: str | None = None, carburant: str = "Gazole",
           voisines: bool = True) -> AppTest:
    """Lance l'app avec cette recherche et renvoie l'état affiché."""
    at = AppTest.from_file(APP, default_timeout=60)
    if ville is not None:
        at.query_params["ville"] = ville
    at.query_params["carburant"] = carburant
    if not voisines:
        at.query_params["voisines"] = "false"
    debut = time.perf_counter()
    at.run()
    at.duree = time.perf_counter() - debut
    return at


def html(at: AppTest) -> str:
    """Tout le HTML affiché par st.html, en un texte."""
    return " ".join(h.proto.body for h in at.get("html"))


def encart(at: AppTest) -> str:
    """L'encart « stations disponibles + tension » : couleur et nombre, ou ''."""
    trouve = re.search(r'encart-tension (\w+)">.*?<b>([\d ]+/[\d ]+)</b>', html(at), re.S)
    return f"{trouve.group(1)} {trouve.group(2)}" if trouve else ""


def resume(at: AppTest) -> str:
    """Ce que voit l'utilisateur, en une ligne."""
    if at.exception:
        return f"EXCEPTION : {at.exception[0].message[:150]}"
    morceaux = []
    if encart(at):
        morceaux.append(f"encart {encart(at)}")
    morceaux += [f"avertissement : {w.value}" for w in at.warning]
    morceaux += [f"message : {i.value}" for i in at.info]
    if at.dataframe:
        morceaux.append(f"tableau : {len(at.dataframe[0].value)} lignes")
    return " | ".join(morceaux)


# 1. Premier chargement : aucune ville, un message explique quoi faire
titre("Premier chargement")
at = lancer()
info(resume(at))
controle(not at.exception, "premier chargement : aucune erreur")
controle("Me localiser" in html(at) and not at.dataframe,
         "aucune ville au départ : message d'accueil, pas de tableau")

# 2. Bastia, chaque carburant
titre("Bastia, les 6 carburants")
for carburant in CARBURANTS:
    at = lancer("Bastia (2B) · 20200, 20600", carburant)
    info(f"{carburant:6s} ({at.duree:.1f} s) {resume(at)}")
    controle(not at.exception, f"Bastia {carburant} : aucune erreur")
    # Encart quand des stations vendent ce carburant, phrase bleue sinon
    controle(bool(encart(at)) or bool(at.info),
             f"Bastia {carburant} : encart ou message affiché")

# 3. Autres saisies (liste ou texte libre)
titre("Autres saisies")
for saisie in ["Ajaccio (2A) · 20000, 20090, 20167", "20600", "BASTIA", "saint etienne",
               "lyon 690", "zzzz", "99999"]:
    at = lancer(saisie)
    info(f"{saisie!r} : {resume(at)}")
    controle(not at.exception, f"{saisie!r} : aucune erreur")
at = lancer("zzzz")
controle(any("introuvable" in w.value for w in at.warning),
         "ville inconnue : message « introuvable »")

# 4. Communes voisines : la zone s'agrandit
titre("Communes voisines (Toulon)")
avec = lancer("Toulon (83) · 83000, 83100, 83200")
sans = lancer("Toulon (83) · 83000, 83100, 83200", voisines=False)
nb_avec = len(avec.dataframe[0].value) if avec.dataframe else 0
nb_sans = len(sans.dataframe[0].value) if sans.dataframe else 0
info(f"stations disponibles : {nb_sans} sans voisines, {nb_avec} avec")
controle(not avec.exception and not sans.exception, "Toulon avec et sans voisines : aucune erreur")
controle(nb_avec > nb_sans, "les voisines ajoutent des stations")

# 5. Noms des stations (data/noms_stations.json)
titre("Noms des stations")
tableau = avec.dataframe[0].value if avec.dataframe else None
nb_noms = int((tableau["nom"] != "").sum()) if tableau is not None else 0
info(f"Toulon : {nb_noms} noms sur {nb_avec} stations")
controle(tableau is not None and nb_noms >= 0.8 * nb_avec, "au moins 80 % des stations ont un nom")

# 6. Carburant vendu nulle part : phrase bleue, pas d'encart
titre("Carburant vendu nulle part")
at = lancer("Ajaccio (2A) · 20000, 20090, 20167", "E85", voisines=False)
info(resume(at))
controle(not at.exception and not encart(at) and any("Aucune station" in i.value for i in at.info),
         "E85 à Ajaccio : phrase « Aucune station… », pas d'encart")

# 7. Panne réseau
titre("Panne réseau pendant l'affichage de Bastia")
vrai_get = requests.get


def get_en_panne(*args, **kwargs):
    raise requests.exceptions.ConnectionError("réseau coupé (simulation)")


import streamlit as st  # noqa: E402
st.cache_data.clear()  # l'app garde les stations 10 min : on vide ce cache pour simuler la panne
requests.get = get_en_panne
at = lancer("Bastia (2B) · 20200, 20600")
requests.get = vrai_get
info(resume(at))
controle(not at.exception and (at.error or at.warning),
         "panne réseau : message clair à l'écran, sans trace d'erreur Python")

fin()
