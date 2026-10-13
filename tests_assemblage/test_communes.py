"""Tests de recette de communes.py (Michel) : ce que le vrai module devra réussir.

Lancement : uv run python tests_assemblage/test_communes.py

Avec le communes.py provisoire (Bastia seulement), la plupart échouent : c'est
attendu. Ils serviront à valider la version de Michel dès qu'elle arrive.
Les réponses attendues viennent de geo.api.gouv.fr (relevé du 07/10/2026).
"""

from outils import controle, fin, info, titre
import communes

# (saisie, nom attendu, département attendu) ; None = rien ne doit être trouvé
CAS = [
    ("Bastia", "Bastia", "2B"),
    ("BASTIA", "Bastia", "2B"),
    ("  bastia  ", "Bastia", "2B"),
    ("20600", "Bastia", "2B"),            # code postal partagé avec Furiani : la plus peuplée
    ("20200", "Bastia", "2B"),
    ("Furiani", "Furiani", "2B"),
    ("Ajaccio", "Ajaccio", "2A"),
    ("ajaccio", "Ajaccio", "2A"),
    ("Lyon", "Lyon", "69"),
    ("69003", "Lyon", "69"),
    ("Saint-Étienne", "Saint-Étienne", "42"),
    ("saint etienne", "Saint-Étienne", "42"),   # sans accent ni tiret
    ("SAINT-ETIENNE", "Saint-Étienne", "42"),
    ("01000", "Bourg-en-Bresse", "01"),          # zéro devant
    ("zzzzzz", None, None),
    ("", None, None),
    ("99999", None, None),
    ("2060", None, None),                        # code postal tronqué
]

titre("chercher_commune : saisies variées")
for saisie, nom_attendu, dep_attendu in CAS:
    try:
        resultat = communes.chercher_commune(saisie)
    except Exception as erreur:
        controle(False, f"{saisie!r} : plante ({erreur!r:.80})")
        continue
    if nom_attendu is None:
        controle(resultat is None, f"{saisie!r} : None attendu, obtenu {resultat and resultat.get('nom')}")
    else:
        obtenu = (resultat or {}).get("nom"), (resultat or {}).get("code_departement")
        controle(obtenu == (nom_attendu, dep_attendu),
                 f"{saisie!r} : attendu {nom_attendu} ({dep_attendu}), obtenu {obtenu}")

titre("Saint-Denis : nom présent dans plusieurs départements")
resultat = communes.chercher_commune("Saint-Denis")
info(f"Saint-Denis -> {resultat and (resultat['nom'], resultat['code_departement'])}")
info("La plus peuplée est Saint-Denis (974, La Réunion), mais le flux des prix "
     "n'a aucune station en outre-mer : la Seine-Saint-Denis (93) est plus utile.")
controle(resultat is not None and resultat.get("code_departement") != "974",
         "Saint-Denis ne renvoie pas La Réunion (aucune station dans le flux)")

titre("Format du dictionnaire (Lyon)")
lyon = communes.chercher_commune("Lyon")
if lyon:
    controle(len(lyon["codes_postaux"]) == 9, f"Lyon : 9 codes postaux ({len(lyon['codes_postaux'])})")
    controle(isinstance(lyon["lat"], float) and 45 < lyon["lat"] < 46, "lat de Lyon en décimal, vers 45.7")
    controle(isinstance(lyon["lon"], float) and 4 < lyon["lon"] < 5, "lon de Lyon en décimal, vers 4.8 (pas inversé)")
else:
    controle(False, "Lyon introuvable")

fin()
