"""Entraînement du modèle de risque de pénurie à 48 heures (action 9).

Script lancé une seule fois, sur l'ordinateur d'un membre du groupe :
    uv run python entrainer_modele.py

Méthode (voir prompts/05_modele.md et SUIVI_modele.md) :
1. Télécharger les archives 2010, 2016 et 2022 et construire le tableau
   « une ligne par département, par jour et par groupe de carburant ».
2. (à venir) Cible, entrées, règle simple, modèles, test sur 2022, sauvegarde.
"""

import math
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import joblib
import pandas as pd
import requests
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# --- Paramètres ---------------------------------------------------------------

URL_ARCHIVE = "https://donnees.roulez-eco.fr/opendata/annee/{annee}"
# Toutes les années disponibles, de 2010 à 2025 (téléchargées le 08/10/2026).
# Crises : octobre 2010, mai 2016, septembre 2017, novembre-décembre 2018,
# décembre 2019, septembre-novembre 2022, mars 2023. Les autres années, calmes,
# servent à mesurer les fausses alertes.
ANNEES = list(range(2010, 2026))

# Carburants interchangeables regroupés : un automobiliste « essence » peut
# prendre du SP95, de l'E10 ou du SP98. E85 et GPLc demandent un véhicule
# adapté et sont vendus par trop peu de stations : ils ne servent pas à l'entraînement.
GROUPES = {
    "gazole": ["Gazole"],
    "essence": ["SP95", "E10", "SP98"],
}

# Une rupture (ou fermeture) de plus de 30 jours, ou sans fin,
# correspond à un carburant que la station ne vend plus (ou à une station fermée).
DUREE_MAX = timedelta(days=30)

# En dessous de 20 stations, le taux d'un département n'est pas fiable :
# une seule station en rupture suffit à faire 5 % ou plus.
MIN_STATIONS = 20

# Mois de crise connus, pour comparer aux chiffres de référence (année -> mois).
MOIS_CRISE = {2010: 10, 2016: 5, 2022: 10}

# Périodes de tension mesurées sur les archives (95e centile du taux > 2 %) :
# la crise ne dure pas qu'un mois, surtout en 2022 (septembre à décembre).
MOIS_TENSION = {2010: [10, 11], 2016: [5, 6], 2017: [9], 2018: [11, 12], 2019: [12],
                2022: [9, 10, 11, 12], 2023: [3, 4]}

# Délai réseau : 10 s pour se connecter, 300 s max entre deux morceaux reçus.
DELAI_RESEAU = (10, 300)

# Les 96 départements de métropole (01 à 95 sans 20, plus 2A et 2B).
DEPARTEMENTS = [f"{numero:02d}" for numero in range(1, 96) if numero != 20] + ["2A", "2B"]

# Étape 2 : un département est « rouge » à partir de 20 % de stations à sec
# (même seuil que tension.py). On prédit s'il le sera d'ici 2 jours.
SEUIL_ROUGE = 0.20
HORIZON_JOURS = 2

# Voisins : départements dont le centre est à moins de 120 km.
# Mesuré : 6 voisins en médiane, au moins 1 pour chacun ; la Corse n'a que la Corse.
RAYON_VOISINS_KM = 120

# Une crise (« épisode ») commence au premier jour rouge après 7 jours sans rouge.
JOURS_CALME = 7

DOSSIER_ARCHIVES = Path(__file__).parent / "data" / "archives"


# --- Étape 1a : téléchargement ------------------------------------------------


def telecharger_archive(annee: int) -> Path:
    """Télécharge l'archive zip d'une année dans data/archives/ (une seule fois).

    Le fichier est écrit en flux, morceau par morceau : on ne garde jamais
    tout le zip en mémoire. S'il existe déjà, on ne le retélécharge pas.
    """
    chemin = DOSSIER_ARCHIVES / f"PrixCarburants_annuel_{annee}.zip"
    if chemin.exists():
        return chemin

    DOSSIER_ARCHIVES.mkdir(parents=True, exist_ok=True)
    url = URL_ARCHIVE.format(annee=annee)
    temporaire = chemin.with_suffix(".part")
    print(f"Téléchargement de {url} ...")
    try:
        with requests.get(url, stream=True, timeout=DELAI_RESEAU) as reponse:
            reponse.raise_for_status()
            with open(temporaire, "wb") as fichier:
                for morceau in reponse.iter_content(chunk_size=1024 * 1024):
                    fichier.write(morceau)
    except requests.RequestException as erreur:
        temporaire.unlink(missing_ok=True)
        raise SystemExit(
            f"L'archive {annee} n'a pas pu être téléchargée : {erreur}\n"
            f"Solution : la télécharger avec un navigateur et la déposer ici : {chemin}"
        )

    if not zipfile.is_zipfile(temporaire):
        temporaire.unlink()
        raise SystemExit(f"Le fichier reçu pour {annee} n'est pas un zip.")
    temporaire.rename(chemin)  # renommé seulement une fois complet
    return chemin


# --- Étape 1b : lecture du XML ------------------------------------------------


def departement(code_postal: str) -> str:
    """Code département à partir du code postal.

    Les 2 premiers chiffres, sauf en Corse (200 et 201 -> 2A, sinon 2B)
    et en outre-mer (3 premiers chiffres : 971, 972...).
    """
    cp = code_postal.strip().zfill(5)
    if cp.startswith("20"):
        return "2A" if cp[:3] in ("200", "201") else "2B"
    if cp.startswith("97"):
        return cp[:3]
    return cp[:2]


def zone_departement(code: str) -> str:
    """Zone d'un département : continent, Corse ou outre-mer (pour les contrôles)."""
    if code in ("2A", "2B"):
        return "Corse"
    if code.startswith("97"):
        return "outre-mer"
    return "continent"


def lire_date(texte: str) -> datetime:
    """Lit les deux formats rencontrés : '2010-11-03 12:19:00' et '2022-10-11T08:31:05'."""
    return datetime.fromisoformat(texte.replace(" ", "T"))


def lire_coordonnee(texte: str | None) -> float | None:
    """Latitude ou longitude en degrés. Les archives l'écrivent × 100 000 (4620114 = 46.20114)."""
    try:
        valeur = float(texte)
    except (TypeError, ValueError):
        return None
    if valeur == 0:
        return None
    return valeur / 100_000 if abs(valeur) > 1000 else valeur


def lire_periode(balise: ET.Element, compteur: dict,
                 fin_par_defaut: datetime | None = None) -> tuple[datetime, datetime] | None:
    """Début et fin d'une rupture ou d'une fermeture, ou None si elle est écartée.

    Le compteur garde la trace de chaque motif d'exclusion, pour le contrôle.
    fin_par_defaut (année en cours seulement) : une rupture « temporaire » encore en cours
    n'a pas de fin ; on la fait durer jusqu'à l'heure du fichier.
    """
    if not balise.get("debut"):
        compteur["vides"] += 1
        return None
    en_cours = fin_par_defaut is not None and balise.get("type") == "temporaire"
    if not balise.get("fin") and not en_cours:
        compteur["sans_fin"] += 1
        return None
    try:
        debut = lire_date(balise.get("debut"))
        fin = lire_date(balise.get("fin")) if balise.get("fin") else fin_par_defaut
    except ValueError:
        compteur["date_illisible"] += 1
        return None
    if fin < debut or fin - debut > DUREE_MAX:
        compteur["plus_de_30_jours"] += 1
        return None
    return debut, fin


