"""Interface Streamlit (actions 2 et 8) : saisie et affichage.

Ce que fait la page, de haut en bas :
1. la recherche, dans une carte : bouton « Me localiser », liste des villes
   qui se filtre pendant la frappe (communes.py), communes voisines à 10 km
   (voisines.py), puis le carburant ;
2. la fraîcheur des données, puis un encart « stations disponibles +
   tension » (tension.py), avec un fond de la couleur de la tension ;
3. les 5 moins chères en cartes, la carte cliquable, la fiche de la station
   (horaires, ouvert maintenant, itinéraire) et la liste complète
   (correspondance.py) ;
4. le nom des stations (« Esso », « E.Leclerc »), absent du flux officiel,
   pris dans OpenStreetMap (fichier data/noms_stations.json).

Appelle les modules du groupe uniquement par les fonctions de CONTRAT.md
(plus communes.charger_communes / commune_par_insee pour la liste, et
voisines.codes_postaux_zone pour la zone).
Lancement : uv run streamlit run app.py
"""

import base64
import json
import math
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pydeck as pdk
import requests
import streamlit as st

import communes
import correspondance
import stations
import tension
import voisines

CARBURANTS = ["Gazole", "SP95", "SP98", "E10", "E85", "GPLc"]
DUREE_CACHE_SECONDES = 600  # 10 minutes, le rythme du flux officiel
SEUIL_PETITE_ZONE = 5  # sous ce nombre de stations, feu peu significatif
SEUIL_PRIX_ANCIEN_JOURS = 7  # au-delà, le prix est signalé comme ancien
NB_STATIONS_TOP = 5  # nombre de stations mises en avant
RAYON_VOISINES_KM = 10  # rayon des communes voisines ajoutées à la recherche
MAX_CODES_POSTAUX_AFFICHES = 4  # au-delà : « 75001 à 75020 » dans la liste des communes
# Noms des stations : absents du flux officiel. Fichier fabriqué à partir
# d'OpenStreetMap par telecharger_noms_stations.py (à relancer de temps en temps).
FICHIER_NOMS = Path(__file__).parent / "data" / "noms_stations.json"
FICHIER_LOGO = Path(__file__).parent / "logo.svg"
FICHIER_ICONE = Path(__file__).parent / "logo.png"
NON_RENSEIGNE = "Non renseigné"
JOURS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]
PASTILLES = {"vert": "🟢", "jaune": "🟡", "rouge": "🔴"}
# Textes des bulles d'aide. Les seuils viennent de
# CONTRAT.md (tension.py) : à mettre à jour si le groupe les change.
AIDE_TENSION = (
    "Part des stations de la zone en rupture : 🟢 moins de 5 %, "
    "🟡 de 5 à 20 %, 🔴 20 % ou plus."
)
# Couleurs des points de la carte : [rouge, vert, bleu, opacité].
BLEU, VERT, ROUGE = [36, 83, 212, 255], [30, 158, 90, 230], [217, 72, 59, 230]
# Erreurs qui signalent un problème de réseau (API injoignable, délai
# dépassé). Les autres erreurs restent visibles : ce sont des bugs à corriger.
ERREURS_RESEAU = (requests.RequestException, ConnectionError, TimeoutError)
# Décision du groupe : stations.py signale une API officielle muette par
# une RuntimeError. Attrapée seulement autour des appels à stations.
ERREURS_STATIONS = ERREURS_RESEAU + (RuntimeError,)
# communes.py arrête le programme (sys.exit) s'il ne peut pas télécharger la
# liste des communes : on l'attrape pour afficher le message de panne.
ERREURS_COMMUNES = ERREURS_RESEAU + (SystemExit,)
MESSAGE_PANNE = (
    "Les données officielles ne répondent pas pour le moment. "
    "Réessayez dans quelques minutes."
)

