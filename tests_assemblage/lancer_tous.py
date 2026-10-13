"""Lance le vérificateur puis tous les tests d'assemblage, et affiche un bilan.

Lancement (depuis le dossier du projet) : uv run python tests_assemblage/lancer_tous.py
Il faut internet.
"""

import re
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
TESTS = [
    ["verifier_contrat.py"],
    ["tests_assemblage/test_stations.py"],
    ["tests_assemblage/test_correspondance_tension.py"],
    ["tests_assemblage/test_communes.py"],
    ["tests_assemblage/test_communes_robustesse.py"],
    ["tests_assemblage/test_voisines.py"],
    ["tests_assemblage/test_branchement_voisines.py"],
    ["tests_assemblage/test_securite.py"],
    ["tests_assemblage/test_app.py"],
]

lignes_bilan = []
for test in TESTS:
    resultat = subprocess.run([sys.executable, *test], cwd=RACINE, capture_output=True, text=True)
    sortie = resultat.stdout
    print(sortie)
    nb_erreurs = len(re.findall(r"^\s+ERREUR", sortie, flags=re.MULTILINE))
    nb_ok = len(re.findall(r"^\s+OK", sortie, flags=re.MULTILINE))
    lignes_bilan.append(f"{test[0]:50s} {nb_ok:3d} OK  {nb_erreurs:3d} ERREUR")

print("\n=== BILAN GÉNÉRAL")
print("\n".join(lignes_bilan))
