"""Module communes : recherche des communes, des carburants et des communes voisines,
et choix de chaque utilisateur (gardé en mémoire).

Il suffit de l'importer (`import communes`). Aucun serveur, aucune dépendance en
dehors de la bibliothèque standard. (La constante PAGE, une page web, n'est utile
que si on la sert soi-même : on peut l'ignorer.)

Chaque commune est identifiée de façon unique par son code INSEE (`code_insee`)
et toujours décrite ainsi :
    {"nom": "Bastia", "code_insee": "2B033", "codes_postaux": ["20200", "20600"],
     "code_departement": "2B", "lat": 42.6861, "lon": 9.424}

Fonctions de l'API (elles renvoient une chaîne JSON, ou None) :
    communes(q, limite=20)                     # communes trouvées, ou None si aucune
    communes2(q, limite=20)                    # idem, avec le champ « nombre »
    carburants(q="")                           # carburants, avec complétion
    CommunesVoisines(commune, distance_km)     # communes dans le rayon
    choix(utilisateur, corps=None)             # choix d'un utilisateur : lit (sans corps) ou enregistre

Choix de chaque utilisateur (en mémoire uniquement, rien n'est écrit sur le disque) :
    enregistrer_choix(utilisateur, code_insee, carburant_id, cp=None)
        # carburant_id : un identifiant (choix simple) ou une LISTE d'identifiants (choix multiple)
    lire_choix(utilisateur)               # le choix de cet utilisateur (JSON), ou {}
    utilisateurs()                        # la liste des utilisateurs qui ont un choix
    tous_les_choix()                      # le choix de chaque utilisateur (JSON)
    supprimer_choix(utilisateur)          # efface le choix de cet utilisateur
    L'identifiant `utilisateur` est un texte choisi par l'appelant (nom de connexion,
    identifiant de session…). Chaque utilisateur a un seul choix : un nouvel
    enregistrement remplace le précédent.

Fonctions du contrat de groupe (CONTRAT.md) :
    chercher_commune(texte)               # dict de la commune (nom ou code postal), ou None
    communes_voisines(commune, rayon_km)  # commune = dict de chercher_commune ; ajoute distance_km
Autres fonctions :
    voisines_en_km(commune, n)            # communes à moins de n km, la commune étant un texte
    commune_par_insee(code_insee)         # une commune à partir de son code INSEE
Anciens noms, toujours disponibles : rechercher_communes, rechercher_ville,
rechercher_carburant, rechercher_communes_voisines.

Les communes (France métropolitaine et outre-mer) sont téléchargées une seule
fois depuis l'API officielle https://geo.api.gouv.fr puis mises en cache dans
« communes_france.json », à côté de ce script (ce fichier ne contient aucune donnée
d'utilisateur). Supprimez-le pour forcer une mise à jour.
"""

import json
import math
import re
import sys
import threading
import unicodedata
import urllib.request
from datetime import datetime
from pathlib import Path

CACHE = Path(__file__).with_name("communes_france.json")
# Choix des utilisateurs, gardés en mémoire uniquement : {identifiant d'utilisateur: choix}.
_CHOIX: dict = {}
_VERROU_CHOIX = threading.Lock()  # plusieurs utilisateurs (threads) peuvent écrire en même temps
URL_COMMUNES = (
    "https://geo.api.gouv.fr/communes"
    "?fields=nom,code,codesPostaux,codeDepartement,centre,population"
    "&zone=metro,drom,com&format=json"
)

RAYON_TERRE_KM = 6371.0

# Noms de carburant imposés par CONTRAT.md : Gazole, SP95, SP98, E10, E85, GPLc.
# Ne pas les modifier (ni en ajouter) sans mettre d'abord CONTRAT.md à jour.
CARBURANTS = [
    {"id": "gazole", "nom": "Gazole", "detail": "Diesel B7"},
    {"id": "sp95", "nom": "SP95", "detail": "Essence E5"},
    {"id": "sp98", "nom": "SP98", "detail": "Essence"},
    {"id": "e10", "nom": "E10", "detail": "Essence, jusqu'à 10 % d'éthanol"},
    {"id": "e85", "nom": "E85", "detail": "Superéthanol"},
    {"id": "gplc", "nom": "GPLc", "detail": "Gaz de pétrole liquéfié"},
]


# --------------------------------------------------------------------------
# Données
# --------------------------------------------------------------------------
def normaliser(texte: str) -> str:
    """Minuscule, sans accents ni ponctuation : « Saint-Étienne » -> « saint etienne »."""
    texte = texte.lower().replace("œ", "oe").replace("æ", "ae")
    texte = unicodedata.normalize("NFD", texte)
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", texte).strip()


class CommuneIntrouvable(ValueError):
    """Aucune commune ne correspond au texte donné."""