# Styles des blocs dessinés à la main (cartes, pastilles). Les couleurs sont
# écrites en clair pour rester lisibles même en mode sombre.
CSS = """
<style>
:root {
  --encre: #13203A; --doux: #5B6780; --trait: #DDE3EC; --surface: #FFFFFF;
  --bleu: #2453D4; --bleu-pale: #E8EEFC; --vert: #1E9E5A; --vert-pale: #E4F5EC;
  --rouge: #D9483B; --rouge-pale: #FBE9E7; --ambre: #9A6A12; --ambre-pale: #FBF1DD;
}
/* Marge du haut : la barre de Streamlit (Share, étoile, crayon en ligne)
   recouvre le haut de la page ; le titre doit passer dessous. */
.block-container { padding-top: 4rem; max-width: 1240px; }
/* Boutons de carburant : à la ligne s'il manque de place (jamais coupés). */
[data-testid="stButtonGroup"] > div:last-child { flex-wrap: wrap; row-gap: .4rem; }
/* Tablette et petit écran : carte et liste l'une sous l'autre, en pleine
   largeur, pour que rien ne soit coupé. */
@media (max-width: 1024px) {
  [data-testid="stHorizontalBlock"]:has([data-testid="stDeckGlJsonChart"]) {
    flex-wrap: wrap !important; row-gap: 1rem; }
  [data-testid="stHorizontalBlock"]:has([data-testid="stDeckGlJsonChart"]) > [data-testid="stColumn"] {
    flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important; }
}
.entete { display: flex; align-items: center; gap: .8rem; margin-bottom: .9rem; }
.entete img { width: 3rem; height: 3rem; flex: none; }
.entete h1 { font: 800 2.75rem/1.1 "Manrope", sans-serif; color: var(--encre);
  margin: 0; padding: 0; letter-spacing: -.01em; }
.entete-sous-titre { color: var(--doux); font-size: 1.02rem; margin: -.6rem 0 1.2rem; }
.pastille { display: inline-flex; align-items: center; gap: .4rem; padding: .25rem .65rem;
  border-radius: 999px; font-size: .82rem; font-weight: 600; white-space: nowrap; }
/* Pastille qui peut être longue (commune avec beaucoup de codes postaux) :
   elle passe à la ligne au lieu de dépasser de l'écran. */
.pastille.longue { white-space: normal; }
/* Dans les cartes des 5 moins chères : pastille plus petite, à côté du numéro. */
.top-haut { gap: .4rem; }
.top .pastille { font-size: .72rem; padding: .2rem .5rem; }
.pastille.neutre { background: #EEF1F6; color: var(--doux); }
.pastille.bleu { background: var(--bleu); color: #FFFFFF; }  /* comme les ronds 1 à 5 */
.pastille.vert { background: var(--vert-pale); color: var(--vert); }
.pastille.jaune { background: var(--ambre-pale); color: var(--ambre); }
.pastille.rouge { background: var(--rouge-pale); color: var(--rouge); }
.point { width: .55rem; height: .55rem; border-radius: 50%; background: currentColor; }
/* Encart stations disponibles + tension : fond de la couleur de la tension. */
.encart-tension { border-radius: 12px; padding: .6rem .9rem; margin: .4rem 0 1.2rem;
  border: 1px solid var(--trait); color: var(--encre); }
.encart-tension.vert { background: var(--vert-pale); border-color: #BFE5CF; }
.encart-tension.jaune { background: var(--ambre-pale); border-color: #EBD6A8; }
.encart-tension.rouge { background: var(--rouge-pale); border-color: #F2C4BE; }
.encart-ligne { display: flex; flex-wrap: wrap; align-items: center; gap: .3rem .6rem;
  font-size: .92rem; }
.encart-ligne b { font: 800 1.05rem "Manrope", sans-serif; font-variant-numeric: tabular-nums; }
.encart-sep { color: var(--doux); }
.encart-note { font-size: .75rem; color: var(--doux); margin-top: .25rem; }
.grille-top { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: .8rem; }
.top { background: var(--surface); border: 1px solid var(--trait); border-radius: 14px;
  padding: .9rem 1rem; color: var(--encre); display: flex; flex-direction: column; gap: .35rem; }
.top-haut { display: flex; align-items: center; justify-content: space-between; }
.rang { width: 1.7rem; height: 1.7rem; border-radius: 50%; background: var(--bleu); color: #fff;
  display: grid; place-items: center; font: 700 .85rem/1 "Manrope", sans-serif; }
.prix { font: 800 1.45rem/1 "Manrope", sans-serif; font-variant-numeric: tabular-nums; }
.prix small { font-size: .75rem; font-weight: 600; color: var(--doux); }
.nom-station { font-weight: 700; font-size: .92rem; min-height: 1.2em; }
.adresse { font-size: .86rem; line-height: 1.3; min-height: 2.2em; }
.ville { font-size: .78rem; color: var(--doux); }
.liens { display: flex; gap: .9rem; margin-top: .2rem; font-size: .84rem; font-weight: 600; }
.liens a { color: var(--bleu); text-decoration: none; }
.liens a:hover { text-decoration: underline; }
.encadre { border-radius: 12px; padding: .7rem .95rem; font-size: .84rem; line-height: 1.45; margin-top: .8rem; }
.encadre.ambre { background: var(--ambre-pale); color: #6B4A0C; }
.encadre.bleu { background: var(--bleu-pale); color: #1B3C99; }
.legende { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .6rem; }
.fiche-titre { display: flex; align-items: center; gap: .6rem; color: var(--encre);
  font: 700 1.05rem/1.3 "Manrope", sans-serif; }
.fiche-sous { color: var(--doux); font-size: .86rem; margin: .2rem 0 .6rem; }
.horaires { margin: .7rem 0 .2rem; font-size: .86rem; color: var(--encre); }
.horaires div { display: flex; justify-content: space-between; gap: 1rem; padding: .28rem 0;
  border-bottom: 1px dashed var(--trait); font-variant-numeric: tabular-nums; }
.horaires div:last-child { border-bottom: 0; }
.horaires span:first-child { color: var(--doux); }
/* Téléphone : titre plus petit, boutons de carburant sur plusieurs lignes,
   les 5 moins chères en cartes à faire glisser horizontalement. */
@media (max-width: 640px) {
  .block-container { padding-top: 3.5rem; }
  h1 { font-size: 1.9rem !important; }
  .entete img { width: 2.3rem; height: 2.3rem; }
  /* Encart de tension : tout sur une ligne, en plus petit. */
  .encart-ligne { font-size: .8rem; gap: .2rem .4rem; flex-wrap: nowrap; white-space: nowrap; }
  .encart-ligne b { font-size: .9rem; }
  .entete-sous-titre { font-size: .92rem; margin-bottom: .6rem; }
  /* Carburants : 2 lignes de 3 boutons de même largeur. */
  [data-testid="stButtonGroup"] > div:last-child { display: grid !important;
    grid-template-columns: repeat(3, 1fr); gap: .4rem; }
  [data-testid="stButtonGroup"] button { width: 100%; margin: 0 !important;
    border-radius: 10px !important; }
  /* Texte des boutons sur plusieurs lignes plutôt que coupé. */
  [data-testid="stButton"] button p { white-space: normal; }
  .grille-top { grid-auto-flow: column; grid-template-columns: none; grid-auto-columns: 78%;
    overflow-x: auto; scroll-snap-type: x mandatory; padding-bottom: .4rem; }
  .top { scroll-snap-align: start; }
  /* Colonnes empilées : moins d'espace entre elles. */
  [data-testid="stHorizontalBlock"] { gap: .5rem !important; }
  /* Carte moins haute : il reste de la place pour faire défiler la page. */
  [data-testid="stDeckGlJsonChart"],
  [data-testid="stFullScreenFrame"]:has([data-testid="stDeckGlJsonChart"]),
  [data-testid="stElementContainer"]:has([data-testid="stDeckGlJsonChart"]) {
    height: 340px !important; flex: 0 0 340px !important; }
}
/* Carte de recherche (st.container avec key="bloc_recherche"). */
.st-key-bloc_recherche { background: var(--surface);
  border-color: var(--trait) !important; border-radius: 14px !important; }
.libelle-bloc { font-size: .875rem; color: var(--encre); margin-bottom: -.5rem; }
.trait-bloc { border: 0; border-top: 1px solid var(--trait); margin: .1rem 0; }
/* Colonne du bouton « Me localiser » : juste la largeur du bouton. */
.st-key-bloc_recherche [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {
  flex: 0 0 auto !important; width: auto !important; min-width: max-content !important; }
.st-key-bloc_recherche [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {
  flex: 1 1 0 !important; }
.pied { margin-top: 2.5rem; padding-top: 1rem; border-top: 1px solid var(--trait);
  font-size: .78rem; color: var(--doux); }
</style>
"""


# --- Bouton « Me localiser » ----------------------------------------------------
# Petit composant fait maison (st.components.v2, inclus dans Streamlit) : le
# navigateur donne la position du téléphone ou de l'ordinateur, avec l'accord
# de l'utilisateur. Le navigateur n'accepte que si la page est en https ou
# ouverte sur l'ordinateur lui-même (localhost).
URL_COMMUNE_DU_POINT = "https://geo.api.gouv.fr/communes"  # API officielle, sans clé
DELAI_POSITION_SECONDES = 5

