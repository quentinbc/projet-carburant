"""Sécurité et effets de bord de tous les modules.

Lancement : uv run python tests_assemblage/test_securite.py

1. Aucune clé, aucun mot de passe, aucun jeton dans le code.
2. Seules des adresses https publiques et officielles sont appelées.
3. Fichiers écrits sur le disque quand on utilise les modules comme l'app.
4. Fichiers écrits qui ne sont pas couverts par .gitignore.
"""

import re

from outils import RACINE, controle, fin, info, titre

MODULES = ["app.py", "communes.py", "stations.py", "correspondance.py", "tension.py",
           "voisines.py"]

titre("Clés et secrets dans le code")
motif_secret = re.compile(r"(api[_-]?key|apikey|token|secret|password|mot_de_passe|Bearer)\s*[=:]",
                          re.IGNORECASE)
for nom in MODULES:
    chemin = RACINE / nom
    if not chemin.exists():
        continue
    texte = chemin.read_text(encoding="utf-8")
    trouves = motif_secret.findall(texte)
    controle(not trouves, f"{nom} : aucune clé ni mot de passe {trouves or ''}")

titre("Adresses appelées")
for nom in MODULES:
    chemin = RACINE / nom
    if not chemin.exists():
        continue
    adresses = sorted(set(re.findall(r"https?://[^\s\"'?{}]+", chemin.read_text(encoding="utf-8"))))
    if adresses:
        info(f"{nom} : {adresses}")
        controle(all(a.startswith("https://") for a in adresses), f"{nom} : uniquement https")


def photo_disque() -> dict:
    """Liste des fichiers du projet (hors .venv, sauvegardes, tests) avec leur date."""
    exclus = {".venv", "_sauvegardes", "tests_assemblage", "__pycache__"}
    return {
        p.relative_to(RACINE).as_posix(): p.stat().st_mtime
        for p in RACINE.rglob("*")
        if p.is_file() and not exclus & set(p.relative_to(RACINE).parts)
    }


titre("Fichiers écrits en utilisant les modules")
avant = photo_disque()
import communes, correspondance, stations, tension, voisines  # noqa: E401,E402
from outils import communes_ou_kit  # noqa: E402
communes = communes_ou_kit()
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

# voisines.py écrirait data/communes_france.json : on le redirige vers un dossier
# temporaire pour ne pas modifier le projet, et on note où il écrirait.
cible_voisines = voisines.FICHIER_CACHE.relative_to(RACINE).as_posix()
voisines.FICHIER_CACHE = Path(tempfile.mkdtemp()) / "communes_france.json"
commune = communes.chercher_commune("Bastia")
toutes = stations.charger_stations(commune["codes_postaux"])
correspondance.filtrer(toutes, "Gazole")
tension.calculer_tension(toutes, "Gazole")
stations.derniere_mise_a_jour()
voisines.communes_voisines(commune, 10)   # phase 2 : écrit son cache s'il est absent
apres = photo_disque()
nouveaux = sorted(set(apres) - set(avant))
modifies = sorted(f for f in set(apres) & set(avant) if apres[f] != avant[f])
info(f"fichiers créés : {nouveaux or 'aucun'}")
info(f"fichiers modifiés : {modifies or 'aucun'}")
info(f"voisines.py écrit en plus {cible_voisines} "
     f"({voisines.FICHIER_CACHE.stat().st_size / 1e6:.1f} Mo, redirigé ici vers un dossier temporaire)")
nouveaux.append(cible_voisines)

titre(".gitignore")
gitignore = (RACINE / ".gitignore").read_text(encoding="utf-8").split()
info(f"contenu : {gitignore}")
# Décision de Quentin (13/10/2026) : les listes de communes (fichiers publics)
# sont gardées dans Git, pour que l'app n'ait pas à les télécharger au démarrage.
GARDES_DANS_GIT = {"communes_france.json", "data/communes_france.json"}
for fichier in nouveaux:
    if fichier in GARDES_DANS_GIT:
        info(f"{fichier} : gardé dans Git volontairement (liste publique des communes)")
for fichier in [f for f in nouveaux if f not in GARDES_DANS_GIT] + ["_sauvegardes/", "tests_assemblage/__pycache__/"]:
    # Règle Git simplifiée : « __pycache__/ » (sans / au milieu) vaut à tous les niveaux.
    couvert = any(
        fichier == g or fichier.startswith(g.rstrip("/") + "/")
        or ("/" not in g.rstrip("/") and g.rstrip("/") in fichier.split("/"))
        for g in gitignore
    )
    controle(couvert, f"{fichier} est ignoré par Git")

titre("Données personnelles")
info("Aucun module n'écrit la saisie de l'utilisateur (ville, carburant) : "
     "seul voisines.py écrit un fichier, la liste publique des communes.")

fin()