def telecharger_communes() -> list:
    """Télécharge les communes (format brut de l'API) et les enregistre dans le cache."""
    print("Téléchargement de la liste des communes (geo.api.gouv.fr)…")
    requete = urllib.request.Request(URL_COMMUNES, headers={"User-Agent": "communes/1.0"})
    with urllib.request.urlopen(requete, timeout=60) as reponse:  # délai maximum : 60 s
        brutes = json.load(reponse)
    CACHE.write_text(json.dumps(brutes, ensure_ascii=False), encoding="utf-8")
    print(f"{len(brutes)} communes enregistrées dans {CACHE.name}")
    return brutes


def _lire_communes() -> list:
    """Lit le cache local, ou télécharge les communes s'il n'existe pas encore."""
    if CACHE.exists():
        brutes = json.loads(CACHE.read_text(encoding="utf-8"))
    else:
        try:
            brutes = telecharger_communes()
        except Exception as erreur:  # réseau indisponible, API en panne…
            sys.exit(
                f"Impossible de télécharger la liste des communes : {erreur}\n"
                "Vérifiez votre connexion Internet puis relancez le script."
            )
    communes = []
    for b in brutes:
        centre = b.get("centre")
        # Attention : l'API donne les coordonnées dans l'ordre [longitude, latitude].
        lon, lat = centre["coordinates"] if centre else (None, None)
        communes.append(
            {
                "nom": b["nom"],
                "code_insee": b["code"],
                "codes_postaux": sorted(b.get("codesPostaux") or []),
                "code_departement": b.get("codeDepartement", ""),
                "lat": lat,
                "lon": lon,
                "population": b.get("population") or 0,
                "n": normaliser(b["nom"]),  # nom normalisé, pour la recherche
            }
        )
    return communes


_COMMUNES = None
_PAR_INSEE = {}


def charger_communes() -> list:
    """Charge la liste des communes une seule fois (au premier appel)."""
    global _COMMUNES, _PAR_INSEE
    if _COMMUNES is None:
        _COMMUNES = _lire_communes()
        _PAR_INSEE = {c["code_insee"]: c for c in _COMMUNES}  # le code INSEE est unique
        print(f"{len(_COMMUNES)} communes chargées.")
    return _COMMUNES


def _format(c: dict) -> dict:
    """Une commune au format public (sans les champs internes)."""
    return {
        "nom": c["nom"],
        "code_insee": c["code_insee"],
        "codes_postaux": list(c["codes_postaux"]),
        "code_departement": c["code_departement"],
        "lat": c["lat"],
        "lon": c["lon"],
    }


def commune_par_insee(code_insee: str) -> dict | None:
    """Renvoie la commune (format public) qui porte ce code INSEE, ou None."""
    charger_communes()
    c = _PAR_INSEE.get(str(code_insee).strip().upper())
    return _format(c) if c else None


def _rechercher(saisie: str) -> list:
    """Communes correspondant à la saisie, de la meilleure à la moins bonne.

    Cherche par nom (début de nom en premier) et/ou par début de code postal.
    Les noms exacts passent d'abord, puis les plus peuplées en cas d'égalité.
    """
    mots = normaliser(saisie).split()
    if not mots:
        return []
    mots_cp = [m for m in mots if m.isdigit()]
    mots_nom = [m for m in mots if not m.isdigit()]
    premier = mots_nom[0] if mots_nom else ""

    trouves = []
    for v in charger_communes():
        if any(not any(cp.startswith(m) for cp in v["codes_postaux"]) for m in mots_cp):
            continue
        if any(m not in v["n"] for m in mots_nom):
            continue
        if not premier or v["n"].startswith(premier):
            rang = 0
        elif f" {premier}" in f" {v['n']}":
            rang = 1
        else:
            rang = 2
        trouves.append((rang, v["n"], v["code_insee"], v))

    trouves.sort(key=lambda t: t[:3])
    return [t[3] for t in trouves]


def _trouver_commune(texte: str, avec_position: bool = False) -> dict | None:
    """La commune désignée par un texte : nom, code postal ou code INSEE.

    Plusieurs résultats : le nom exact (sans tenir compte des majuscules ni des
    accents) d'abord, puis la plus peuplée. Un code INSEE (« 2B033 ») n'est
    utilisé que si le texte ne correspond à aucun nom ni code postal.
    Avec `avec_position=True`, les communes sans centre (lat/lon inconnus) sont ignorées.
    """
    if not isinstance(texte, str):
        return None
    mots = normaliser(texte).split()
    nom_demande = " ".join(m for m in mots if not m.isdigit())
    mots_cp = [m for m in mots if m.isdigit()]

    candidates = _rechercher(texte)
    if avec_position:
        candidates = [v for v in candidates if v["lat"] is not None]
    if candidates:
        def cle(v):
            exact = (not nom_demande or v["n"] == nom_demande) and all(
                any(cp == m for cp in v["codes_postaux"]) for m in mots_cp
            )
            return (0 if exact else 1, -v["population"], v["n"], v["code_insee"])
        return min(candidates, key=cle)
    par_insee = _PAR_INSEE.get(texte.strip().upper())
    return par_insee if par_insee and (not avec_position or par_insee["lat"] is not None) else None


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance à vol d'oiseau, en km, entre deux points GPS (formule de haversine)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * RAYON_TERRE_KM * math.asin(math.sqrt(a))