# Icône « viseur » dessinée en SVG (plus nette qu'un émoji), couleur du texte.
HTML_POSITION = """
<button type="button">
  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none"
       stroke="currentColor" stroke-width="2" stroke-linecap="round">
    <circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.5" fill="currentColor"/>
    <path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>
  </svg>
  Me localiser
</button>
<span class="message"></span>
"""
CSS_POSITION = """
button { display: inline-flex; align-items: center; gap: .45rem;
  font: inherit; font-size: .9rem; font-weight: 600; padding: .4rem .9rem;
  cursor: pointer; border: 1.5px solid #2453D4; border-radius: 999px; white-space: nowrap;
  background: #FFFFFF; color: #2453D4; }
button:hover { background: #E8EEFC; }
button:disabled { opacity: .6; cursor: wait; }
.message { margin-left: .6rem; font-size: .82rem; color: #5B6780; }
"""
# Au clic : demande la position, puis l'envoie à Python (setStateValue).
JS_POSITION = """
export default function (component) {
  const { parentElement, setStateValue } = component;
  const bouton = parentElement.querySelector("button");
  const message = parentElement.querySelector(".message");
  bouton.onclick = () => {
    if (!window.isSecureContext || !navigator.geolocation) {
      setStateValue("erreur", { raison: "non_securise", heure: Date.now() });
      return;
    }
    bouton.disabled = true;
    message.textContent = "Recherche de votre position…";
    navigator.geolocation.getCurrentPosition(
      (p) => {
        bouton.disabled = false;
        message.textContent = "";
        setStateValue("position", { lat: p.coords.latitude, lon: p.coords.longitude,
                                    heure: Date.now() });
      },
      (e) => {
        bouton.disabled = false;
        message.textContent = "";
        setStateValue("erreur", { raison: e.code === 1 ? "refus" : "introuvable",
                                  heure: Date.now() });
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 }
    );
  };
}
"""
MESSAGES_POSITION = {
    "non_securise": "La localisation ne marche qu'en https ou sur l'ordinateur qui "
                    "fait tourner l'app (localhost).",
    "refus": "Localisation refusée : autorisez-la dans les réglages du navigateur, "
             "ou choisissez une ville dans la liste.",
    "introuvable": "Position introuvable pour le moment. Réessayez ou choisissez "
                   "une ville dans la liste.",
}
BOUTON_POSITION = st.components.v2.component(
    "bouton_position", html=HTML_POSITION, css=CSS_POSITION, js=JS_POSITION,
)


# --- Appels aux modules mis en cache ------------------------------------------

@st.cache_data(ttl=DUREE_CACHE_SECONDES)
def charger_stations_en_cache(codes_postaux):
    """Appelle stations.charger_stations et garde le résultat 10 minutes."""
    return stations.charger_stations(codes_postaux)


@st.cache_data(ttl=DUREE_CACHE_SECONDES)
def derniere_mise_a_jour_en_cache():
    """Appelle stations.derniere_mise_a_jour, gardé 10 minutes."""
    return stations.derniere_mise_a_jour()


@st.cache_data
def codes_postaux_zone_en_cache(commune):
    """Codes postaux de la commune et de ses voisines (voisines.py).

    Les communes ne changent pas : gardé tant que l'app tourne.
    """
    return voisines.codes_postaux_zone(commune, RAYON_VOISINES_KM)


@st.cache_data
def liste_communes():
    """Toutes les communes de communes.py, pour l'autocomplétion.

    Une ligne par commune : « Toulon (83) · 83000, 83100, 83200 ». Au-delà de
    4 codes postaux, « Paris (75) · 75001 à 75020 », pour garder des lignes
    courtes (un code précis comme 75015 se valide alors avec Entrée).
    Les plus peuplées d'abord : en tapant « Toulon », Toulon passe avant
    Toulon-sur-Arroux. Renvoie un dictionnaire « texte affiché » -> code INSEE.
    """
    toutes = sorted(communes.charger_communes(), key=lambda c: -c["population"])
    liste = {}
    for c in toutes:
        codes = c["codes_postaux"]
        if len(codes) > MAX_CODES_POSTAUX_AFFICHES:
            texte_codes = f"{codes[0]} à {codes[-1]}"
        else:
            texte_codes = ", ".join(codes)
        texte = f"{c['nom']} ({c['code_departement']}) · {texte_codes}"
        if texte in liste:  # même nom, mêmes codes : rare, on ajoute l'INSEE
            texte += f" · {c['code_insee']}"
        liste[texte] = c["code_insee"]
    return liste


@st.cache_data
def noms_stations():
    """Dictionnaire identifiant officiel -> nom de la station (« Esso »...).

    Lu une seule fois. Si le fichier manque ou est abîmé, renvoie {} :
    l'app s'affiche alors sans les noms.
    """
    try:
        return json.loads(FICHIER_NOMS.read_text(encoding="utf-8"))["noms"]
    except (OSError, ValueError, KeyError):
        return {}


def ajouter_noms(toutes):
    """Ajoute la colonne « nom » (vide si inconnu) au tableau des stations."""
    toutes = toutes.copy()
    toutes["nom"] = toutes["id"].astype(str).map(noms_stations()).fillna("")
    return toutes


# --- Mise en forme des textes --------------------------------------------------

def avec_article(carburant, negatif=False):
    """Renvoie le carburant précédé de son article.

    Phrase affirmative : « du Gazole », « de l'E10 ».
    Phrase négative (negatif=True) : « de Gazole », « d'E10 ».
    """
    commence_par_voyelle = carburant[0] in "AEIOU"
    if negatif:
        return f"d'{carburant}" if commence_par_voyelle else f"de {carburant}"
    return f"de l'{carburant}" if commence_par_voyelle else f"du {carburant}"


def en_euros(prix):
    """2.317 -> « 2,32 € »."""
    return f"{prix:.2f} €".replace(".", ",")


def anciennete(jours):
    """Nombre de jours -> texte court : « aujourd'hui », « il y a 3 j »."""
    return "aujourd'hui" if jours == 0 else f"il y a {jours} j"


def pastille(texte, couleur="neutre", point=False):
    """Petite étiquette arrondie (HTML)."""
    rond = '<span class="point"></span>' if point else ""
    return f'<span class="pastille {couleur}">{rond}{escape(texte)}</span>'


