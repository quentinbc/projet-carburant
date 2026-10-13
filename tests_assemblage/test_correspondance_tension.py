"""Tests réels de correspondance.py et tension.py (Medhi), au-delà du vérificateur.

Lancement : uv run python tests_assemblage/test_correspondance_tension.py
Il faut internet : les tableaux viennent de stations.charger_stations en direct.
"""

import math

import pandas as pd

from outils import (CARBURANTS, COLONNES_STATIONS, controle, fin, info,
                    maintenant_paris, titre)
import correspondance
import stations
import tension

VILLES = {
    "Bastia": ["20200", "20600"],
    "Ajaccio": ["20000", "20090", "20167"],
    "Lyon": [f"6900{i}" for i in range(1, 10)],
}

# 1. Chaque ville, chaque carburant : filtrer et calculer_tension sont-ils cohérents ?
for ville, codes in VILLES.items():
    titre(f"{ville} : les 6 carburants")
    toutes = stations.charger_stations(codes)
    for carburant in CARBURANTS:
        dispo = correspondance.filtrer(toutes, carburant)
        t = tension.calculer_tension(toutes, carburant)
        info(f"{carburant:6s} {t['nb_disponibles']:2d}/{t['nb_total']:2d} {t['couleur']:6s} "
             f"fiable={t.get('fiable')}  taux={t['taux_rupture']}")
        ok = (len(dispo) == t["nb_disponibles"]
              and dispo["prix"].is_monotonic_increasing
              and dispo["disponible"].all()
              and (dispo["carburant"] == carburant).all()
              and dispo["lien_carte"].astype(str).str.startswith("https://").all()
              and 0 <= t["taux_rupture"] <= 1
              and t["couleur"] in {"vert", "jaune", "rouge"})
        controle(ok, f"{ville} {carburant} : filtrer et tension d'accord, tri et liens corrects")
        # Les colonnes dont app.py a besoin sont là
        manquantes = {"adresse", "ville", "prix", "maj_prix", "horaires", "lien_carte",
                      "lat", "lon"} - set(dispo.columns)
        if manquantes:
            controle(False, f"colonnes manquantes pour app.py : {manquantes}")

# 2. Ruptures temporaires très anciennes : effet sur le feu
titre("Effet des ruptures temporaires de plus de 30 jours sur le feu")
for ville, codes in VILLES.items():
    toutes = stations.charger_stations(codes)
    age = (maintenant_paris() - toutes["rupture_debut"]).dt.days
    sans_vieilles = toutes[~((toutes["rupture_type"] == "temporaire") & (age > 30))]
    for carburant in CARBURANTS:
        avant = tension.calculer_tension(toutes, carburant)
        apres = tension.calculer_tension(sans_vieilles, carburant)
        if avant["couleur"] != apres["couleur"]:
            info(f"{ville} {carburant} : {avant['nb_disponibles']}/{avant['nb_total']} "
                 f"{avant['couleur']} ; sans les ruptures > 30 j : "
                 f"{apres['nb_disponibles']}/{apres['nb_total']} {apres['couleur']}")

# 3. Cas vides
titre("Cas vides")
vide = pd.DataFrame(columns=COLONNES_STATIONS)
try:
    res = correspondance.filtrer(vide, "Gazole")
    controle(res.empty and "lien_carte" in res.columns, "filtrer sur tableau vide : vide, avec lien_carte")
except Exception as erreur:
    controle(False, f"filtrer sur tableau vide plante : {erreur!r}")
try:
    t = tension.calculer_tension(vide, "Gazole")
    controle(t["nb_total"] == 0 and t["taux_rupture"] == 0.0, "tension sur tableau vide : 0/0, taux 0.0")
    info(f"tension sur tableau vide : couleur « {t['couleur']} » (0 station affichée en vert)")
except Exception as erreur:
    controle(False, f"calculer_tension sur tableau vide plante : {erreur!r}")
vide_api = stations.charger_stations(["99999"])
try:
    res = correspondance.filtrer(vide_api, "Gazole")
    controle(res.empty, "filtrer sur le tableau vide renvoyé par stations.py")
except Exception as erreur:
    controle(False, f"filtrer sur le tableau vide de stations.py plante : {erreur!r}")

# 4. Carburant mal écrit (minuscules) : que se passe-t-il ?
titre("Carburant mal écrit")
bastia = stations.charger_stations(VILLES["Bastia"])
info(f"filtrer(..., 'gazole') : {len(correspondance.filtrer(bastia, 'gazole'))} station(s) "
     f"(le contrat impose 'Gazole', app.py n'envoie que les noms exacts)")

# 5. Station sans position : le lien est-il cassé ?
titre("Station sans position")
une = bastia[bastia["carburant"] == "Gazole"].head(1).copy()
une["lat"], une["lon"] = math.nan, math.nan
lien = correspondance.filtrer(une, "Gazole")["lien_carte"].iloc[0]
info(f"lien construit sans position : {lien} (0 station sans position dans le flux du 07/10)")

# 6. Doublon Rungis : compté deux fois ?
titre("Doublon Rungis (même station, deux identifiants)")
rungis = stations.charger_stations(["94000", "94150"])
dispo = correspondance.filtrer(rungis, "Gazole")
nb_positions = dispo[["lat", "lon"]].drop_duplicates().shape[0]
info(f"gazole : {len(dispo)} lignes affichées pour {nb_positions} positions distinctes")

fin()