def _voisines_dans_rayon(lat0: float, lon0: float, code_insee, rayon_km: float) -> list:
    """Communes dont le centre est à moins de `rayon_km` du point donné.

    Renvoie des tuples (distance, code INSEE, commune) triés du plus proche au
    plus lointain. La commune qui porte `code_insee` est exclue.
    """
    voisines = []
    for v in charger_communes():
        if v["code_insee"] == code_insee or v["lat"] is None:
            continue
        # Pré-filtre rapide : 1 degré de latitude = 111 km.
        if abs(v["lat"] - lat0) * 111 > rayon_km:
            continue
        d = _distance_km(lat0, lon0, v["lat"], v["lon"])
        if d <= rayon_km:
            voisines.append((d, v["code_insee"], v))
    voisines.sort(key=lambda t: t[:2])
    return voisines


def chercher_commune(texte: str) -> dict | None:
    """Fonction du contrat (CONTRAT.md) : la commune qui correspond à un nom ou à un code postal.

    Accepte « Bastia », « bastia », « Saint-Étienne », « saint etienne », « 20600 »
    (ou un début de nom / de code). Plusieurs résultats : le nom exact (sans tenir
    compte des majuscules ni des accents) d'abord, puis la plus peuplée. Renvoie
    None si rien n'est trouvé, sinon :
        {"nom": "Bastia", "code_insee": "2B033", "codes_postaux": ["20200", "20600"],
         "code_departement": "2B", "lat": 42.6861, "lon": 9.424}
    `lat` et `lon` sont le centre de la commune.
    """
    commune = _trouver_commune(texte, avec_position=True)
    return None if commune is None else _format(commune)


def communes_voisines(commune: dict, rayon_km: float) -> list[dict]:
    """Fonction du contrat (CONTRAT.md, phase 2) : les communes autour d'une commune.

    `commune` est le dictionnaire renvoyé par `chercher_commune` (au moins `lat` et
    `lon`) ; `rayon_km` est un rayon en km. Renvoie la liste des communes du rayon,
    de la plus proche à la plus lointaine, la commune elle-même exclue, chacune au
    format de `chercher_commune` avec en plus `distance_km` (arrondie à 0,1 km) :
        {"nom": "Furiani", "code_insee": "2B120", "codes_postaux": ["20600"],
         "code_departement": "2B", "lat": 42.6333, "lon": 9.4333, "distance_km": 5.9}
    Lève ValueError si `commune` ou `rayon_km` sont invalides.
    """
    if isinstance(rayon_km, bool) or not isinstance(rayon_km, (int, float)) or not rayon_km >= 0:
        raise ValueError("Le rayon (rayon_km) doit être un nombre positif ou nul.")
    try:
        lat0, lon0 = float(commune["lat"]), float(commune["lon"])
    except (TypeError, KeyError, ValueError):
        raise ValueError("La commune doit être un dictionnaire avec lat et lon (voir chercher_commune).") from None
    voisines = _voisines_dans_rayon(lat0, lon0, commune.get("code_insee"), rayon_km)
    return [{**_format(v), "distance_km": round(d, 1)} for d, _, v in voisines]


def voisines_en_km(commune: str, n: int) -> list:
    """Communes situées à moins de `n` km de la commune donnée (utilisée par /api/CommunesVoisines).

    `commune` est un nom de ville (« Bastia », « saint etienne »), un code postal
    ou un code INSEE ; `n` est une distance en km (entier positif ou nul).
    Renvoie la liste des communes dont le centre est dans ce rayon, de la plus
    proche à la plus lointaine, la commune elle-même exclue, chacune au format :
        {"nom": "Furiani", "code_insee": "2B120", "codes_postaux": ["20600"],
         "code_departement": "2B", "lat": 42.6333, "lon": 9.4333}
    Lève CommuneIntrouvable si la commune n'existe pas, ValueError si `n` est invalide.
    """
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("La distance en km doit être un entier positif ou nul.")
    centre = _trouver_commune(commune)
    if centre is None:
        raise CommuneIntrouvable(f"Commune introuvable : {commune!r}.")
    if centre["lat"] is None:
        raise ValueError(f"La position de {centre['nom']} n'est pas connue.")
    voisines = _voisines_dans_rayon(centre["lat"], centre["lon"], centre["code_insee"], n)
    return [_format(v) for _, _, v in voisines]