def formater_horaires(horaires):
    """Regroupe les jours consécutifs qui ont les mêmes horaires.

    « Lun 07:00-20:00; ... ; Dim 07:00-20:00 » devient
    « Tous les jours 07:00-20:00 ».
    « Lun 06:00-19:00; ... ; Sam 06:00-19:00; Dim fermé » devient
    « Lun-Sam 06:00-19:00; Dim fermé ».
    Si le texte n'a pas ce format (« 24/24 (automate) »...), il est
    gardé tel quel.
    """
    if pd.isna(horaires):
        return NON_RENSEIGNE

    # 1. Découper le texte en paires (jour, plage), ex. ("Lun", "07:00-20:00").
    jours_plages = []
    for morceau in horaires.split("; "):
        jour, _, plage = morceau.partition(" ")
        if jour not in JOURS or not plage:
            return horaires  # format inattendu : on n'invente rien
        jours_plages.append((jour, plage))

    # 2. Regrouper les jours qui se suivent et ont la même plage.
    groupes = []  # chaque groupe : [premier jour, dernier jour, plage]
    for jour, plage in jours_plages:
        dernier = groupes[-1] if groupes else None
        if (
            dernier is not None
            and dernier[2] == plage  # même plage horaire
            and JOURS.index(jour) == JOURS.index(dernier[1]) + 1  # suit
        ):
            dernier[1] = jour
        else:
            groupes.append([jour, jour, plage])

    # 3. Écrire le résultat.
    if len(groupes) == 1 and len(jours_plages) == 7:
        plage = groupes[0][2]
        if plage == "fermé":
            return "Fermé tous les jours"
        return f"Tous les jours {plage}"
    parties = []
    for premier, dernier, plage in groupes:
        jours = premier if premier == dernier else f"{premier}-{dernier}"
        parties.append(f"{jours} {plage}")
    return "; ".join(parties)


def horaires_en_lignes(horaires):
    """Horaires regroupés (formater_horaires), une ligne par groupe de jours (HTML)."""
    texte = formater_horaires(horaires)
    if texte in (NON_RENSEIGNE, "") or texte.startswith("24/24"):
        return (f'<div class="horaires"><div><span>Horaires</span>'
                f"<span>{escape(texte)}</span></div></div>")
    lignes = ""
    for groupe in texte.split("; "):
        if groupe.startswith("Tous les jours"):
            jours, plage = "Tous les jours", groupe.removeprefix("Tous les jours ")
        else:
            jours, _, plage = groupe.partition(" ")
        lignes += f"<div><span>{escape(jours)}</span><span>{escape(plage)}</span></div>"
    # stations.py n'écrit pas les jours de fermeture : on les ajoute pour ne
    # pas laisser de trou.
    jours_ouverts = {morceau.split(" ", 1)[0] for morceau in horaires.split("; ")}
    fermes = [jour for jour in JOURS if jour not in jours_ouverts]
    if fermes:
        lignes += f"<div><span>{', '.join(fermes)}</span><span>Fermé</span></div>"
    return f'<div class="horaires">{lignes}</div>'


def etat_ouverture(horaires, automate):
    """Dit si la station est ouverte maintenant (heure de Paris).

    Lit le texte d'horaires de stations.py (« Lun 07:00-20:00; Mar ... »).
    Renvoie (texte, couleur), ou None si on ne sait pas.
    """
    if horaires.startswith("24/24") or (automate and horaires == NON_RENSEIGNE):
        return "Ouvert 24 h/24 (automate)", "vert"
    maintenant = datetime.now(ZoneInfo("Europe/Paris"))
    jour, heure = JOURS[maintenant.weekday()], maintenant.strftime("%H:%M")
    creneaux = [morceau.split(" ", 1)[1] for morceau in horaires.split("; ")
                if morceau.startswith(jour + " ") and "-" in morceau]
    if any(debut <= heure <= fin for debut, fin in (c.split("-") for c in creneaux)):
        return "Ouvert maintenant", "vert"
    if automate:  # fermée, mais l'automate permet de payer par carte
        return "Fermée, automate 24 h/24", "jaune"
    if not creneaux:
        return None if horaires == NON_RENSEIGNE else ("Fermé aujourd'hui", "rouge")
    return "Fermé en ce moment", "rouge"


# --- Fonctions d'affichage, dans l'ordre de la page ----------------------------

@st.cache_data(show_spinner=False)
def commune_du_point(lat, lon):
    """Code INSEE de la commune où se trouve le point, ou None.

    Demande à geo.api.gouv.fr ; si l'API ne répond pas, prend la commune de
    communes.py dont le centre est le plus proche (voisines.distance_km).
    """
    try:
        reponse = requests.get(URL_COMMUNE_DU_POINT,
                               params={"lat": lat, "lon": lon, "fields": "code"},
                               timeout=DELAI_POSITION_SECONDES)
        reponse.raise_for_status()
        trouvees = reponse.json()
        if trouvees:
            return trouvees[0]["code"]
    except (requests.RequestException, ValueError, KeyError):
        pass
    avec_centre = [c for c in communes.charger_communes() if c["lat"] is not None]
    if not avec_centre:
        return None
    plus_proche = min(avec_centre,
                      key=lambda c: voisines.distance_km(lat, lon, c["lat"], c["lon"]))
    return plus_proche["code_insee"]


def choisir_ville(texte, heure):
    """Au clic sur « Vous êtes à ... » : sélectionne la ville dans la liste.

    Appelée avant le nouvel affichage (on_click) : la liste s'affiche alors
    directement sur cette ville, et la recherche se lance.
    """
    st.session_state["ville"] = texte
    st.session_state["position_traitee"] = heure


def oublier_position():
    """Une ville choisie à la main : on ne propose plus celle de la position,
    et on efface le message d'erreur éventuel."""
    position = st.session_state.get("position_resultat")
    if position:
        st.session_state["position_traitee"] = position["heure"]
    erreur = st.session_state.get("erreur_resultat")
    if erreur:
        st.session_state["erreur_traitee"] = erreur["heure"]