def lire_archive(chemin_zip: Path, fin_par_defaut: datetime | None = None) -> dict[str, pd.DataFrame]:
    """Lit le XML d'une archive en flux et renvoie quatre tableaux :

    - stations   : id, departement, lat, lon ;
    - ventes     : id, carburant (une ligne par carburant vendu) ;
    - ruptures   : id, carburant, debut, fin (ruptures retenues) ;
    - fermetures : id, type, debut, fin (fermetures temporaires retenues).

    iterparse lit le fichier balise par balise : on traite chaque <pdv>,
    puis on le vide (clear) pour ne pas garder 378 Mo en mémoire.
    """
    stations, ventes, ruptures, fermetures = [], [], [], []
    ecart_ruptures = {"vides": 0, "sans_fin": 0, "plus_de_30_jours": 0, "date_illisible": 0}
    ecart_fermetures = dict.fromkeys(ecart_ruptures, 0)

    with zipfile.ZipFile(chemin_zip) as archive:
        nom_xml = next(nom for nom in archive.namelist() if nom.lower().endswith(".xml"))
        with archive.open(nom_xml) as flux:
            for _, pdv in ET.iterparse(flux, events=("end",)):
                if pdv.tag != "pdv":
                    continue
                id_station = pdv.get("id")
                stations.append((
                    id_station,
                    departement(pdv.get("cp", "")),
                    lire_coordonnee(pdv.get("latitude")),
                    lire_coordonnee(pdv.get("longitude")),
                ))
                vendus = {p.get("nom") for p in pdv.iter("prix") if p.get("nom")}

                for balise in pdv.iter("rupture"):
                    if not balise.get("nom"):
                        ecart_ruptures["vides"] += 1  # balise <rupture/> sans carburant
                        continue
                    if balise.get("type") == "definitive":
                        continue  # depuis 2023 environ : carburant que la station ne vend plus
                    periode = lire_periode(balise, ecart_ruptures, fin_par_defaut)
                    if periode:
                        ruptures.append((id_station, balise.get("nom"), *periode))
                        vendus.add(balise.get("nom"))

                for balise in pdv.iter("fermeture"):
                    periode = lire_periode(balise, ecart_fermetures)
                    if periode:
                        fermetures.append((id_station, balise.get("type", ""), *periode))

                ventes.extend((id_station, carburant) for carburant in vendus)
                pdv.clear()  # libère la mémoire de cette station

    print(f"  {len(stations)} stations, {len(ruptures)} ruptures et "
          f"{len(fermetures)} fermetures retenues")
    print(f"  ruptures écartées : {ecart_ruptures}")
    print(f"  fermetures écartées : {ecart_fermetures}")
    return {
        "stations": pd.DataFrame(stations, columns=["id", "departement", "lat", "lon"]),
        "ventes": pd.DataFrame(ventes, columns=["id", "carburant"]),
        "ruptures": pd.DataFrame(ruptures, columns=["id", "carburant", "debut", "fin"]),
        "fermetures": pd.DataFrame(fermetures, columns=["id", "type", "debut", "fin"]),
    }


def extraire_annee(annee: int) -> dict[str, pd.DataFrame]:
    """Extraction d'une année, mise en cache en CSV dans data/archives/.

    La lecture du XML prend quelques minutes : on ne la fait qu'une fois.
    """
    caches = {nom: DOSSIER_ARCHIVES / f"extrait_{annee}_{nom}.csv"
              for nom in ["stations", "ventes", "ruptures", "fermetures"]}
    if all(chemin.exists() for chemin in caches.values()):
        return {
            nom: pd.read_csv(
                chemin,
                dtype={"id": str, "departement": str, "type": str},
                parse_dates=["debut", "fin"] if nom in ("ruptures", "fermetures") else False,
            )
            for nom, chemin in caches.items()
        }

    chemin_zip = telecharger_archive(annee)
    print(f"Lecture de l'archive {annee} (quelques minutes) ...")
    extrait = lire_archive(chemin_zip)
    for nom, tableau in extrait.items():
        tableau.to_csv(caches[nom], index=False)
    return extrait


# --- Étape 1c : tableau département × jour × groupe ----------------------------


def etaler_par_jour(periodes: pd.DataFrame) -> pd.DataFrame:
    """Transforme chaque période (debut, fin) en une ligne par jour touché.

    Exemple : une rupture du 15/10 à 22 h au 17/10 à 8 h donne 3 lignes
    (15, 16 et 17 octobre). Un jour compte même si la période ne dure que 2 heures.
    """
    premier_jour = periodes["debut"].dt.normalize()
    nb_jours = (periodes["fin"].dt.normalize() - premier_jour).dt.days + 1
    lignes = periodes.loc[periodes.index.repeat(nb_jours)].copy()
    rang = lignes.groupby(level=0).cumcount()  # 0, 1, 2... pour chaque période
    lignes["jour"] = premier_jour.loc[lignes.index] + pd.to_timedelta(rang, unit="D")
    return lignes.reset_index(drop=True)


