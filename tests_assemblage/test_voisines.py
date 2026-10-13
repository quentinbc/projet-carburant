"""Tests réels de voisines.py (Medhi, phase 2).

Lancement : uv run python tests_assemblage/test_voisines.py

Pour ne rien écrire dans data/, le cache du module est redirigé vers un
dossier temporaire le temps du test. On mesure quand même ce qu'il écrit.
"""

import json
import tempfile
import time
from pathlib import Path

import requests

from outils import RACINE, controle, fin, info, titre
import stations
import voisines

BASTIA = json.loads((RACINE / "data" / "exemple_communes.json").read_text(encoding="utf-8"))[0]
cache_reel = RACINE / "data" / "communes_france.json"
info(f"cache réel data/communes_france.json présent avant le test : {cache_reel.exists()}")

dossier_temp = Path(tempfile.mkdtemp())
voisines.FICHIER_CACHE = dossier_temp / "communes_france.json"

# 1. Premier appel : téléchargement de toute la France
titre("Premier appel (téléchargement)")
debut = time.perf_counter()
proches = voisines.communes_voisines(BASTIA, 10)
info(f"durée du premier appel : {time.perf_counter() - debut:.1f} s")
taille = voisines.FICHIER_CACHE.stat().st_size / 1e6 if voisines.FICHIER_CACHE.exists() else 0
controle(voisines.FICHIER_CACHE.exists(), f"fichier cache écrit sur le disque ({taille:.1f} Mo)")
info(f"{len(voisines.charger_toutes_communes())} communes chargées")

# 2. Contenu
titre("Bastia, 10 km")
noms = [v["nom"] for v in proches]
info(f"{len(proches)} voisines : {noms}")
controle("Bastia" not in noms, "la commune elle-même est exclue")
controle("Furiani" in noms, "Furiani (5 km environ) est dans la liste")
controle(all({"nom", "codes_postaux", "distance_km"} <= set(v) for v in proches),
         "chaque voisine a nom, codes_postaux, distance_km (contrat)")
distances = [v["distance_km"] for v in proches]
controle(distances == sorted(distances) and all(d <= 10 for d in distances),
         "triées de la plus proche à la plus lointaine, toutes à 10 km ou moins")
controle(voisines.communes_voisines(BASTIA, 0) == [], "rayon 0 : liste vide")

# 3. Appels suivants (mémoire)
titre("Appels suivants")
debut = time.perf_counter()
voisines.communes_voisines(BASTIA, 10)
info(f"durée d'un appel en mémoire : {time.perf_counter() - debut:.3f} s")

# 4. Zone élargie : effet sur le nombre de stations
titre("Zone élargie Bastia 10 km")
codes = voisines.codes_postaux_zone(BASTIA, 10)
info(f"codes postaux de la zone : {codes}")
zone = stations.charger_stations(codes)
info(f"stations : {zone['id'].nunique()} dans la zone contre "
     f"{stations.charger_stations(BASTIA['codes_postaux'])['id'].nunique()} pour Bastia seule")

# 5. Panne réseau sans cache
titre("Panne réseau, sans fichier cache")
voisines.charger_toutes_communes.cache_clear()
voisines.FICHIER_CACHE = dossier_temp / "absent.json"
vrai_get = requests.get
voisines.requests.get = lambda *a, **k: (_ for _ in ()).throw(
    requests.exceptions.ConnectionError("réseau coupé (simulation)"))
try:
    voisines.communes_voisines(BASTIA, 10)
    controle(False, "aucune erreur signalée")
except RuntimeError as erreur:
    controle(True, f"RuntimeError claire : « {str(erreur)[:90]}… »")
except Exception as erreur:
    controle(False, f"autre erreur : {erreur!r}")
voisines.requests.get = vrai_get

# 6. Cache abîmé (fichier coupé en deux, par exemple téléchargement interrompu)
titre("Fichier cache abîmé")
voisines.charger_toutes_communes.cache_clear()
voisines.FICHIER_CACHE = dossier_temp / "abime.json"
voisines.FICHIER_CACHE.write_text('[{"nom": "Bast', encoding="utf-8")
try:
    voisines.communes_voisines(BASTIA, 10)
    controle(True, "cache abîmé : le module s'en sort")
except Exception as erreur:
    controle(False, f"cache abîmé : plante avec {type(erreur).__name__} (il faut supprimer le fichier à la main)")

titre("Effet de bord")
info(f"cache réel data/communes_france.json présent après le test : {cache_reel.exists()}")
fin()