def afficher_localisation(colonne, suite):
    """Bouton « Me localiser » dans `colonne` ; la ville proposée ou un
    message d'erreur dans `suite` (sous la liste des villes)."""
    with colonne:
        resultat = BOUTON_POSITION(key="localisation",
                                   on_position_change=lambda: None,
                                   on_erreur_change=lambda: None)
    position = getattr(resultat, "position", None)
    erreur = getattr(resultat, "erreur", None)
    st.session_state["position_resultat"] = position
    st.session_state["erreur_resultat"] = erreur

    # Erreur plus récente que la dernière position : on l'explique.
    if erreur and (not position or erreur["heure"] > position["heure"]):
        if erreur["heure"] != st.session_state.get("erreur_traitee"):
            suite.caption(MESSAGES_POSITION.get(erreur["raison"], MESSAGES_POSITION["introuvable"]))
        return
    if not position or position["heure"] == st.session_state.get("position_traitee"):
        return  # pas de position, ou déjà utilisée

    code_insee = commune_du_point(round(position["lat"], 4), round(position["lon"], 4))
    texte = next((t for t, insee in liste_communes().items() if insee == code_insee), None)
    if texte is None:
        suite.caption(MESSAGES_POSITION["introuvable"])
        return
    nom = texte.split(" (")[0]
    suite.button(f"{nom} : voir les stations", type="primary", icon=":material/my_location:",
                   on_click=choisir_ville, args=(texte, position["heure"]),
                   width="stretch")


def afficher_recherche():
    """Lieu (localisation, ville avec autocomplétion, voisines), puis carburant.

    Renvoie (carburant, texte choisi dans la liste ou tapé, avec_voisines).
    """
    textes = list(liste_communes())

    # bind="query-params" : la ville, le carburant et l'interrupteur sont
    # écrits dans l'adresse de la page (?ville=...&carburant=SP95). Si on
    # recharge la page, on retrouve sa recherche au lieu de repartir de zéro,
    # et on peut partager le lien.

    # Une seule carte blanche pour la recherche : le lieu en haut, le
    # carburant en dessous. (key="bloc_recherche" : sert au CSS.)
    bloc = st.container(border=True, key="bloc_recherche")

    # --- Le lieu : « Me localiser » et la ville sur une ligne, puis les voisines.
    bloc.html('<div class="libelle-bloc">Lieu</div>')
    col_bouton, col_liste = bloc.columns([1, 4.5], gap="small",
                                         vertical_alignment="center")
    suite = bloc.container()  # sous la ligne : ville proposée ou erreur
    afficher_localisation(col_bouton, suite)
    # La liste se filtre pendant la frappe (nom ou code postal). Un texte qui
    # n'est pas dans la liste (« saint etienne » sans accent...) est accepté
    # avec Entrée, puis cherché par communes.chercher_commune. Aucune ville
    # choisie au départ (index=None) : un message explique quoi faire.
    # Étiquette cachée (label_visibility) : « Lieu » sert de titre, et le
    # texte d'aide dans le champ dit quoi taper.
    choix = col_liste.selectbox(
        "Ville ou code postal", textes, index=None, label_visibility="collapsed",
        placeholder="Ville ou code postal (ex. : Bastia, 20200)",
        accept_new_options=True, filter_mode="contains",
        key="ville", bind="query-params", on_change=oublier_position,
    )
    avec_voisines = bloc.toggle(
        f"Inclure les communes à moins de {RAYON_VOISINES_KM} km", value=True,
        key="voisines", bind="query-params",
    )

    # --- Le carburant, sous un trait fin.
    bloc.html('<hr class="trait-bloc">')
    carburant = bloc.segmented_control(
        "Carburant", CARBURANTS, default="Gazole", selection_mode="single",
        key="carburant", bind="query-params",
    ) or "Gazole"  # si on désélectionne le bouton, on revient au gazole
    return carburant, choix, avec_voisines


def trouver_commune(choix):
    """Commune au format du contrat, à partir du texte choisi ou tapé."""
    code_insee = liste_communes().get(choix)
    if code_insee:
        return communes.commune_par_insee(code_insee)
    return communes.chercher_commune(choix)


def afficher_fraicheur(nom_commune, maj_flux, stations_dispo):
    """Indique, sans rien inventer, de quand datent les données.

    Disponibilités : le contrat ne donne qu'une heure globale, celle du flux.
    Prix : chaque prix a sa propre date (maj_prix), on compte les anciens.
    """
    st.caption(
        f"{nom_commune} · Disponibilités : flux officiel du "
        f"{maj_flux:%d/%m} à {maj_flux.hour} h {maj_flux:%M}"
    )

    dates_prix = stations_dispo["maj_prix"].dropna()
    if dates_prix.empty:
        return  # aucune date de prix : on n'affiche rien plutôt qu'inventer
    anciennetes = (maj_flux - dates_prix).dt.days
    nb_anciens = (anciennetes > SEUIL_PRIX_ANCIEN_JOURS).sum()
    if nb_anciens == 0:
        return  # tous les prix sont récents : rien à signaler
    verbe = "a" if nb_anciens == 1 else "ont"
    st.caption(
        f"🕓 {nb_anciens} prix sur {len(dates_prix)} {verbe} "
        f"plus de {SEUIL_PRIX_ANCIEN_JOURS} jours."
    )


def afficher_zone(commune, codes_postaux):
    """Pastilles : commune et codes postaux voisins ajoutés à la recherche."""
    nb_ajoutes = len(codes_postaux) - len(commune["codes_postaux"])
    texte_zone = f"{commune['nom']} · {', '.join(commune['codes_postaux'])}"
    st.html(
        '<div class="legende">'
        + pastille(texte_zone, "neutre longue")
        + (pastille(f"+ {nb_ajoutes} codes postaux voisins ({RAYON_VOISINES_KM} km)")
           if nb_ajoutes > 0 else "")
        + "</div>"
    )


def afficher_message_disponibilite(tension_zone, carburant):
    """Affiche une phrase calme et factuelle sur la disponibilité."""
    nb_disponibles = tension_zone["nb_disponibles"]
    nb_total = tension_zone["nb_total"]
    nom = avec_article(carburant)

    if nb_total == 0:
        nom_negatif = avec_article(carburant, negatif=True)
        message = f"Aucune station de cette zone ne vend {nom_negatif}."
    elif nb_disponibles == 0 and nb_total == 1:
        message = (
            f"La seule station qui vend {nom} dans cette zone "
            "ne le propose pas en ce moment."
        )
    elif nb_disponibles == 0:
        message = (
            f"Aucune des {nb_total} stations qui vendent {nom} "
            "dans cette zone ne le propose en ce moment."
        )
    elif nb_disponibles == 1:
        message = f"1 station sur {nb_total} propose {nom} en ce moment."
    else:
        message = (
            f"{nb_disponibles} stations sur {nb_total} proposent {nom} "
            "en ce moment."
        )
    st.info(message)