def tableau_groupe(extrait: dict[str, pd.DataFrame], groupe: str, annee: int) -> pd.DataFrame:
    """Une ligne par département et par jour pour un groupe de carburants.

    Une station compte « en rupture » un jour donné si TOUS les carburants
    du groupe qu'elle vend sont en rupture ce jour-là : c'est le point de vue
    de l'automobiliste, qui repart sans pouvoir faire le plein.
    Pour le gazole (un seul carburant), cela revient à « le gazole est en rupture ».
    """
    carburants = GROUPES[groupe]
    dept_station = extrait["stations"].drop_duplicates("id").set_index("id")["departement"]

    # Combien de carburants du groupe chaque station vend-elle ?
    ventes = extrait["ventes"][extrait["ventes"]["carburant"].isin(carburants)]
    nb_vendus = ventes.groupby("id")["carburant"].nunique()

    def compter_a_sec(lignes: pd.DataFrame) -> pd.Series:
        """Stations à sec par département et par jour : tous leurs carburants du groupe en rupture."""
        nb_en_rupture = lignes.groupby(["id", "jour"])["carburant"].nunique().reset_index()
        nb_en_rupture["vendus"] = nb_en_rupture["id"].map(nb_vendus)
        a_sec = nb_en_rupture[nb_en_rupture["carburant"] >= nb_en_rupture["vendus"]].copy()
        a_sec["departement"] = a_sec["id"].map(dept_station)
        return a_sec.groupby(["departement", "jour"]).size()

    # Pour chaque station et chaque jour : combien de ces carburants sont en rupture ?
    ruptures = extrait["ruptures"][extrait["ruptures"]["carburant"].isin(carburants)]
    par_jour = etaler_par_jour(ruptures)
    par_jour = par_jour[par_jour["jour"].dt.year == annee]
    nb_ruptures = compter_a_sec(par_jour)

    # « Photo à midi » : la rupture est en cours à 12 h. C'est ce que voit le flux en direct,
    # qui ne montre que les ruptures en cours au moment où on l'interroge.
    midi = par_jour["jour"] + pd.Timedelta(hours=12)
    nb_ruptures_photo = compter_a_sec(par_jour[(par_jour["debut"] <= midi) & (par_jour["fin"] > midi)])

    # Colonne d'analyse (pas une entrée du modèle) : nombre d'épisodes de rupture,
    # une station qui retombe en rupture le même jour compte plusieurs fois.
    par_jour["departement"] = par_jour["id"].map(dept_station)
    nb_evenements = par_jour.groupby(["departement", "jour"]).size()

    # Grille complète : tous les départements × tous les jours (0 si rien ce jour-là).
    nb_stations = ventes.drop_duplicates("id")["id"].map(dept_station).value_counts()
    grille = pd.MultiIndex.from_product(
        [nb_stations.index, pd.date_range(f"{annee}-01-01", f"{annee}-12-31", freq="D")],
        names=["departement", "jour"],
    )
    tableau = pd.DataFrame(index=grille)
    tableau["nb_ruptures"] = nb_ruptures.reindex(grille, fill_value=0).astype(int)
    tableau["nb_ruptures_photo"] = nb_ruptures_photo.reindex(grille, fill_value=0).astype(int)
    tableau["nb_evenements"] = nb_evenements.reindex(grille, fill_value=0).astype(int)
    tableau = tableau.reset_index()
    tableau.insert(1, "groupe", groupe)
    tableau["nb_stations"] = tableau["departement"].map(nb_stations).astype(int)
    tableau["taux"] = tableau["nb_ruptures"] / tableau["nb_stations"]
    tableau["taux_photo"] = tableau["nb_ruptures_photo"] / tableau["nb_stations"]
    tableau["fiable"] = tableau["nb_stations"] >= MIN_STATIONS
    return tableau


def fermetures_par_jour(extrait: dict[str, pd.DataFrame], annee: int) -> pd.Series:
    """Colonne d'analyse : nombre de stations fermées temporairement, par département et par jour.

    Absente du flux en direct, elle ne peut pas servir d'entrée au modèle.
    """
    dept_station = extrait["stations"].drop_duplicates("id").set_index("id")["departement"]
    par_jour = etaler_par_jour(extrait["fermetures"])
    par_jour = par_jour[par_jour["jour"].dt.year == annee].drop_duplicates(["id", "jour"])
    par_jour["departement"] = par_jour["id"].map(dept_station)
    return par_jour.groupby(["departement", "jour"]).size().rename("nb_fermees")


def tableau_annee(annee: int) -> pd.DataFrame:
    """Tableau d'une année : tous les groupes de carburants, avec les fermetures."""
    extrait = extraire_annee(annee)
    tableau = pd.concat(
        [tableau_groupe(extrait, groupe, annee) for groupe in GROUPES], ignore_index=True
    )
    tableau = tableau.join(fermetures_par_jour(extrait, annee), on=["departement", "jour"])
    tableau["nb_fermees"] = tableau["nb_fermees"].fillna(0).astype(int)
    return tableau


def construire_tableau() -> pd.DataFrame:
    """Assemble les trois années dans un seul tableau, limité aux 96 départements de métropole.

    Quelques stations ont un code postal aberrant (00, 99) ou sont en outre-mer
    (1 ou 2 stations) : elles sont écartées.
    """
    tableau = pd.concat([tableau_annee(annee) for annee in ANNEES], ignore_index=True)
    return tableau[tableau["departement"].isin(DEPARTEMENTS)].reset_index(drop=True)


# --- Étape 1d : contrôle -------------------------------------------------------


def controler_tableau(tableau: pd.DataFrame) -> None:
    """Compare le tableau aux chiffres de référence de prompts/05_modele.md (gazole)."""
    print("\n=== Contrôle du tableau département × jour ===")
    for groupe, lignes in tableau.groupby("groupe"):
        fiables = lignes.loc[lignes["fiable"], "departement"].nunique()
        print(f"{groupe:8s}: {lignes['departement'].nunique()} départements, "
              f"dont {fiables} fiables (>= {MIN_STATIONS} stations)")

    # Couverture par zone : l'entraînement porte sur toute la France, pas sur un seul département.
    gazole = tableau[tableau["groupe"] == "gazole"]
    zone = gazole["departement"].map(zone_departement)
    couverture = (
        gazole.assign(annee=gazole["jour"].dt.year, zone=zone)
        .drop_duplicates(["annee", "departement"])
        .groupby(["annee", "zone"])
        .agg(departements=("departement", "nunique"), stations=("nb_stations", "sum"))
    )
    print("\nCouverture (gazole) par année et par zone :")
    print(couverture)

    annee = tableau["jour"].dt.year
    mois = tableau["jour"].dt.month
    en_crise = pd.Series(False, index=tableau.index)
    for an, liste_mois in MOIS_TENSION.items():
        en_crise |= (annee == an) & mois.isin(liste_mois)

    print("\nTemps normal (hors périodes de tension, départements fiables) :")
    for groupe in GROUPES:
        normal = tableau[~en_crise & tableau["fiable"] & (tableau["groupe"] == groupe)]["taux"]
        print(f"  {groupe:8s}: médiane {normal.median():.2%}, "
              f"95e centile {normal.quantile(0.95):.2%}   (référence gazole : 0 % et < 1,3 %)")

    reference = {2010: 122, 2016: 35, 2022: 1222}
    print("\nDépassements du seuil de 20 % pendant le mois de crise (département × jour) :")
    for an, m in MOIS_CRISE.items():
        for groupe in GROUPES:
            du_mois = tableau[(annee == an) & (mois == m) & (tableau["groupe"] == groupe)]
            rouges = du_mois["taux"] >= 0.20
            note = f"   (référence : {reference[an]})" if groupe == "gazole" else ""
            print(f"  {an}-{m:02d} {groupe:8s}: {rouges.sum():5d} tous départements, "
                  f"{(rouges & du_mois['fiable']).sum():5d} fiables{note}")

    print("\nPic de chaque crise (taux national, gazole) :")
    gazole = tableau[tableau["groupe"] == "gazole"]
    national = gazole.groupby("jour")[["nb_ruptures", "nb_stations"]].sum()
    national["taux"] = national["nb_ruptures"] / national["nb_stations"]
    for an in MOIS_CRISE:
        pic = national[national.index.year == an]["taux"]
        print(f"  {an} : {pic.idxmax():%d/%m/%Y}, {pic.max():.1%} des stations en rupture")

    print("\nColonnes d'analyse, moyenne par département et par jour (gazole) :")
    print(gazole.assign(crise=en_crise[gazole.index].map({True: "période de tension", False: "normal"}))
          .groupby("crise")[["nb_evenements", "nb_ruptures", "nb_fermees"]].mean().round(2))


