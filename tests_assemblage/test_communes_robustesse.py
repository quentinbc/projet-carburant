"""Robustesse du communes.py livré le 12/10 (Michel) : pannes, rapidité, cas ambigus.

Lancement : uv run python tests_assemblage/test_communes_robustesse.py
Le cache du module est redirigé vers un dossier temporaire : rien n'est écrit dans le projet.
"""

import contextlib
import io
import tempfile
import time
import urllib.request
from pathlib import Path

from outils import RACINE, controle, fin, info, titre
import communes
import voisines

CACHE_REEL = communes.CACHE
DOSSIER = Path(tempfile.mkdtemp())


def recharger(cache: Path) -> None:
    """Oublie les communes en mémoire et pointe le module vers un autre fichier cache."""
    communes._COMMUNES = None
    communes._PAR_INSEE = {}
    communes.CACHE = cache


titre("Où le module écrit son cache")
info(f"fichier cache : {CACHE_REEL.relative_to(RACINE)} (à la racine du projet)")
gitignore = (RACINE / ".gitignore").read_text(encoding="utf-8").split()
# Décision de Quentin (13/10/2026) : la liste des communes est gardée dans
# Git, pour que l'app n'ait pas à la télécharger au démarrage (en ligne).
controle(CACHE_REEL.name not in gitignore and str(CACHE_REEL.relative_to(RACINE)) not in gitignore,
         f"{CACHE_REEL.name} est gardé dans Git (utile à l'app, décision du 13/10)")

titre("Panne réseau sans fichier cache")
recharger(DOSSIER / "absent.json")
vrai_urlopen = urllib.request.urlopen
urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(OSError("réseau coupé (simulation)"))
try:
    communes.chercher_commune("Bastia")
    controle(False, "aucune erreur signalée")
except SystemExit as erreur:
    controle(False, f"le module arrête tout le programme (sys.exit) : « {str(erreur)[:70]}… »")
except (RuntimeError, OSError) as erreur:
    controle(True, f"erreur claire que l'app peut rattraper : {type(erreur).__name__}")
finally:
    urllib.request.urlopen = vrai_urlopen

titre("Fichier cache abîmé (téléchargement interrompu)")
abime = DOSSIER / "abime.json"
abime.write_text('[{"nom": "Bast', encoding="utf-8")
recharger(abime)
try:
    r = communes.chercher_commune("Bastia")
    controle(r is not None, "cache abîmé : le module se répare tout seul")
except Exception as erreur:
    controle(False, f"cache abîmé : plante avec {type(erreur).__name__}")

titre("Rapidité (cache présent)")
recharger(CACHE_REEL)
sortie = io.StringIO()
with contextlib.redirect_stdout(sortie):
    debut = time.perf_counter()
    communes.chercher_commune("Bastia")
    premier = time.perf_counter() - debut
info(f"premier appel (lecture des 34 969 communes) : {premier:.2f} s")
info(f"texte affiché dans la console par le module : {sortie.getvalue().strip()!r}")
durees = []
for texte in ["Bastia", "Lyon", "saint etienne", "20600", "Marseille", "Paris"]:
    debut = time.perf_counter()
    communes.chercher_commune(texte)
    durees.append(time.perf_counter() - debut)
info(f"appels suivants : de {min(durees) * 1000:.0f} à {max(durees) * 1000:.0f} ms")
controle(max(durees) < 0.5, "chaque recherche prend moins d'une demi-seconde")

titre("Cas ambigus et saisies partielles")
for texte in ["Paris", "Marseille", "Saint-Denis", "Valence", "Bas", "Lyo", "2060", "75", "Bastia 20600", "2B033"]:
    r = communes.chercher_commune(texte)
    info(f"{texte!r:16} -> {r and (r['nom'], r['code_departement'], len(r['codes_postaux']), 'codes postaux')}")
paris = communes.chercher_commune("Paris")
controle(paris is not None and len(paris["codes_postaux"]) >= 20, "Paris : tous ses codes postaux (20 arrondissements et plus)")
outre_mer = sum(1 for c in communes.charger_communes() if str(c["code_departement"]).startswith("97"))
info(f"communes d'outre-mer dans la liste : {outre_mer} (le flux des prix n'a aucune station en outre-mer)")

titre("communes_voisines : même résultat que voisines.py (Medhi) ?")
voisines.FICHIER_CACHE = DOSSIER / "voisines.json"
bastia = communes.chercher_commune("Bastia")
a = [v["code_insee"] for v in communes.communes_voisines(bastia, 10)]
b = [v["code_insee"] for v in voisines.communes_voisines(bastia, 10)]
info(f"communes.py : {len(a)} voisines ; voisines.py : {len(b)} voisines")
controle(sorted(a) == sorted(b), "les deux donnent les mêmes communes à 10 km de Bastia")
info("deux codes font la même chose : à garder en un seul endroit (voir le rapport)")

titre("Données personnelles")
communes.enregistrer_choix("test", "2B033", "gazole", "20600")
controle(not any(p.name.startswith("choix") for p in RACINE.iterdir()), "aucun choix d'utilisateur écrit sur le disque")
communes.supprimer_choix("test")

fin()