def afficher_indicateurs(tension_zone):
    """Un seul encart : stations disponibles et tension, sur une ligne.

    « Stations disponibles », « Tension aujourd'hui » avec sa pastille, le
    texte d'aide et la remarque « peu de stations ». Le fond de l'encart
    prend la couleur de la tension.
    """
    if tension_zone["nb_total"] == 0:
        return  # personne ne vend ce carburant : le message bleu suffit
    couleur = tension_zone["couleur"]
    # La clé « fiable » n'est pas dans le contrat : si elle manque,
    # on la suppose vraie.
    zone_fiable = tension_zone.get("fiable", True)
    prudence = ""
    if tension_zone["nb_total"] < SEUIL_PETITE_ZONE or not zone_fiable:
        prudence = ('<div class="encart-note">Zone avec peu de stations : '
                    "indicateur à prendre avec prudence.</div>")
    aide = f"Tension = {AIDE_TENSION[0].lower()}{AIDE_TENSION[1:]}"
    st.html(f"""
<div class="encart-tension {escape(couleur)}">
  <div class="encart-ligne">
    <span>Stations disponibles <b>{tension_zone['nb_disponibles']} / {tension_zone['nb_total']}</b></span>
    <span class="encart-sep">·</span>
    <span>Tension aujourd'hui {PASTILLES.get(couleur, escape(couleur))}</span>
  </div>
  <div class="encart-note">{escape(aide)}</div>
  {prudence}
</div>
""")


def afficher_top5(disponibles):
    """Les 5 moins chères en cartes.

    Pas de nouveau tri : correspondance.filtrer renvoie déjà les stations de
    la moins chère à la plus chère. Un prix de plus de 7 jours reste dans le
    classement, avec une pastille ambre 🕓 (écarter les prix anciens est une
    proposition, pas encore votée par le groupe). Renvoie le top 5 (pour la carte).
    """
    top = disponibles.head(NB_STATIONS_TOP)
    if top.empty:
        return top

    st.subheader(f"Les {len(top)} moins chères" if len(top) > 1 else "La moins chère")
    cartes = ""
    for rang, s in enumerate(top.itertuples(), start=1):
        if s.anciennete_prix_jours > SEUIL_PRIX_ANCIEN_JOURS:
            age = pastille(f"🕓 prix vieux de {s.anciennete_prix_jours} j", "jaune")
        else:
            age = pastille(anciennete(s.anciennete_prix_jours))
        # Liens fabriqués par correspondance.py : affichés seulement s'ils existent.
        liens = f'<a href="{escape(s.lien_itineraire)}" target="_blank">Itinéraire →</a>'
        if s.lien_station:
            liens += f'<a href="{escape(s.lien_station)}" target="_blank">Fiche</a>'
        cartes += f"""<div class="top">
  <div class="top-haut"><span class="rang">{rang}</span>{age}</div>
  <div class="prix">{en_euros(s.prix)} <small>/ litre</small></div>
  <div class="nom-station">{escape(s.nom)}</div>
  <div class="adresse">{escape(s.adresse)}</div>
  <div class="ville">{escape(s.ville)}</div>
  <div class="liens">{liens}</div>
</div>"""
    st.html(f'<div class="grille-top">{cartes}</div>')
    return top

    st.subheader(f"Les {len(top)} moins chères" if len(top) > 1 else "La moins chère")
    if top.empty:
        st.html(f'<div class="encadre ambre">Aucun prix mis à jour depuis moins de '
                f"{SEUIL_PRIX_ANCIEN_JOURS} jours : consultez la liste complète.</div>")
    cartes = ""
    for rang, s in enumerate(top.itertuples(), start=1):
        # Liens fabriqués par correspondance.py : affichés seulement s'ils existent.
        liens = f'<a href="{escape(s.lien_itineraire)}" target="_blank">Itinéraire →</a>'
        if s.lien_station:
            liens += f'<a href="{escape(s.lien_station)}" target="_blank">Fiche</a>'
        cartes += f"""<div class="top">
  <div class="top-haut"><span class="rang">{rang}</span>{pastille(anciennete(s.anciennete_prix_jours))}</div>
  <div class="prix">{en_euros(s.prix)} <small>/ litre</small></div>
  <div class="nom-station">{escape(s.nom)}</div>
  <div class="adresse">{escape(s.adresse)}</div>
  <div class="ville">{escape(s.ville)}</div>
  <div class="liens">{liens}</div>
</div>"""
    st.html(f'<div class="grille-top">{cartes}</div>')

    # Stations écartées alors qu'elles affichent un prix plus bas : on dit pourquoi.
    seuil = recents["prix"].iloc[0] if not recents.empty else float("inf")
    ecartees = disponibles[(disponibles["anciennete_prix_jours"] > SEUIL_PRIX_ANCIEN_JOURS)
                           & (disponibles["prix"] < seuil)]
    if len(ecartees):
        details = ", ".join(
            f"{escape(s.nom + ', ' if s.nom else '')}{escape(s.adresse)} ({en_euros(s.prix)}, prix vieux de {s.anciennete_prix_jours} j)"
            for s in ecartees.itertuples()
        )
        st.html(f'<div class="encadre ambre"><b>Prix plus bas mais anciens, non retenus :</b> '
                f"{details}. La station a pu changer de prix ou être en rupture depuis.</div>")
    return top


def preparer_points_carte(toutes, disponibles, top, carburant):
    """Une ligne par station qui vend ce carburant, avec sa couleur sur la carte.

    Bleu numéroté : les 5 moins chères. Vert : disponible. Rouge : en rupture.
    """
    rang_top = {id_station: rang for rang, id_station in enumerate(top["id"], start=1)}
    points = toutes[toutes["carburant"] == carburant].dropna(subset=["lat", "lon"]).copy()
    points["rang"] = points["id"].map(rang_top).fillna(0).astype(int)
    points["couleur"] = [BLEU if rang else (VERT if dispo else ROUGE)
                         for rang, dispo in zip(points["rang"], points["disponible"])]
    points["prix_texte"] = [en_euros(p) + "/L" if pd.notna(p) else "en rupture"
                            for p in points["prix"]]
    points["etiquette"] = [str(rang) if rang else "" for rang in points["rang"]]
    # Texte au survol d'un point : nom (s'il est connu), adresse, ville, prix.
    points["survol"] = [
        "\n".join(t for t in (nom, adresse, ville, prix) if t)
        for nom, adresse, ville, prix in zip(points["nom"], points["adresse"],
                                             points["ville"], points["prix_texte"])
    ]
    points = points.merge(disponibles[["id", "lien_itineraire", "lien_station"]],
                          on="id", how="left")
    return points.fillna({"lien_itineraire": "", "lien_station": ""}).reset_index(drop=True)