# --------------------------------------------------------------------------
# Fonctions de recherche (renvoient du JSON)
# --------------------------------------------------------------------------
def communes(q: str = "", limite: int = 20) -> str | None:
    """Recherche des communes par code postal ou par nom (route /api/communes).

    Renvoie None si aucune commune n'existe pour cette saisie (le serveur
    répond alors `null`). Sinon une chaîne JSON, sans champs « requete » ni « nombre » :
        {"communes": [{"nom": "Bastia", "code_insee": "2B033",
                       "codes_postaux": ["20200", "20600"], "code_departement": "2B",
                       "lat": 42.6861, "lon": 9.424}]}
    """
    trouvees = [_format(v) for v in _rechercher(q)[:limite]]
    if not trouvees:
        return None
    return json.dumps({"communes": trouvees}, ensure_ascii=False)


def communes2(q: str = "", limite: int = 20) -> str:
    """Recherche des communes par code postal ou par nom, avec complétion (route /api/communes2).

    La saisie peut être partielle : « saint e », « 974 », « lyon 690 »…
    Renvoie toujours un objet JSON (liste vide si rien n'est trouvé) :
        {"nombre": 1,
         "communes": [{"nom": "Bastia", "code_insee": "2B033",
                       "codes_postaux": ["20200", "20600"], "code_departement": "2B",
                       "lat": 42.6861, "lon": 9.424}]}
    """
    trouvees = [_format(v) for v in _rechercher(q)[:limite]]
    return json.dumps({"nombre": len(trouvees), "communes": trouvees}, ensure_ascii=False)


def CommunesVoisines(commune: str, distance_km) -> str:
    """Route /api/CommunesVoisines : communes à moins de `distance_km` km, en JSON.

    `distance_km` est un entier (ou un texte qui en contient un, comme dans une
    URL). Renvoie :
        {"requete": "Bastia", "distance_km": 10,
         "commune": {...la commune cherchée...}, "nombre": 3, "communes": [...]}
    Lève CommuneIntrouvable si la commune n'existe pas, ValueError si
    `distance_km` n'est pas un entier positif ou nul.
    """
    try:
        if isinstance(distance_km, bool):
            raise ValueError
        if isinstance(distance_km, float) and not distance_km.is_integer():
            raise ValueError
        km = int(distance_km.strip() if isinstance(distance_km, str) else distance_km)
    except (TypeError, ValueError):
        raise ValueError("Le paramètre distance_km doit être un entier.") from None
    voisines = voisines_en_km(commune, km)
    centre = _format(_trouver_commune(commune))
    return json.dumps(
        {"requete": commune, "distance_km": km, "commune": centre,
         "nombre": len(voisines), "communes": voisines},
        ensure_ascii=False,
    )


def carburants(q: str = "") -> str:
    """Recherche un type de carburant, avec complétion (accents ignorés).

    Une saisie vide renvoie tous les carburants. Renvoie une chaîne JSON :
        {"requete": "gaz", "nombre": 2,
         "carburants": [{"id": "gazole", "nom": "Gazole", "detail": "Diesel B7"}, ...]}
    """
    motif = normaliser(q)
    trouves = [c for c in CARBURANTS if motif in normaliser(f"{c['nom']} {c['detail']}")]
    trouves.sort(key=lambda c: not normaliser(c["nom"]).startswith(motif))
    return json.dumps(
        {"requete": q, "nombre": len(trouves), "carburants": trouves},
        ensure_ascii=False,
    )


def _verifier_utilisateur(utilisateur) -> str:
    """Vérifie l'identifiant d'utilisateur : un texte non vide de 200 caractères au plus."""
    if not isinstance(utilisateur, str) or not utilisateur.strip():
        raise ValueError("L'identifiant de l'utilisateur doit être un texte non vide.")
    if len(utilisateur) > 200:
        raise ValueError("L'identifiant de l'utilisateur est trop long (200 caractères au plus).")
    return utilisateur


def enregistrer_choix(utilisateur: str, code_insee: str, carburant_id, cp: str | None = None) -> str:
    """Enregistre en mémoire le choix d'un utilisateur (il remplace son choix précédent).

    `utilisateur` est l'identifiant de l'utilisateur (un texte choisi par l'appelant).
    La commune est identifiée par son code INSEE ; `cp` (facultatif) est le code
    postal choisi : il doit appartenir à la commune. `carburant_id` est soit un
    identifiant (choix simple), soit une liste d'identifiants (choix multiple).
    Les valeurs sont vérifiées, sinon une ValueError est levée.

    Choix simple :
        {"code_insee": "2B033", "ville": "Bastia", "code_postal": "20600",
         "departement": "2B", "choix_multiple": false,
         "carburant": "Gazole", "carburant_id": "gazole", "date": "2026-10-11T14:32:10"}
    Choix multiple : "carburants" et "carburants_id" (listes) remplacent
    "carburant" et "carburant_id", et "choix_multiple" vaut true.
    Renvoie une chaîne JSON {"enregistre": true, "utilisateur": "...", "choix": {...}}.
    """
    utilisateur = _verifier_utilisateur(utilisateur)
    commune = commune_par_insee(code_insee)
    if commune is None:
        raise ValueError("Commune inconnue (code INSEE).")
    if cp is not None and cp not in commune["codes_postaux"]:
        raise ValueError("Ce code postal n'appartient pas à cette commune.")

    multiple = isinstance(carburant_id, (list, tuple))
    ids = list(carburant_id) if multiple else [carburant_id]
    if not ids:
        raise ValueError("Aucun carburant choisi.")
    if not all(isinstance(i, str) for i in ids):
        raise ValueError("Identifiant de carburant invalide.")
    ids = list(dict.fromkeys(ids))  # supprime les doublons en gardant l'ordre
    par_id = {c["id"]: c for c in CARBURANTS}
    inconnus = [i for i in ids if i not in par_id]
    if inconnus:
        raise ValueError("Carburant inconnu : " + ", ".join(inconnus) if multiple else "Carburant inconnu.")

    choix_ = {
        "code_insee": commune["code_insee"],
        "ville": commune["nom"],
        "code_postal": cp,
        "departement": commune["code_departement"],
        "choix_multiple": multiple,
    }
    if multiple:
        choix_["carburants"] = [par_id[i]["nom"] for i in ids]
        choix_["carburants_id"] = ids
    else:
        choix_["carburant"] = par_id[ids[0]]["nom"]
        choix_["carburant_id"] = ids[0]
    choix_["date"] = datetime.now().isoformat(timespec="seconds")

    with _VERROU_CHOIX:
        _CHOIX[utilisateur] = choix_
    return json.dumps({"enregistre": True, "utilisateur": utilisateur, "choix": choix_}, ensure_ascii=False)


