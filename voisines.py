"""Module voisines (action 13, phase 2) : les communes autour de la commune choisie.

Rôle : à partir de la commune choisie par l'utilisateur (dictionnaire renvoyé
par `chercher_commune`), trouver les communes dont le centre est à moins de
`rayon_km`, avec leur distance. L'app peut ainsi élargir la recherche de
stations aux codes postaux de ces communes.

Ce fichier fournit la fonction `communes_voisines` prévue par CONTRAT.md dans
communes.py : il suffit d'y ajouter `from voisines import communes_voisines`.
On l'a mis à part pour que deux personnes ne modifient pas le même fichier.

Pourquoi l'API Découpage administratif (geo.api.gouv.fr) : officielle,
gratuite, sans clé, et elle donne le centre de chaque commune. Un rayon de
10 km déborde souvent sur le département voisin : on charge donc les
communes de toute la France en une fois (environ 35 000 lignes), gardées en
mémoire (`lru_cache`) et dans un fichier local pour fonctionner hors ligne
le jour de la démo. Si ce fichier est abîmé, il est retéléchargé.

Pourquoi la formule de haversine (module `math`) : distance à vol d'oiseau
entre deux points GPS, calcul instantané, sans clé ni quota. Les vraies
distances par la route viendront, au besoin, du lien itinéraire.
"""

import json
import math
from functools import lru_cache
from pathlib import Path

import requests

URL_COMMUNES = (
    "https://geo.api.gouv.fr/communes"
    "?fields=nom,code,codesPostaux,codeDepartement,centre,population&format=json"
)
FICHIER_CACHE = Path(__file__).parent / "data" / "communes_france.json"
DELAI_SECONDES = 30  # délai maximum d'attente de l'API
RAYON_TERRE_KM = 6371.0


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance à vol d'oiseau, en km, entre deux points GPS (formule de haversine)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * RAYON_TERRE_KM * math.asin(math.sqrt(a))


def _telecharger_communes() -> list[dict]:
    """Télécharge toutes les communes de France et les enregistre dans le cache local."""
    try:
        reponse = requests.get(URL_COMMUNES, timeout=DELAI_SECONDES)
        reponse.raise_for_status()
    except requests.RequestException as erreur:
        raise RuntimeError(
            "L'API Découpage administratif (geo.api.gouv.fr) ne répond pas : "
            f"{erreur}. Vérifiez la connexion internet."
        ) from erreur
    communes = reponse.json()
    # On écrit d'abord dans un fichier temporaire, puis on le renomme : si le
    # téléchargement ou l'écriture est coupé en route (wifi, app fermée), un
    # fichier à moitié écrit ne prend jamais la place du bon.
    FICHIER_CACHE.parent.mkdir(parents=True, exist_ok=True)
    fichier_temporaire = FICHIER_CACHE.with_suffix(".json.tmp")
    fichier_temporaire.write_text(json.dumps(communes, ensure_ascii=False), encoding="utf-8")
    fichier_temporaire.replace(FICHIER_CACHE)
    return communes


@lru_cache(maxsize=1)
def charger_toutes_communes() -> list[dict]:
    """Toutes les communes de France, au format du contrat, chargées une seule fois.

    Lit le fichier local s'il existe (démo hors ligne), sinon appelle l'API et
    crée ce fichier. `lru_cache` garde le résultat en mémoire pour les appels
    suivants.
    """
    brutes = None
    if FICHIER_CACHE.exists():
        try:
            brutes = json.loads(FICHIER_CACHE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Fichier abîmé (téléchargement interrompu, mauvais encodage…) :
            # on fait comme s'il n'existait pas et on le retélécharge.
            brutes = None
    if not isinstance(brutes, list):
        brutes = _telecharger_communes()

    communes = []
    for c in brutes:
        centre = c.get("centre")
        if not centre:  # quelques communes sans centre : on les ignore
            continue
        lon, lat = centre["coordinates"]  # attention : l'API donne [longitude, latitude]
        communes.append(
            {
                "nom": c["nom"],
                "code_insee": c["code"],
                "codes_postaux": c.get("codesPostaux", []),
                "code_departement": c.get("codeDepartement", ""),
                "lat": float(lat),
                "lon": float(lon),
                "population": c.get("population", 0),
            }
        )
    return communes


def communes_voisines(commune: dict, rayon_km: float) -> list[dict]:
    """Communes dont le centre est à moins de `rayon_km` de la commune choisie.

    Reçoit le dictionnaire de `chercher_commune` (au moins `lat`, `lon`, et si
    possible `code_insee`) et un rayon en km. Renvoie une liste de
    dictionnaires triée de la plus proche à la plus lointaine, la commune
    elle-même exclue (par son code INSEE, ou par une distance nulle), chacun avec `nom`, `code_insee`, `codes_postaux`,
    `code_departement`, `lat`, `lon`, `population` et `distance_km`
    (arrondie à 0,1 km).
    """
    lat0, lon0 = float(commune["lat"]), float(commune["lon"])
    code0 = commune.get("code_insee")

    voisines = []
    for c in charger_toutes_communes():
        if code0 and c["code_insee"] == code0:
            continue  # la commune choisie elle-même
        # Pré-filtre rapide : 1 degré de latitude = 111 km. On écarte sans
        # calcul les communes trop loin en latitude, avant la formule complète.
        if abs(c["lat"] - lat0) * 111 > rayon_km:
            continue
        d = distance_km(lat0, lon0, c["lat"], c["lon"])
        # d == 0 : même centre que la commune choisie, c'est elle-même (utile
        # quand le dictionnaire reçu n'a pas de code_insee).
        if 0 < d <= rayon_km:
            voisines.append({**c, "distance_km": round(d, 1)})

    voisines.sort(key=lambda c: c["distance_km"])
    return voisines


def codes_postaux_zone(commune: dict, rayon_km: float) -> list[str]:
    """Codes postaux de la commune et de ses voisines, sans doublon.

    Pratique pour l'app : `charger_stations(codes_postaux_zone(commune, 10))`
    renvoie les stations de toute la zone.
    """
    codes = list(commune.get("codes_postaux", []))
    for v in communes_voisines(commune, rayon_km):
        for cp in v["codes_postaux"]:
            if cp not in codes:
                codes.append(cp)
    return codes


if __name__ == "__main__":
    # Démonstration avec Bastia (données d'exemple du kit).
    exemple = Path(__file__).parent / "data" / "exemple_communes.json"
    bastia = json.loads(exemple.read_text(encoding="utf-8"))[0]

    rayon = 10
    voisines = communes_voisines(bastia, rayon)
    print(f"{len(voisines)} commune(s) à moins de {rayon} km de {bastia['nom']} :")
    for v in voisines:
        print(f"  {v['distance_km']:5.1f} km  {v['nom']:25s} {', '.join(v['codes_postaux'])}")
    print("\nCodes postaux de la zone :", codes_postaux_zone(bastia, rayon))