def vue_carte(points, commune):
    """Centre et zoom de la carte pour que tous les points soient visibles.

    Calcul de la projection des cartes web (Mercator) : à chaque niveau de
    zoom, la carte est 2 fois plus grande. On prend une petite carte (celle
    d'un téléphone) pour que tout soit visible aussi sur mobile.
    """
    largeur_px, hauteur_px = 340, 320  # taille utile de la carte sur téléphone
    if points.empty:  # rien à montrer : centre de la commune
        return pdk.ViewState(latitude=commune["lat"], longitude=commune["lon"], zoom=12)
    lat_min, lat_max = points["lat"].min(), points["lat"].max()
    lon_min, lon_max = points["lon"].min(), points["lon"].max()

    def y_mercator(lat):
        return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))

    ecart_lon = max(lon_max - lon_min, 0.005)  # une seule station : pas de zoom infini
    ecart_y = max(y_mercator(lat_max) - y_mercator(lat_min), 0.0001)
    # Au zoom 0, le monde entier tient dans 512 pixels (cartes pydeck).
    zoom_largeur = math.log2(largeur_px * 360 / (512 * ecart_lon))
    zoom_hauteur = math.log2(hauteur_px * 2 * math.pi / (512 * ecart_y))
    zoom = min(zoom_largeur, zoom_hauteur, 14) - 0.3  # 0.3 : un peu de marge autour
    return pdk.ViewState(latitude=(lat_min + lat_max) / 2,
                         longitude=(lon_min + lon_max) / 2, zoom=zoom)


def afficher_carte(points, commune, recherche):
    """Carte cliquable (pydeck). Renvoie l'id de la station cliquée, ou None."""
    # Tailles en pixels pour que les points ne grossissent pas au zoom. Les
    # guillemets doublés sont voulus : pydeck prend tout texte simple pour un
    # nom de colonne.
    calques = [
        pdk.Layer("ScatterplotLayer", data=points[points["rang"] == 0], id="stations",
                  get_position=["lon", "lat"], get_fill_color="couleur",
                  radius_units='"pixels"', get_radius=7, stroked=True,
                  get_line_color=[255, 255, 255], line_width_min_pixels=1.5, pickable=True),
        pdk.Layer("ScatterplotLayer", data=points[points["rang"] > 0], id="top",
                  get_position=["lon", "lat"], get_fill_color="couleur",
                  radius_units='"pixels"', get_radius=12, stroked=True,
                  get_line_color=[255, 255, 255], line_width_min_pixels=2, pickable=True),
        pdk.Layer("TextLayer", data=points[points["rang"] > 0], id="numeros",
                  get_position=["lon", "lat"], get_text="etiquette",
                  get_size=14, get_color=[255, 255, 255], font_weight='"bold"'),
    ]
    evenement = st.pydeck_chart(
        pdk.Deck(
            layers=calques,
            initial_view_state=vue_carte(points, commune),
            # Pas de zoom à la molette : la molette fait défiler la page.
            # On zoome avec les boutons + et -, un double-clic ou en pinçant.
            views=[pdk.View(type="MapView", controller={"scrollZoom": False})],
            map_provider="carto", map_style=pdk.map_styles.CARTO_LIGHT,
            tooltip={"text": "{survol}"},
        ),
        on_select="rerun", selection_mode="single-object", key=f"carte_{recherche}", height=480,
    )
    st.html('<div class="legende">'
            + pastille("1 à 5 : les moins chères", "bleu")
            + pastille("Disponible", "vert", point=True)
            + pastille("En rupture", "rouge", point=True)
            + "</div>")
    objets = evenement.selection.get("objects", {})
    return (objets.get("top") or objets.get("stations") or [{}])[0].get("id")


def afficher_liste(disponibles, recherche):
    """Tableau des stations disponibles, une ligne à cocher.

    `recherche` entre dans le nom du tableau (key) : à chaque nouvelle
    recherche, c'est un nouveau tableau, sans case cochée. Sinon Streamlit
    garderait la ligne cochée (par son numéro) d'une ville à l'autre.
    Renvoie l'id de la station cochée, ou None.
    """
    st.subheader(f"{len(disponibles)} stations disponibles")
    liste = disponibles.reset_index(drop=True)
    # Prix écrit à la française (2,249 €). Tous les prix ont le même nombre
    # de chiffres : le tri du tableau reste juste.
    liste["prix_texte"] = [f"{p:.3f} €".replace(".", ",") for p in liste["prix"]]
    liste["mise_a_jour"] = [("🕓 " if j > SEUIL_PRIX_ANCIEN_JOURS else "") + anciennete(j)
                            for j in liste["anciennete_prix_jours"]]
    evenement = st.dataframe(
        liste[["prix_texte", "mise_a_jour", "nom", "adresse", "ville"]],
        column_config={
            "prix_texte": "Prix",
            "mise_a_jour": "Mis à jour",
            "nom": "Station",
            "adresse": "Adresse",
            "ville": "Commune",
        },
        hide_index=True, height=400, width="stretch",
        on_select="rerun", selection_mode="single-row", key=f"liste_{recherche}",
    )
    st.caption("Cochez une ligne pour afficher la station.")
    lignes = evenement.selection.get("rows", [])
    return liste.loc[lignes[0], "id"] if lignes else None


def station_choisie(clic_carte, clic_liste, ids_valides):
    """La station à afficher : le dernier clic, sur la carte ou dans le tableau.

    On compare avec les clics de l'affichage précédent, gardés dans
    st.session_state, pour savoir lequel est nouveau.
    """
    precedents = st.session_state.get("derniers_clics", (None, None))
    if clic_carte and clic_carte != precedents[0]:
        choix = clic_carte
    elif clic_liste and clic_liste != precedents[1]:
        choix = clic_liste
    else:
        choix = st.session_state.get("station_choisie")
    st.session_state["derniers_clics"] = (clic_carte, clic_liste)
    if choix not in ids_valides:  # par prudence : station absente de la carte
        choix = None
    st.session_state["station_choisie"] = choix
    return choix