def lire_choix(utilisateur: str) -> str:
    """Renvoie le choix de cet utilisateur (JSON), ou {} s'il n'en a pas encore."""
    utilisateur = _verifier_utilisateur(utilisateur)
    with _VERROU_CHOIX:
        return json.dumps(_CHOIX.get(utilisateur, {}), ensure_ascii=False)


def utilisateurs() -> list:
    """La liste des identifiants des utilisateurs qui ont un choix enregistré."""
    with _VERROU_CHOIX:
        return list(_CHOIX)


def tous_les_choix() -> str:
    """Le choix de chaque utilisateur, en JSON : {"identifiant": {choix}, ...}."""
    with _VERROU_CHOIX:
        return json.dumps(_CHOIX, ensure_ascii=False)


def supprimer_choix(utilisateur: str) -> bool:
    """Efface le choix de cet utilisateur. Renvoie True s'il en avait un, False sinon."""
    utilisateur = _verifier_utilisateur(utilisateur)
    with _VERROU_CHOIX:
        return _CHOIX.pop(utilisateur, None) is not None


def choix(utilisateur: str, corps: dict | None = None) -> str:
    """API choix : sans corps (GET) lit le choix de l'utilisateur, avec corps (POST) l'enregistre.

    Le corps est un dictionnaire :
        {"code_insee": "2B033", "cp": "20600", "carburant_id": "gazole"}        # choix simple
        {"code_insee": "2B033", "cp": "20600", "carburants": ["gazole", "e85"]}  # choix multiple
    (`cp` est facultatif). Lève ValueError si le corps ou l'identifiant sont invalides.
    """
    if corps is None:
        return lire_choix(utilisateur)
    if not isinstance(corps, dict):
        raise ValueError("Corps JSON invalide.")
    if "carburants" in corps:  # choix multiple : liste d'identifiants
        if not isinstance(corps["carburants"], list):
            raise ValueError("« carburants » doit être une liste.")
        carburant = [str(x) for x in corps["carburants"]]
    else:  # choix simple : un seul identifiant
        carburant = str(corps.get("carburant_id", ""))
    cp = corps.get("cp")
    return enregistrer_choix(
        utilisateur, str(corps.get("code_insee", "")), carburant, None if cp in (None, "") else str(cp)
    )


# Anciens noms des fonctions, gardés pour ne rien casser.
rechercher_communes = communes
rechercher_ville = communes2
rechercher_carburant = carburants
rechercher_communes_voisines = CommunesVoisines


