"""Module tension (action 7).

Rôle : mesurer la tension sur un carburant dans la zone choisie, c'est-à-dire
la part des stations qui en sont à sec, et la traduire en feu : vert, jaune
ou rouge.

Pourquoi pandas : le tableau des stations est un DataFrame (voir CONTRAT.md),
compter des lignes selon une condition s'y fait directement.

D'où viennent les seuils (5 % et 20 %) : ils ont été mesurés sur les crises
de 2010, 2016 et 2022. En temps normal, moins de 1,3 % des stations d'un
département sont en rupture de gazole 95 % du temps ; au-delà de 20 %, on
est au cœur d'une crise (dépassé 1 222 fois en octobre 2022 contre 25 fois
en septembre). Entre les deux, c'est une tension.
"""

from pathlib import Path

import pandas as pd

SEUIL_JAUNE = 0.05  # à partir de 5 % de stations en rupture : jaune
SEUIL_ROUGE = 0.20  # à partir de 20 % : rouge
NB_MINIMUM_FIABLE = 5  # en dessous de 5 stations, le taux est peu significatif


def couleur_tension(taux_rupture: float) -> str:
    """Traduit un taux de rupture (entre 0 et 1) en couleur : vert, jaune ou rouge."""
    if taux_rupture >= SEUIL_ROUGE:
        return "rouge"
    if taux_rupture >= SEUIL_JAUNE:
        return "jaune"
    return "vert"


def calculer_tension(stations: pd.DataFrame, carburant: str) -> dict:
    """Tension sur un carburant dans la zone : voir CONTRAT.md.

    Reçoit le tableau de `charger_stations` et le nom exact d'un carburant.

    Renvoie un dictionnaire :
    - `nb_total` : stations qui vendent ce carburant dans le tableau ;
    - `nb_disponibles` : parmi elles, celles où il est disponible ;
    - `taux_rupture` : 1 - nb_disponibles / nb_total (0.0 si nb_total vaut 0) ;
    - `couleur` : vert sous 5 %, jaune de 5 à moins de 20 %, rouge à 20 % ou plus ;
    - `fiable` (en plus du contrat) : True si au moins 5 stations vendent ce
      carburant. Dans une petite ville à 3 stations, une seule rupture fait
      déjà 33 % : l'interface peut alors afficher le nombre de stations à
      côté du feu pour nuancer.
    """
    lignes = stations[stations["carburant"] == carburant]

    nb_total = int(len(lignes))
    nb_disponibles = int((lignes["disponible"] == True).sum())  # noqa: E712

    if nb_total == 0:
        taux_rupture = 0.0
    else:
        taux_rupture = round(1 - nb_disponibles / nb_total, 4)

    return {
        "nb_disponibles": nb_disponibles,
        "nb_total": nb_total,
        "taux_rupture": taux_rupture,
        "couleur": couleur_tension(taux_rupture),
        "fiable": nb_total >= NB_MINIMUM_FIABLE,
    }


if __name__ == "__main__":
    # Démonstration avec les données d'exemple de Bastia (7 octobre 2026).
    chemin = Path(__file__).parent / "data" / "exemple_stations.csv"
    exemple = pd.read_csv(
        chemin, dtype={"id": str, "cp": str}, parse_dates=["maj_prix", "rupture_debut"]
    )
    exemple["rupture_type"] = exemple["rupture_type"].fillna("")

    for carb in ["Gazole", "SP95", "SP98", "E10", "E85", "GPLc"]:
        t = calculer_tension(exemple, carb)
        avertissement = "" if t["fiable"] else "  (peu de stations : à nuancer)"
        print(
            f"{carb:7s} : {t['nb_disponibles']}/{t['nb_total']} disponibles, "
            f"taux de rupture {t['taux_rupture']:.0%}, feu {t['couleur']}{avertissement}"
        )
