"""Outils communs aux tests d'assemblage (action 10).

Même principe que verifier_contrat.py : chaque contrôle affiche OK, ERREUR
ou INFO (une mesure, sans verdict). Les tests ne modifient aucun module.
"""

import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# Le dossier du projet, pour pouvoir faire « import stations » depuis ce sous-dossier.
RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

CARBURANTS = ["Gazole", "SP95", "SP98", "E10", "E85", "GPLc"]
COLONNES_STATIONS = [
    "id", "adresse", "ville", "cp", "lat", "lon", "carburant", "prix",
    "maj_prix", "disponible", "rupture_type", "rupture_debut",
    "automate_24_24", "horaires",
]

bilan = {"ok": 0, "erreur": 0}


def titre(texte: str) -> None:
    print(f"\n=== {texte}")


def controle(condition: bool, message: str) -> bool:
    """Affiche OK ou ERREUR et compte le résultat."""
    if condition:
        bilan["ok"] += 1
        print(f"  OK      {message}")
    else:
        bilan["erreur"] += 1
        print(f"  ERREUR  {message}")
    return bool(condition)


def info(message: str) -> None:
    """Une mesure à noter, sans verdict."""
    print(f"  INFO    {message}")


def maintenant_paris() -> datetime:
    """Heure de Paris actuelle, sans fuseau (comme le contrat)."""
    return datetime.now(ZoneInfo("Europe/Paris")).replace(tzinfo=None)


def communes_ou_kit():
    """Renvoie le module communes ; s'il n'a pas chercher_commune (non conforme),
    lui prête, en mémoire seulement, la fonction provisoire du kit (Bastia),
    pour pouvoir tester les autres modules et l'app. Aucun fichier n'est modifié."""
    import importlib.util
    import communes
    if not hasattr(communes, "chercher_commune"):
        kit = RACINE.parent / "projet-carburant_documents" / "sauvegardes" / "2026-10-07_1557" / "communes.py"
        spec = importlib.util.spec_from_file_location("communes_kit", kit)
        module_kit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module_kit)
        module_kit.FICHIER_EXEMPLE = RACINE / "data" / "exemple_communes.json"
        communes.chercher_commune = module_kit.chercher_commune
        info("communes.py n'a pas chercher_commune : fonction provisoire du kit "
             "(Bastia seulement) prêtée en mémoire pour ce test")
    return communes


def fin() -> None:
    """Affiche le bilan et renvoie un code de sortie (1 s'il y a une erreur)."""
    print(f"\nBilan : {bilan['ok']} OK, {bilan['erreur']} ERREUR")
    sys.exit(1 if bilan["erreur"] else 0)