# --------------------------------------------------------------------------
# Page web
# --------------------------------------------------------------------------
PAGE = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ville et carburant</title>
<style>
  :root {
    --fond: #edf0f4;
    --carte: #ffffff;
    --encre: #14213d;
    --discret: #5b677a;
    --trait: #c4cdd9;
    --accent: #1b4db5;
    --survol: #e6eefb;
    --rayon: 8px;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    min-height: 100vh;
    background: var(--fond);
    color: var(--encre);
    font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    display: flex;
    justify-content: center;
    align-items: flex-start;
    padding: 8vh 16px 32px;
  }
  main {
    width: 100%;
    max-width: 520px;
    background: var(--carte);
    border: 1px solid var(--trait);
    border-radius: var(--rayon);
    padding: 28px;
  }
  h1 { margin: 0 0 4px; font-size: 1.5rem; line-height: 1.2; }
  .intro { margin: 0 0 24px; color: var(--discret); }
  .champ { position: relative; margin-bottom: 20px; }
  label { display: block; margin-bottom: 6px; font-weight: 600; }
  input[type=text] {
    width: 100%;
    padding: 11px 12px;
    font: inherit;
    color: inherit;
    background: #fff;
    border: 1px solid var(--trait);
    border-radius: var(--rayon);
  }
  input[type=text]::placeholder { color: #8b95a5; }
  input[type=text]:focus-visible {
    outline: 3px solid color-mix(in srgb, var(--accent) 35%, transparent);
    border-color: var(--accent);
  }
  ul.liste {
    position: absolute;
    z-index: 10;
    left: 0; right: 0;
    margin: 4px 0 0;
    padding: 4px;
    list-style: none;
    max-height: 288px;
    overflow-y: auto;
    background: #fff;
    border: 1px solid var(--trait);
    border-radius: var(--rayon);
    box-shadow: 0 8px 24px rgba(20, 33, 61, .12);
  }
  ul.liste[hidden] { display: none; }
  ul.liste li {
    display: flex;
    gap: 12px;
    align-items: baseline;
    padding: 8px 10px;
    border-radius: 6px;
    cursor: pointer;
  }
  ul.liste li.actif { background: var(--survol); }
  ul.liste li.vide { color: var(--discret); cursor: default; }
  .cp { font-variant-numeric: tabular-nums; font-weight: 600; min-width: 4.2em; }
  .detail { margin-left: auto; color: var(--discret); font-size: .875rem; white-space: nowrap; }
  .entete { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
  .entete label { margin: 0; }
  .bascule { position: relative; display: inline-flex; align-items: center; gap: 8px; font-weight: 400; font-size: .9rem; cursor: pointer; }
  .bascule input { position: absolute; opacity: 0; width: 1px; height: 1px; }
  .piste { position: relative; width: 36px; height: 20px; border-radius: 10px; background: #a9b4c6; transition: background .15s; }
  .piste::after { content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: left .15s; }
  .bascule input:checked + .piste { background: var(--accent); }
  .bascule input:checked + .piste::after { left: 18px; }
  .bascule input:focus-visible + .piste { outline: 3px solid color-mix(in srgb, var(--accent) 35%, transparent); outline-offset: 2px; }
  #bloc-combo[hidden], #bloc-cases[hidden] { display: none; }
  #bloc-cases { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .case { display: flex; align-items: center; gap: 10px; margin: 0; padding: 10px 12px; font-weight: 400; cursor: pointer;
          border: 1px solid var(--trait); border-radius: var(--rayon); }
  .case:has(input:checked) { border-color: var(--accent); background: var(--survol); }
  .case input { width: 18px; height: 18px; margin: 0; accent-color: var(--accent); }
  .case .nom { display: block; font-weight: 600; }
  .case .detail { display: block; margin-left: 0; font-size: .8rem; white-space: normal; }
  @media (max-width: 420px) { #bloc-cases { grid-template-columns: 1fr; } }
  button#enregistrer {
    font: inherit;
    font-weight: 600;
    color: #fff;
    background: var(--accent);
    border: 0;
    border-radius: var(--rayon);
    padding: 11px 18px;
    cursor: pointer;
  }
  button#enregistrer:disabled { background: #a9b4c6; cursor: not-allowed; }
  button#enregistrer:focus-visible { outline: 3px solid color-mix(in srgb, var(--accent) 35%, transparent); outline-offset: 2px; }
  #statut { margin: 12px 0 0; font-size: .875rem; color: var(--discret); word-break: break-all; }
  #statut.erreur { color: #b3261e; }
  #resume {
    margin: 28px 0 0;
    padding-top: 20px;
    border-top: 1px solid var(--trait);
  }
  #resume dt { color: var(--discret); font-size: .875rem; }
  #resume dd { margin: 0 0 12px; font-weight: 600; min-height: 1.5em; }
</style>
</head>
<body>
<main>
  <h1>Ville et carburant</h1>
  <p class="intro">Tapez le début d’une ville ou d’un code postal, puis choisissez votre carburant.</p>

  <div class="champ">
    <label for="ville">Ville</label>
    <input type="text" id="ville" role="combobox" autocomplete="off" spellcheck="false"
           placeholder="Ex. : Lyon, 97400, Saint-Denis…"
           aria-autocomplete="list" aria-expanded="false" aria-controls="liste-ville">
    <ul class="liste" id="liste-ville" role="listbox" aria-label="Villes proposées" hidden></ul>
  </div>

  <div class="champ">
    <div class="entete">
      <label id="titre-carburant" for="carburant">Type de carburant</label>
      <label class="bascule">
        <input type="checkbox" id="multiple" role="switch">
        <span class="piste" aria-hidden="true"></span>Choix multiple
      </label>
    </div>
    <div id="bloc-combo">
      <input type="text" id="carburant" role="combobox" autocomplete="off" spellcheck="false"
             placeholder="Choisir un carburant"
             aria-autocomplete="list" aria-expanded="false" aria-controls="liste-carburant">
      <ul class="liste" id="liste-carburant" role="listbox" aria-label="Carburants" hidden></ul>
    </div>
    <div id="bloc-cases" role="group" aria-labelledby="titre-carburant" hidden></div>
  </div>

  <dl id="resume" aria-live="polite">
    <dt>Ville choisie</dt><dd id="r-ville">—</dd>
    <dt id="r-titre-carburant">Carburant choisi</dt><dd id="r-carburant">—</dd>
  </dl>
  <button type="button" id="enregistrer" disabled>Valider</button>
  <p id="statut" role="status"></p>
</main>

<script>
const echapper = (s) => String(s).replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const sansAccents = (s) => s.toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f]/g, "");

