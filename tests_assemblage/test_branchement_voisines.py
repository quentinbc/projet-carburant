"""Simule le branchement de voisines.py dans communes.py, sans modifier aucun fichier.

Lancement : uv run python tests_assemblage/test_branchement_voisines.py

Dans le vrai communes.py, le branchement sera une ligne :
    from voisines import communes_voisines
Ici on fait la même chose en mémoire, puis on lance la vérification officielle
de communes.py (celle de verifier_contrat.py).
"""

import tempfile
from pathlib import Path

from outils import controle, fin, info, titre
from outils import communes_ou_kit

communes = communes_ou_kit()
import verifier_contrat
import voisines

voisines.FICHIER_CACHE = Path(tempfile.mkdtemp()) / "communes_france.json"  # ne rien écrire dans data/

titre("Branchement en mémoire : communes.communes_voisines = voisines.communes_voisines")
communes.communes_voisines = voisines.communes_voisines
verifier_contrat.verifier_communes()
controle(verifier_contrat.erreurs == 0, "verifier_contrat (communes) passe avec voisines branché")

titre("Le dictionnaire de chercher_commune convient-il à communes_voisines ?")
bastia = communes.chercher_commune("Bastia")
proches = communes.communes_voisines(bastia, 10)
info(f"{len(proches)} voisines de Bastia à 10 km, première : {proches[0]['nom']} ({proches[0]['distance_km']} km)")
controle(len(proches) > 0, "communes_voisines accepte le dictionnaire de chercher_commune")

titre("Une commune sans code_insee (par exemple saisie à la main)")
sans_code = {k: v for k, v in bastia.items() if k != "code_insee"}
noms = [v["nom"] for v in voisines.communes_voisines(sans_code, 10)]
info(f"sans code_insee, Bastia est-elle dans ses propres voisines ? {'Bastia' in noms}")

fin()