# --- Étape 2 : voisins, indices et cible ---------------------------------------


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance à vol d'oiseau entre deux points (formule de haversine)."""
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(h))


def centres_departements() -> pd.DataFrame:
    """Centre de chaque département : position médiane de ses stations (3 années).

    La médiane résiste aux quelques stations mal placées dans les archives.
    """
    stations = pd.concat([extraire_annee(annee)["stations"] for annee in ANNEES])
    stations = stations[stations["departement"].isin(DEPARTEMENTS)].dropna(subset=["lat", "lon"])
    stations = stations[stations["lat"].between(41, 51.5) & stations["lon"].between(-5.5, 10)]
    return stations.groupby("departement")[["lat", "lon"]].median()


def trouver_voisins(centres: pd.DataFrame, rayon_km: float = RAYON_VOISINS_KM) -> dict[str, list[str]]:
    """Pour chaque département, la liste des départements dont le centre est à moins de rayon_km."""
    return {
        dept: [
            autre for autre in centres.index
            if autre != dept and distance_km(*centres.loc[dept], *centres.loc[autre]) < rayon_km
        ]
        for dept in centres.index
    }


def ajouter_indices(tableau: pd.DataFrame, voisins: dict[str, list[str]]) -> pd.DataFrame:
    """Ajoute au tableau les 4 indices (entrées du modèle) et la cible.

    Indices, tous connus le jour J :
    - taux           : part des stations à sec dans le département ;
    - evolution_3j   : taux du jour moins taux d'il y a 3 jours (en points) ;
    - taux_national  : part des stations à sec en France ;
    - taux_voisins   : part des stations à sec dans les départements voisins.
    Cible :
    - rouge_48h      : le département est rouge (>= 20 %) en J+1 ou en J+2.
    """
    t = tableau.sort_values(["groupe", "departement", "jour"]).reset_index(drop=True)
    t["rouge"] = t["taux"] >= SEUIL_ROUGE

    paires = pd.DataFrame(
        [(dept, voisin) for dept, liste in voisins.items() for voisin in liste],
        columns=["departement", "voisin"],
    )
    # Deux versions de chaque indice : « journée » (analyse, règles) et « photo à midi »
    # (entrées du modèle, calculées comme dans le flux en direct).
    for colonne, suffixe in [("nb_ruptures", ""), ("nb_ruptures_photo", "_photo")]:
        # Taux national : toutes les stations du groupe ce jour-là.
        somme_jour = t.groupby(["groupe", "jour"])[[colonne, "nb_stations"]].transform("sum")
        t[f"taux_national{suffixe}"] = somme_jour[colonne] / somme_jour["nb_stations"]

        # Taux des voisins : stations à sec ÷ stations, sur l'ensemble des voisins.
        chez_voisins = (
            paires.merge(t[["groupe", "jour", "departement", colonne, "nb_stations"]]
                         .rename(columns={"departement": "voisin"}), on="voisin")
            .groupby(["groupe", "jour", "departement"])[[colonne, "nb_stations"]].sum()
        )
        chez_voisins[f"taux_voisins{suffixe}"] = chez_voisins[colonne] / chez_voisins["nb_stations"]
        t = t.join(chez_voisins[f"taux_voisins{suffixe}"], on=["groupe", "jour", "departement"])

    # Une série = un département, un groupe, une année (les années ne se suivent pas).
    serie = t.groupby(["groupe", "departement", t["jour"].dt.year])

    # Évolution sur 3 jours, en points (une différence, car un rapport exploserait quand le taux vaut 0).
    t["evolution_3j"] = t["taux"] - serie["taux"].shift(3)

    # Cible : rouge en J+1 ou J+2 (« d'ici 48 heures », comme dans CONTRAT.md).
    max_a_venir = pd.concat(
        [serie["taux"].shift(-jour) for jour in range(1, HORIZON_JOURS + 1)], axis=1
    ).max(axis=1, skipna=False)
    t["rouge_48h"] = (max_a_venir >= SEUIL_ROUGE).where(max_a_venir.notna())

    # Début de crise : rouge aujourd'hui, et aucun jour rouge les 7 jours précédents.
    rouge_recent = serie["rouge"].transform(
        lambda s: s.shift(1).rolling(JOURS_CALME, min_periods=1).max()
    ).fillna(0)
    t["debut_crise"] = t["rouge"] & (rouge_recent == 0)
    return t


INDICES = ["taux", "evolution_3j", "taux_national", "taux_voisins"]

# Entrées du modèle livré (étape 7) : les 3 indices « photo à midi ».
# - photo : le flux en direct ne montre que les ruptures en cours (mesuré : 1,4 à 1,7 fois
#   moins de stations à sec qu'en comptant toute la journée) ;
# - sans l'évolution sur 3 jours : le flux en direct n'a pas d'historique, et elle
#   n'apporte presque rien (6 crises perdues sur 412, mêmes fausses alertes).
INDICES_DIRECT = ["taux_photo", "taux_national_photo", "taux_voisins_photo"]


def preparer_donnees(tableau: pd.DataFrame) -> pd.DataFrame:
    """Tableau prêt pour l'apprentissage : indices, cible, départements fiables seulement.

    Les 3 premiers et les 2 derniers jours de chaque année n'ont pas d'évolution
    ou pas de cible : ils sont retirés.
    """
    voisins = trouver_voisins(centres_departements())
    donnees = ajouter_indices(tableau, voisins)
    garder = donnees["fiable"] & donnees["evolution_3j"].notna() & donnees["rouge_48h"].notna()
    donnees = donnees[garder].copy()
    donnees["rouge_48h"] = donnees["rouge_48h"].astype(bool)
    return donnees.reset_index(drop=True)