/**
 * Combobox générique avec autocomplétion et navigation au clavier.
 *  - chercher(saisie, signal) -> Promise<tableau d'éléments>
 *  - texte(élément)           -> texte placé dans le champ après sélection
 *  - ligne(élément)           -> HTML d'une proposition
 *  - ouvrirAuFocus            -> afficher la liste dès que le champ est actif
 */
function creerCombobox({ champ, liste, chercher, texte, ligne, surChoix,
                         minCaracteres = 1, delai = 0, ouvrirAuFocus = false }) {
  let elements = [], actif = -1, minuteur = null, controleur = null;

  const ouvrir = () => { liste.hidden = false; champ.setAttribute("aria-expanded", "true"); };
  const fermer = () => {
    liste.hidden = true;
    champ.setAttribute("aria-expanded", "false");
    champ.removeAttribute("aria-activedescendant");
    actif = -1;
  };

  function activer(i) {
    const lignes = liste.querySelectorAll("[role=option]");
    if (!lignes.length) return;
    actif = (i + lignes.length) % lignes.length;
    lignes.forEach((li, k) => {
      li.classList.toggle("actif", k === actif);
      li.setAttribute("aria-selected", k === actif ? "true" : "false");
    });
    champ.setAttribute("aria-activedescendant", lignes[actif].id);
    lignes[actif].scrollIntoView({ block: "nearest" });
  }

  function choisir(i) {
    const element = elements[i];
    if (!element) return;
    champ.value = texte(element);
    fermer();
    surChoix(element);
  }

  function afficher(message) {
    liste.innerHTML = "";
    if (message) {
      liste.innerHTML = '<li class="vide">' + echapper(message) + "</li>";
    } else {
      elements.forEach((element, i) => {
        const li = document.createElement("li");
        li.id = liste.id + "-" + i;
        li.setAttribute("role", "option");
        li.setAttribute("aria-selected", "false");
        li.innerHTML = ligne(element);
        li.addEventListener("mousedown", (e) => e.preventDefault()); // garde le focus
        li.addEventListener("click", () => choisir(i));
        li.addEventListener("mousemove", () => { if (actif !== i) activer(i); });
        liste.appendChild(li);
      });
    }
    ouvrir();
    if (!message) activer(0);
  }

  async function lancer() {
    const saisie = champ.value.trim();
    if (saisie.length < minCaracteres) { elements = []; fermer(); return; }
    if (controleur) controleur.abort();
    controleur = new AbortController();
    try {
      elements = await chercher(saisie, controleur.signal);
      afficher(elements.length ? "" : "Aucun résultat");
    } catch (erreur) {
      if (erreur.name === "AbortError") return;
      elements = [];
      afficher("Recherche impossible, réessayez.");
    }
  }

  champ.addEventListener("input", () => {
    surChoix(null);
    clearTimeout(minuteur);
    minuteur = setTimeout(lancer, delai);
  });
  if (ouvrirAuFocus) {
    champ.addEventListener("focus", lancer);
    champ.addEventListener("click", () => { if (liste.hidden) lancer(); });
  }
  champ.addEventListener("blur", fermer);
  champ.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (liste.hidden) lancer(); else activer(actif + 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (!liste.hidden) activer(actif - 1);
    } else if (e.key === "Enter") {
      if (!liste.hidden && actif >= 0 && elements.length) { e.preventDefault(); choisir(actif); }
    } else if (e.key === "Escape") {
      fermer();
    }
  });
}

/* ---------- État du formulaire ---------- */
let villeChoisie = null;
let carburantsChoisis = [];   // un seul élément en choix simple, un ou plusieurs en choix multiple
let derniereValidation = null;  // choix déjà validé : le bouton reste grisé tant qu'il ne change pas
let tousCarburants = [];

const rVille = document.getElementById("r-ville");
const rCarburant = document.getElementById("r-carburant");
const bouton = document.getElementById("enregistrer");
const statut = document.getElementById("statut");
const caseMultiple = document.getElementById("multiple");
const blocCombo = document.getElementById("bloc-combo");
const blocCases = document.getElementById("bloc-cases");
const champCarburant = document.getElementById("carburant");
const estMultiple = () => caseMultiple.checked;