def afficher_fiche(s):
    """Encart de la station choisie : prix, ouverture, horaires, liens."""
    with st.container(border=True):
        rang = f'<span class="rang">{s["rang"]}</span>' if s["rang"] else ""
        etat = etat_ouverture(s["horaires"], bool(s["automate_24_24"]))
        # Titre : le nom de la station s'il est connu, sinon son adresse.
        titre = s["nom"] or s["adresse"]
        sous_titre = ([s["adresse"]] if s["nom"] else []) + [s["ville"], s["prix_texte"]]
        st.html(
            f'<div class="fiche-titre">{rang}<span>{escape(titre)}</span></div>'
            f'<div class="fiche-sous">{escape(" · ".join(sous_titre))}</div>'
            + '<div class="legende" style="margin-top:0">'
            + (pastille(etat[0], etat[1], point=True) if etat
               else pastille("Ouverture non renseignée"))
            + ("" if s["disponible"] else pastille("Carburant en rupture", "rouge", point=True))
            + "</div>" + horaires_en_lignes(s["horaires"])
        )
        if s["lien_itineraire"]:
            b1, b2 = st.columns(2)
            b1.link_button("Itinéraire", s["lien_itineraire"], type="primary",
                           icon="🚗", width="stretch")
            if s["lien_station"]:
                b2.link_button("Fiche", s["lien_station"], width="stretch")


def afficher_carte_et_fiche(toutes, disponibles, top, carburant, commune, avec_voisines):
    """Carte à gauche ; à droite, la fiche de la station choisie et la liste."""
    points = preparer_points_carte(toutes, disponibles, top, carburant)
    # Une recherche = une commune, un carburant, avec ou sans voisines.
    recherche = f"{commune['code_insee']}_{carburant}_{avec_voisines}"
    if st.session_state.get("recherche") != recherche:  # nouvelle recherche :
        st.session_state["recherche"] = recherche        # on oublie la station
        st.session_state["station_choisie"] = None       # choisie avant
        st.session_state["derniers_clics"] = (None, None)
    st.write("")
    gauche, droite = st.columns([3, 2], gap="large")
    with gauche:
        clic_carte = afficher_carte(points, commune, recherche)
    with droite:
        panneau = st.container()  # la fiche s'affiche ici, au-dessus du tableau
        clic_liste = afficher_liste(disponibles, recherche) if not disponibles.empty else None
        choix = station_choisie(clic_carte, clic_liste, set(points["id"]))
        with panneau:
            if choix:
                afficher_fiche(points[points["id"] == choix].iloc[0])
            else:
                st.html('<div class="encadre bleu" style="margin-top:0">Touchez un point de '
                        "la carte ou cochez une ligne du tableau pour voir la station, ses "
                        "horaires et l'itinéraire.</div>")


def afficher_pied():
    st.html('<div class="pied">Source : flux officiel des prix des carburants '
            "(data.economie.gouv.fr), mis à jour environ toutes les 15 minutes. Les prix et les "
            "ruptures sont déclarés par les stations ; noms des stations © contributeurs "
            "OpenStreetMap ; 🕓 signale un prix qui n'a pas été "
            f"mis à jour depuis plus de {SEUIL_PRIX_ANCIEN_JOURS} jours.</div>")


# --- Page principale -------------------------------------------------------------

def main():
    """Page principale : saisie, appels aux modules, puis affichage."""
    # Icône de l'onglet : logo.png (même dessin que logo.svg), ⛽ s'il manque.
    icone = str(FICHIER_ICONE) if FICHIER_ICONE.exists() else "⛽"
    st.set_page_config(page_title="Info Carburant", page_icon=icone, layout="wide")
    st.html(CSS)
    # Logo (logo.svg, à côté de app.py) puis titre, sur une ligne. Le logo
    # est passé en image (<img>) : st.html retire le SVG écrit directement.
    try:
        contenu = base64.b64encode(FICHIER_LOGO.read_bytes()).decode()
        logo = f'<img src="data:image/svg+xml;base64,{contenu}" alt="">'
    except OSError:
        logo = ""  # logo absent : le titre seul
    st.html(f'<div class="entete">{logo}<h1>Info Carburant</h1></div>')
    st.html('<div class="entete-sous-titre">Prix et disponibilité des stations près de '
            "chez vous, en direct, en France métropolitaine</div>")

    # Appels aux modules. En cas de panne, message calme au lieu d'une
    # erreur technique.
    try:
        carburant, choix, avec_voisines = afficher_recherche()
        commune = trouver_commune(choix) if choix else None
    except ERREURS_COMMUNES:
        st.warning(MESSAGE_PANNE)
        st.stop()
    if not choix:  # premier chargement : rien de choisi
        st.html('<div class="encadre bleu">Touchez <b>Me localiser</b> pour voir les '
                "stations autour de vous, ou tapez une ville ou un code postal.</div>")
        afficher_pied()
        st.stop()
    if commune is None:
        st.warning("Ville ou code postal introuvable. Vérifiez l'orthographe "
                   "ou essayez un code postal à 5 chiffres.")
        st.stop()

    codes_postaux = commune["codes_postaux"]
    if avec_voisines:
        try:
            codes_postaux = codes_postaux_zone_en_cache(commune)
        except ERREURS_RESEAU:
            st.caption("Communes voisines indisponibles pour le moment : "
                       f"stations de {commune['nom']} seulement.")

    try:
        toutes = charger_stations_en_cache(codes_postaux)
        maj = derniere_mise_a_jour_en_cache()
    except ERREURS_STATIONS:
        st.warning(MESSAGE_PANNE)
        st.stop()

    toutes = ajouter_noms(toutes)
    disponibles = correspondance.filtrer(toutes, carburant)
    tension_zone = tension.calculer_tension(toutes, carburant)

    afficher_fraicheur(commune["nom"], maj, disponibles)
    afficher_zone(commune, codes_postaux)

    if toutes.empty:
        st.info(
            "Aucune station-service n'est référencée "
            f"pour {commune['nom']}."
        )
        st.stop()

    # La phrase bleue ferait doublon avec « Stations disponibles » : elle
    # s'affiche seulement quand aucune station ne propose le carburant (les
    # indicateurs ne disent alors pas tout). Les indicateurs passent avant
    # les 5 moins chères.
    if tension_zone["nb_disponibles"] == 0:
        afficher_message_disponibilite(tension_zone, carburant)
    if tension_zone["nb_total"] == 0:
        st.stop()
    afficher_indicateurs(tension_zone)
    top = afficher_top5(disponibles)
    afficher_carte_et_fiche(toutes, disponibles, top, carburant, commune, avec_voisines)
    afficher_pied()


# Lance la page seulement si ce fichier est exécuté directement
# (uv run streamlit run app.py), pas s'il est importé par un test.
if __name__ == "__main__":
    main()