def controler_donnees(donnees: pd.DataFrame) -> None:
    """Décrit la cible et mesure l'avance qu'on peut espérer avant chaque crise."""
    print("\n=== Étape 2 : cible « rouge d'ici 48 h » ===")
    annee = donnees["jour"].dt.year
    resume = donnees.groupby([annee.rename("annee"), "groupe"]).agg(
        lignes=("rouge_48h", "size"),
        rouge_48h=("rouge_48h", "sum"),
        dont_deja_rouge=("rouge", lambda s: (s & donnees.loc[s.index, "rouge_48h"]).sum()),
        crises=("debut_crise", "sum"),
    )
    print(resume)
    print("\n  rouge_48h       : lignes où le département sera rouge en J+1 ou J+2")
    print("  dont_deja_rouge : parmi elles, celles déjà rouges le jour J (facile à prévoir)")
    print("  crises          : passages au rouge après 7 jours calmes (ce qu'on veut anticiper)")

    # Avance possible : quels signaux existaient avant le premier jour rouge de chaque crise ?
    serie = donnees.groupby(["groupe", "departement", annee])
    print("\nAvant chaque début de crise, part des crises où le signal était déjà là :")
    lignes = []
    for jours_avant in range(1, 6):
        decale = serie[["taux", "taux_voisins"]].shift(jours_avant)
        debut = donnees["debut_crise"]
        lignes.append({
            "jours avant": f"J-{jours_avant}",
            "taux >= 5 %": (decale.loc[debut, "taux"] >= 0.05).mean(),
            "taux >= 10 %": (decale.loc[debut, "taux"] >= 0.10).mean(),
            "voisins >= 5 %": (decale.loc[debut, "taux_voisins"] >= 0.05).mean(),
        })
    print(pd.DataFrame(lignes).set_index("jours avant").map(lambda x: f"{x:.0%}"))

    print("\nIndices moyens selon la cible :")
    print(donnees.groupby("rouge_48h")[INDICES].mean().map(lambda x: f"{x:.1%}"))


# --- Étape 4 : règle simple et mesure des résultats ----------------------------


def regle_simple(donnees: pd.DataFrame, seuil: float = 0.05, exiger_rupture_avant: bool = False) -> pd.Series:
    """Règle de référence : alerte si le taux dépasse 5 % ou double en 3 jours.

    « Doubler » à partir de 0 n'a pas de sens (0 % -> 1 % serait un doublement) :
    avec exiger_rupture_avant=True, on demande au moins une rupture 3 jours avant.
    """
    taux_avant = donnees["taux"] - donnees["evolution_3j"]
    double = (donnees["taux"] > 0) & (donnees["taux"] >= 2 * taux_avant)
    if exiger_rupture_avant:
        double &= taux_avant > 0
    return (donnees["taux"] >= seuil) | double


def regle_enrichie(donnees: pd.DataFrame, seuil: float = 0.10,
                   national: float = 0.05, voisins: float = 0.05) -> pd.Series:
    """Règle enrichie (idée de Quentin) : taux local élevé ET contexte de crise.

    Alerte si le taux du département dépasse 10 % et que le taux national
    OU celui des voisins dépasse 5 %. Seuils choisis sur 2010 + 2016 uniquement
    (crises détectées >= 95 %, le moins de fausses alertes), puis vérifiés sur 2022.
    La persistance (taux élevé plusieurs jours de suite) a été testée : elle retarde
    l'alerte et fait rater des crises, elle n'est donc pas retenue.
    """
    contexte = (donnees["taux_national"] >= national) | (donnees["taux_voisins"] >= voisins)
    return (donnees["taux"] >= seuil) & contexte


def evaluer(donnees: pd.DataFrame, alerte: pd.Series) -> dict:
    """Mesure une méthode d'alerte sur les jours où le département n'est pas encore rouge.

    - crise détectée : alerte la veille ou l'avant-veille du premier jour rouge ;
    - avance : depuis combien de jours l'alerte était allumée sans interruption ;
    - fausse alerte : alerte un jour où le département ne sera pas rouge d'ici 48 h.
    Quand le département est déjà rouge, tension.py l'affiche déjà : ces jours ne sont pas jugés.
    """
    d = donnees[["groupe", "departement", "jour", "rouge", "rouge_48h", "debut_crise"]].copy()
    d["alerte"] = alerte.to_numpy(dtype=bool)
    serie = d.groupby(["groupe", "departement", d["jour"].dt.year])

    # Nombre de jours d'alerte consécutifs jusqu'au jour J (0 si pas d'alerte ce jour-là).
    bloc = serie["alerte"].transform(lambda s: (~s).cumsum())
    d["jours_alerte"] = d.groupby(["groupe", "departement", d["jour"].dt.year, bloc])["alerte"].cumsum()

    veille = serie["jours_alerte"].shift(1).fillna(0)
    avant_veille = serie["jours_alerte"].shift(2).fillna(0)
    avance = veille.where(veille > 0, (avant_veille + 1).where(avant_veille > 0, 0))
    crises = d["debut_crise"]
    detectees = crises & (avance > 0)

    a_juger = ~d["rouge"]
    alertes = d["alerte"] & a_juger
    fausses = alertes & ~d["rouge_48h"].astype(bool)
    nb_series = d.groupby(["groupe", "departement", d["jour"].dt.year]).ngroups
    return {
        "crises": int(crises.sum()),
        "détectées": int(detectees.sum()),
        "% détectées": detectees.sum() / max(crises.sum(), 1),
        "avance médiane (j)": float(avance[detectees].median()) if detectees.any() else 0.0,
        "jours d'alerte": int(alertes.sum()),
        "fausses alertes": int(fausses.sum()),
        "% fausses": fausses.sum() / max(alertes.sum(), 1),
        "fausses / dépt / an": fausses.sum() / max(nb_series, 1),
    }


def tableau_resultats(donnees: pd.DataFrame, alerte: pd.Series) -> pd.DataFrame:
    """Résultats d'une méthode, année par année et groupe par groupe."""
    lignes = []
    for (annee, groupe), index in donnees.groupby([donnees["jour"].dt.year, "groupe"]).groups.items():
        lignes.append({"année": annee, "groupe": groupe, **evaluer(donnees.loc[index], alerte.loc[index])})
    return pd.DataFrame(lignes).set_index(["année", "groupe"])


def afficher(resultats: pd.DataFrame) -> None:
    """Affichage lisible : pourcentages et une décimale."""
    lisible = resultats.copy()
    for colonne in ["% détectées", "% fausses"]:
        lisible[colonne] = lisible[colonne].map(lambda x: f"{x:.0%}")
    lisible["fausses / dépt / an"] = lisible["fausses / dépt / an"].round(1)
    print(lisible.to_string())


def etudier_regle(donnees: pd.DataFrame) -> None:
    """Étape 4 : résultats de la règle simple, et de deux variantes pour comprendre ce qui compte."""
    print("\n=== Étape 4 : règle simple « taux >= 5 % ou doublement en 3 jours » ===")
    afficher(tableau_resultats(donnees, regle_simple(donnees)))

    print("\nVariante : doublement seulement s'il y avait déjà une rupture 3 jours avant")
    afficher(tableau_resultats(donnees, regle_simple(donnees, exiger_rupture_avant=True)))

    print("\nVariante : taux >= 5 % seul (sans doublement)")
    afficher(tableau_resultats(donnees, donnees["taux"] >= 0.05))

    print("\nRègle enrichie : taux >= 10 % ET (national >= 5 % OU voisins >= 5 %)")
    afficher(tableau_resultats(donnees, regle_enrichie(donnees)))


# --- Étape 5 : modèles -----------------------------------------------------------

# Seuils de probabilité essayés pour déclencher une alerte.
SEUILS_CANDIDATS = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95]
# On veut détecter au moins 95 % des crises, avec le moins de fausses alertes possible.
DETECTION_MIN = 0.95