const cleChoix = () =>
  villeChoisie && carburantsChoisis.length
    ? [villeChoisie.code_insee, villeChoisie.cp, estMultiple() ? "multiple" : "simple",
       carburantsChoisis.map((c) => c.id).sort().join(",")].join("|")
    : null;

function majBouton() {
  rVille.textContent = villeChoisie ? villeChoisie.cp + " – " + villeChoisie.nom : "—";
  rCarburant.textContent = carburantsChoisis.length ? carburantsChoisis.map((c) => c.nom).join(", ") : "—";
  const cle = cleChoix();
  bouton.disabled = !cle || cle === derniereValidation;
  statut.textContent = "";
  statut.className = "";
}

bouton.addEventListener("click", async () => {
  const cle = cleChoix();
  const corps = { code_insee: villeChoisie.code_insee, cp: villeChoisie.cp };
  if (estMultiple()) corps.carburants = carburantsChoisis.map((c) => c.id);
  else corps.carburant_id = carburantsChoisis[0].id;
  try {
    const reponse = await fetch("/api/choix", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corps),
    });
    const donnees = await reponse.json();
    if (!reponse.ok) throw new Error(donnees.erreur || "Erreur " + reponse.status);
    derniereValidation = cle;
    bouton.disabled = true;
  } catch (erreur) {
    statut.className = "erreur";
    statut.textContent = "Enregistrement impossible : " + erreur.message;
  }
});

/* ---------- Combobox 1 : villes ---------- */
creerCombobox({
  champ: document.getElementById("ville"),
  liste: document.getElementById("liste-ville"),
  delai: 120,
  chercher: async (saisie, signal) => {
    const reponse = await fetch("/api/communes2?q=" + encodeURIComponent(saisie), { signal });
    if (!reponse.ok) throw new Error("HTTP " + reponse.status);
    const communes = (await reponse.json()).communes;
    // Une ligne par code postal : « 20200 – Bastia », « 20600 – Bastia »…
    const chiffres = saisie.match(/\\d+/g) || [];
    const lignes = [];
    communes.forEach((c) => c.codes_postaux.forEach((cp) => {
      if (!chiffres.length || chiffres.some((m) => cp.startsWith(m)))
        lignes.push({ cp, nom: c.nom, code_insee: c.code_insee, dep: c.code_departement });
    }));
    return lignes.slice(0, 30);
  },
  texte: (v) => v.cp + " – " + v.nom,
  ligne: (v) => '<span class="cp">' + echapper(v.cp) + "</span><span>" + echapper(v.nom) + "</span>" +
                '<span class="detail">' + echapper(v.dep) + "</span>",
  surChoix: (v) => { villeChoisie = v; majBouton(); },
});

/* ---------- Carburant, choix simple : combobox ---------- */
creerCombobox({
  champ: champCarburant,
  liste: document.getElementById("liste-carburant"),
  minCaracteres: 0,
  ouvrirAuFocus: true,
  chercher: async (saisie, signal) => {
    const reponse = await fetch("/api/carburants?q=" + encodeURIComponent(saisie), { signal });
    if (!reponse.ok) throw new Error("HTTP " + reponse.status);
    return (await reponse.json()).carburants;
  },
  texte: (c) => c.nom,
  ligne: (c) => "<span>" + echapper(c.nom) + '</span><span class="detail">' + echapper(c.detail) + "</span>",
  surChoix: (c) => { carburantsChoisis = c ? [c] : []; majBouton(); },
});

/* ---------- Carburant, choix multiple : cases à cocher ---------- */
function construireCases() {
  blocCases.innerHTML = "";
  tousCarburants.forEach((c) => {
    const etiquette = document.createElement("label");
    etiquette.className = "case";
    etiquette.innerHTML = '<input type="checkbox" value="' + echapper(c.id) + '">' +
      '<span><span class="nom">' + echapper(c.nom) + '</span><span class="detail">' + echapper(c.detail) + "</span></span>";
    etiquette.querySelector("input").addEventListener("change", () => {
      carburantsChoisis = [...blocCases.querySelectorAll("input:checked")]
        .map((i) => tousCarburants.find((x) => x.id === i.value));
      majBouton();
    });
    blocCases.appendChild(etiquette);
  });
}

fetch("/api/carburants")
  .then((r) => r.json())
  .then((d) => { tousCarburants = d.carburants; construireCases(); })
  .catch(() => { blocCases.textContent = "Liste des carburants indisponible."; });

/* ---------- Bouton « Choix multiple » ---------- */
caseMultiple.addEventListener("change", () => {
  const multiple = estMultiple();
  blocCombo.hidden = multiple;
  blocCases.hidden = !multiple;
  champCarburant.value = "";
  blocCases.querySelectorAll("input").forEach((i) => { i.checked = false; });
  carburantsChoisis = [];
  document.getElementById("titre-carburant").textContent = multiple ? "Types de carburant" : "Type de carburant";
  document.getElementById("r-titre-carburant").textContent = multiple ? "Carburants choisis" : "Carburant choisi";
  majBouton();
});
</script>
</body>
</html>
"""