def creer_modeles() -> dict:
    """Les deux modèles demandés, avec class_weight="balanced" car les crises sont rares.

    - Régression logistique : une somme pondérée des indices, transformée en probabilité.
      Simple et explicable. Les indices sont d'abord mis à la même échelle (StandardScaler).
    - Forêt aléatoire : 100 arbres de décision qui votent. Elle capte les effets de seuil.
      min_samples_leaf=100 empêche un arbre d'apprendre par cœur quelques jours isolés.
    """
    return {
        "régression logistique": make_pipeline(
            StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=1000)
        ),
        "forêt aléatoire": RandomForestClassifier(
            n_estimators=100, min_samples_leaf=100, max_depth=10,
            class_weight="balanced", n_jobs=-1, random_state=0,
        ),
    }


def choisir_seuil(modele, entrainement: pd.DataFrame) -> float:
    """Choisit le seuil d'alerte SANS regarder l'année de test.

    Validation croisée par année : pour chaque année d'entraînement, le modèle
    apprend sur les autres et prédit celle-ci. On garde le seuil le plus haut
    (donc le moins de fausses alertes) qui détecte encore 95 % des crises.
    """
    annees = entrainement["jour"].dt.year
    probabilites = pd.Series(0.0, index=entrainement.index)
    for annee in annees.unique():
        hors_annee = annees != annee
        copie = clone(modele).fit(entrainement.loc[hors_annee, INDICES], entrainement.loc[hors_annee, "rouge_48h"])
        probabilites[~hors_annee] = copie.predict_proba(entrainement.loc[~hors_annee, INDICES])[:, 1]

    meilleur = SEUILS_CANDIDATS[0]
    for seuil in SEUILS_CANDIDATS:
        if evaluer(entrainement, probabilites >= seuil)["% détectées"] >= DETECTION_MIN:
            meilleur = seuil
    return meilleur


def comparer(donnees: pd.DataFrame, annees_entrainement: list[int], annees_test: list[int]) -> pd.DataFrame:
    """Entraîne sur certaines années, teste sur d'autres, et compare règles et modèles."""
    annee = donnees["jour"].dt.year
    entrainement = donnees[annee.isin(annees_entrainement)]
    test = donnees[annee.isin(annees_test)]

    lignes = [
        {"méthode": "règle simple", "seuil": None, **evaluer(test, regle_simple(test))},
        {"méthode": "règle enrichie", "seuil": None, **evaluer(test, regle_enrichie(test))},
    ]
    for nom, modele in creer_modeles().items():
        seuil = choisir_seuil(modele, entrainement)
        modele.fit(entrainement[INDICES], entrainement["rouge_48h"])
        probabilites = modele.predict_proba(test[INDICES])[:, 1]
        lignes.append({"méthode": nom, "seuil": seuil, **evaluer(test, pd.Series(probabilites >= seuil, index=test.index))})
    return pd.DataFrame(lignes).set_index("méthode")


def afficher_comparaison(resultats: pd.DataFrame) -> None:
    """Affichage court : crises détectées, fausses alertes, avance."""
    lisible = pd.DataFrame({
        "seuil": resultats["seuil"].map(lambda s: "" if pd.isna(s) else f"{s:.2f}"),
        "détectées": [f"{d}/{c} ({p:.0%})" for d, c, p in
                      zip(resultats["détectées"], resultats["crises"], resultats["% détectées"])],
        "fausses / dépt / an": resultats["fausses / dépt / an"].round(1),
        "% fausses": resultats["% fausses"].map(lambda x: f"{x:.0%}"),
        "avance médiane (j)": resultats["avance médiane (j)"],
    }, index=resultats.index)
    print(lisible.to_string())


def etudier_modeles(donnees: pd.DataFrame) -> None:
    """Étapes 5 et 6 : test principal du cahier des charges, puis chaque année testée à tour de rôle."""
    print("\n=== Étape 5 : test principal (entraînement 2010 + 2016, test 2022) ===")
    afficher_comparaison(comparer(donnees, [2010, 2016], [2022]))

    print("\n=== Étape 6 : chaque année testée à tour de rôle (entraînement sur les 5 autres) ===")
    for annee_test in ANNEES:
        autres = [annee for annee in ANNEES if annee != annee_test]
        print(f"\n--- Test sur {annee_test} ---")
        afficher_comparaison(comparer(donnees, autres, [annee_test]))

    print("\n=== Ce que regardent les modèles (entraînés sur toutes les années) ===")
    modeles = creer_modeles()
    for modele in modeles.values():
        modele.fit(donnees[INDICES], donnees["rouge_48h"])
    coefficients = modeles["régression logistique"][-1].coef_[0]
    importances = modeles["forêt aléatoire"].feature_importances_
    print(pd.DataFrame({"poids régression (indices mis à l'échelle)": coefficients.round(2),
                        "importance forêt": importances.round(2)}, index=INDICES).to_string())


# --- Étape 7 : modèle livré, calibrage, règle de secours et sauvegarde ------------

# Couleurs : le cahier des charges proposait 0.3 et 0.6, « à ajuster après le test ».
# Les probabilités étant calibrées (= fréquences réelles), 0.3 ne détectait que 32 crises
# sur 55 en 2010-2016. Même critère que partout : au moins 95 % des crises de 2010-2016
# détectées -> jaune à partir de 0.02 (20 fois le risque normal, qui est de 0.1 %).
# Rouge à partir de 0.3 : un rouge a suivi dans 42 % des cas, ou plus.
SEUIL_JAUNE = 0.02
SEUIL_ROUGE_PROBA = 0.3
FICHIER_MODELE = Path(__file__).parent / "models" / "modele_risque.joblib"
ARCHIVE_ANNEE_EN_COURS = DOSSIER_ARCHIVES / "recents" / "PrixCarburants_annuel_2026.zip"


def separations_par_annee(donnees: pd.DataFrame) -> list[tuple]:
    """Découpage « une année de côté » utilisé pour calibrer sans tricher."""
    annees = donnees["jour"].dt.year.to_numpy()
    return [(numpy_index(annees != annee), numpy_index(annees == annee)) for annee in sorted(set(annees))]


def numpy_index(masque) -> list[int]:
    """Positions (0, 1, 2...) des lignes où le masque est vrai."""
    return [position for position, garder in enumerate(masque) if garder]


def creer_modele_livre(donnees: pd.DataFrame):
    """Régression logistique calibrée : sa probabilité devient une vraie fréquence.

    Avec class_weight="balanced", la régression surestime fortement le risque
    (elle donne autant de poids aux rares jours de crise qu'à tous les jours calmes).
    CalibratedClassifierCV corrige cela : pour chaque année mise de côté, il compare
    les probabilités annoncées à ce qui s'est vraiment passé, puis ajuste.
    """
    base = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=1000))
    return CalibratedClassifierCV(base, method="sigmoid", cv=separations_par_annee(donnees))


def regle_secours(donnees: pd.DataFrame, seuil: float, contexte: float) -> pd.Series:
    """Règle enrichie calculée sur les indices « photo » (utilisable sans modèle, en direct)."""
    autour = (donnees["taux_national_photo"] >= contexte) | (donnees["taux_voisins_photo"] >= contexte)
    return (donnees["taux_photo"] >= seuil) & autour


def regler_regle_secours(donnees: pd.DataFrame) -> dict:
    """Choisit les seuils de la règle de secours sur 2010 + 2016 (comme à l'étape 4 bis)."""
    entrainement = donnees[donnees["jour"].dt.year.isin([2010, 2016])]
    meilleur = None
    for seuil in [0.03, 0.05, 0.07, 0.10]:
        for contexte in [0.0, 0.02, 0.03, 0.05]:
            resultat = evaluer(entrainement, regle_secours(entrainement, seuil, contexte))
            if resultat["% détectées"] >= DETECTION_MIN and (
                    meilleur is None or resultat["fausses / dépt / an"] < meilleur["fausses"]):
                meilleur = {"seuil": seuil, "contexte": contexte, "fausses": resultat["fausses / dépt / an"]}
    alerte = regle_secours(donnees, meilleur["seuil"], meilleur["contexte"])
    # Probabilité annoncée par la règle : fréquence réelle d'un rouge dans 48 h, avec ou sans alerte.
    return {
        "seuil": meilleur["seuil"],
        "contexte": meilleur["contexte"],
        "probabilite_si_alerte": float(donnees.loc[alerte, "rouge_48h"].mean()),
        "probabilite_sinon": float(donnees.loc[~alerte, "rouge_48h"].mean()),
    }


def couleur(probabilite: float) -> str:
    """Couleur du contrat pour une probabilité."""
    if probabilite >= SEUIL_ROUGE_PROBA:
        return "rouge"
    return "jaune" if probabilite >= SEUIL_JAUNE else "vert"


def tester_modele_livre(donnees: pd.DataFrame, regle: dict) -> pd.DataFrame:
    """Chaque année testée à tour de rôle, avec les couleurs du contrat.

    « Alerte » = la couleur affichée est jaune ou rouge (probabilité >= 0.3).
    """
    annee = donnees["jour"].dt.year
    lignes = []
    for annee_test in ANNEES:
        entrainement, test = donnees[annee != annee_test], donnees[annee == annee_test]
        modele = creer_modele_livre(entrainement).fit(entrainement[INDICES_DIRECT], entrainement["rouge_48h"])
        probabilites = pd.Series(modele.predict_proba(test[INDICES_DIRECT])[:, 1], index=test.index)
        secours = regle_secours(test, regle["seuil"], regle["contexte"])
        for nom, alerte in [("modèle, jaune ou rouge", probabilites >= SEUIL_JAUNE),
                            ("modèle, rouge seulement", probabilites >= SEUIL_ROUGE_PROBA),
                            ("règle de secours", secours)]:
            r = evaluer(test, alerte)
            lignes.append({"année": annee_test, "méthode": nom,
                           "détectées": f"{r['détectées']}/{r['crises']}",
                           "fausses / dépt / an": round(r["fausses / dépt / an"], 1),
                           "avance (j)": r["avance médiane (j)"]})
    return pd.DataFrame(lignes).pivot(index="année", columns="méthode")


def verifier_calibrage(donnees: pd.DataFrame) -> None:
    """Les probabilités annoncées correspondent-elles à la réalité ? (chaque année mise de côté)"""
    annee = donnees["jour"].dt.year
    annonces = pd.Series(0.0, index=donnees.index)
    for annee_test in ANNEES:
        entrainement = donnees[annee != annee_test]
        modele = creer_modele_livre(entrainement).fit(entrainement[INDICES_DIRECT], entrainement["rouge_48h"])
        annonces[annee == annee_test] = modele.predict_proba(donnees.loc[annee == annee_test, INDICES_DIRECT])[:, 1]
    tranches = pd.cut(annonces, [0, 0.05, 0.1, 0.3, 0.6, 1.0], include_lowest=True)
    print("\nCalibrage : probabilité annoncée contre fréquence réelle d'un rouge dans 48 h")
    print(donnees.groupby(tranches, observed=True)["rouge_48h"].agg(lignes="size", frequence_reelle="mean")
          .assign(frequence_reelle=lambda df: df["frequence_reelle"].map(lambda x: f"{x:.1%}")).to_string())


def detecter_prix_bloques(chemin_zip: Path) -> dict:
    """Stations au prix bloqué dans l'archive de l'année en cours (si elle a été téléchargée).

    Critère (mesuré le 07/10/2026) : le prix exact le plus fréquent parmi les stations
    (a) qui partagent ce prix exact avec au moins 5 % des stations du pays et
    (b) qui sont au moins 5 cts sous la médiane de leur département.
    On garde le dernier prix connu de chaque station sur les 30 derniers jours :
    une station à sec n'affiche plus de prix dans le flux en direct.
    """
    if not chemin_zip.exists():
        return {}
    derniers = {}
    with zipfile.ZipFile(chemin_zip) as archive:
        nom_xml = next(nom for nom in archive.namelist() if nom.lower().endswith(".xml"))
        with archive.open(nom_xml) as flux:
            for _, pdv in ET.iterparse(flux, events=("end",)):
                if pdv.tag != "pdv":
                    continue
                for balise in pdv.iter("prix"):
                    if balise.get("maj") and balise.get("valeur") and balise.get("nom"):
                        cle = (pdv.get("id"), balise.get("nom"))
                        maj = lire_date(balise.get("maj"))
                        if cle not in derniers or maj > derniers[cle][0]:
                            valeur = float(balise.get("valeur"))
                            derniers[cle] = (maj, round(valeur / 1000 if valeur > 100 else valeur, 3),
                                             departement(pdv.get("cp", "")))
                pdv.clear()
    prix = pd.DataFrame([(i, c, m, v, d) for (i, c), (m, v, d) in derniers.items()],
                        columns=["id", "carburant", "maj", "prix", "departement"])
    prix = prix[(prix["maj"] >= prix["maj"].max() - timedelta(days=30))
                & prix["carburant"].isin(["Gazole", "SP95", "E10", "SP98"])]
    resultat = {}
    for carburant, lignes in prix.groupby("carburant"):
        part_meme_prix = lignes.groupby("prix")["id"].transform("size") / len(lignes)
        ecart = lignes["prix"] - lignes.groupby("departement")["prix"].transform("median")
        candidats = lignes[(part_meme_prix >= 0.05) & (ecart <= -0.05)]
        if len(candidats) >= 0.02 * len(lignes):
            prix_bloque = float(candidats["prix"].mode().iloc[0])
            resultat[carburant] = {"prix": prix_bloque,
                                   "ids": sorted(lignes.loc[lignes["prix"] == prix_bloque, "id"])}
    return resultat


def entrainer_et_sauvegarder(donnees: pd.DataFrame) -> None:
    """Étape 7 : choisit la règle de secours, vérifie le modèle livré, l'entraîne sur tout et le sauvegarde."""
    print("\n=== Étape 7 : modèle livré (régression logistique calibrée, indices « photo ») ===")
    regle = regler_regle_secours(donnees)
    print(f"Règle de secours retenue : taux photo >= {regle['seuil']:.0%} et national ou voisins "
          f">= {regle['contexte']:.0%} (probabilité annoncée : {regle['probabilite_si_alerte']:.1%} "
          f"si alerte, {regle['probabilite_sinon']:.2%} sinon)")
    print(tester_modele_livre(donnees, regle).to_string())
    verifier_calibrage(donnees)

    modele = creer_modele_livre(donnees).fit(donnees[INDICES_DIRECT], donnees["rouge_48h"])
    modele.cv = None  # le découpage par année (2 millions de numéros de ligne) ne sert plus après l'entraînement
    centres = centres_departements()
    prix_bloques = detecter_prix_bloques(ARCHIVE_ANNEE_EN_COURS)
    for carburant, info in prix_bloques.items():
        print(f"Prix bloqué détecté : {carburant} à {info['prix']:.3f} € ({len(info['ids'])} stations)")

    FICHIER_MODELE.parent.mkdir(exist_ok=True)
    joblib.dump({
        "modele": modele,
        "indices": INDICES_DIRECT,
        "voisins": trouver_voisins(centres),
        "regle_secours": regle,
        "seuils_couleur": {"jaune": SEUIL_JAUNE, "rouge": SEUIL_ROUGE_PROBA},
        "prix_bloques": prix_bloques,
        "annees": ANNEES,
        "date_entrainement": datetime.now().isoformat(timespec="minutes"),
    }, FICHIER_MODELE)
    print(f"\nModèle sauvegardé dans {FICHIER_MODELE}")


# --- Test sur l'année en cours (2026), jamais vue par le modèle --------------------


def donnees_annee_en_cours(contenu_modele: dict, exclure_prix_bloques: bool) -> pd.DataFrame:
    """Indices et cible pour 2026, calculés exactement comme pour l'entraînement.

    Les ruptures encore en cours comptent jusqu'à l'heure du fichier.
    Avec exclure_prix_bloques=True, les stations au prix bloqué (liste du modèle) sont
    retirées, comme le fait predire_risque en direct pour la disponibilité.
    """
    with zipfile.ZipFile(ARCHIVE_ANNEE_EN_COURS) as archive:
        heure_fichier = datetime(*max(info.date_time for info in archive.infolist()))
    annee = heure_fichier.year
    extrait = lire_archive(ARCHIVE_ANNEE_EN_COURS, fin_par_defaut=heure_fichier)

    morceaux = []
    for groupe, carburants in GROUPES.items():
        extrait_groupe = dict(extrait)
        if exclure_prix_bloques:
            exclues = set()
            for carburant in carburants:
                exclues |= set(contenu_modele["prix_bloques"].get(carburant, {}).get("ids", []))
            for nom in ["ventes", "ruptures"]:
                extrait_groupe[nom] = extrait[nom][~extrait[nom]["id"].isin(exclues)]
        morceaux.append(tableau_groupe(extrait_groupe, groupe, annee))
    tableau = pd.concat(morceaux, ignore_index=True)
    # La grille va jusqu'au 31/12 : on la coupe au jour du fichier, sinon les jours futurs
    # (sans aucune rupture) fausseraient la cible.
    tableau = tableau[tableau["departement"].isin(DEPARTEMENTS)
                      & (tableau["jour"] <= pd.Timestamp(heure_fichier.date()))]
    donnees = ajouter_indices(tableau, contenu_modele["voisins"])
    garder = donnees["fiable"] & donnees["evolution_3j"].notna() & donnees["rouge_48h"].notna()
    donnees = donnees[garder].copy()
    donnees["rouge_48h"] = donnees["rouge_48h"].astype(bool)
    return donnees.reset_index(drop=True)


def tester_annee_en_cours() -> None:
    """Test du modèle livré sur 2026 : la situation actuelle, avec la crise des prix."""
    contenu = joblib.load(FICHIER_MODELE)
    seuils, regle = contenu["seuils_couleur"], contenu["regle_secours"]
    for exclure in [False, True]:
        donnees = donnees_annee_en_cours(contenu, exclure)
        titre = "sans les stations au prix bloqué" if exclure else "toutes les stations"
        probabilites = pd.Series(contenu["modele"].predict_proba(donnees[contenu["indices"]])[:, 1],
                                 index=donnees.index)
        print(f"\n=== Test 2026 ({titre}) : {donnees['jour'].min():%d/%m} au {donnees['jour'].max():%d/%m} ===")
        lignes = []
        for nom, alerte in [("règle simple", regle_simple(donnees)),
                            ("règle de secours", regle_secours(donnees, regle["seuil"], regle["contexte"])),
                            ("modèle, jaune ou rouge", probabilites >= seuils["jaune"]),
                            ("modèle, rouge", probabilites >= seuils["rouge"])]:
            lignes.append({"méthode": nom, **evaluer(donnees, alerte)})
        afficher_comparaison(pd.DataFrame(lignes).set_index("méthode").assign(seuil=None))
        mois = donnees["jour"].dt.month
        print("Par mois (gazole et essence) : départements × jours rouges, crises, détectées par le modèle")
        detail = []
        for numero in sorted(mois.unique()):
            du_mois = donnees[mois == numero]
            r = evaluer(du_mois, probabilites[du_mois.index] >= seuils["jaune"])
            detail.append({"mois": numero, "rouges": int(du_mois["rouge"].sum()), "crises": r["crises"],
                           "détectées": r["détectées"], "fausses / dépt": round(r["fausses / dépt / an"], 2)})
        print(pd.DataFrame(detail).set_index("mois").T.to_string())

    print("\nCalibrage sur 2026 (toutes stations) : probabilité annoncée contre rouge réellement survenu")
    donnees = donnees_annee_en_cours(contenu, False)
    annonces = contenu["modele"].predict_proba(donnees[contenu["indices"]])[:, 1]
    tranches = pd.cut(annonces, [0, 0.02, 0.1, 0.3, 0.6, 1.0], include_lowest=True)
    print(donnees.groupby(tranches, observed=True)["rouge_48h"].agg(lignes="size", frequence_reelle="mean")
          .assign(frequence_reelle=lambda df: df["frequence_reelle"].map(lambda x: f"{x:.1%}")).to_string())


if __name__ == "__main__" and "--test-2026" in sys.argv:
    tester_annee_en_cours()
    sys.exit(0)

if __name__ == "__main__":
    tableau = construire_tableau()
    controler_tableau(tableau)
    donnees = preparer_donnees(tableau)
    controler_donnees(donnees)
    etudier_regle(donnees)
    if "--rapide" not in sys.argv:  # --rapide : saute la comparaison des modèles (3 minutes)
        etudier_modeles(donnees)
    entrainer_et_sauvegarder(donnees)
