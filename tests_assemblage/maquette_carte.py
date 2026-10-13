"""Maquette de l'interface : proposition de design pour app.py (action 8, Mathieu).

Lancement, depuis le dossier du projet (avec le thème graphique) :
    uv run python tests_assemblage/lancer_maquette.py

Ne modifie aucun fichier du projet : appelle seulement les modules de l'équipe
par les fonctions du contrat. Testée le 08/10/2026 dans un navigateur.

Contenu, de haut en bas : recherche (carburant + ville), deux indicateurs,
les 5 moins chères (prix de moins de 7 jours), puis la carte cliquable à
gauche et la liste complète à droite.
"""

import sys
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # dossier du projet
import communes  # noqa: E402
import correspondance  # noqa: E402
import stations  # noqa: E402
import tension  # noqa: E402
from app import formater_horaires  # noqa: E402  (fonction de Mathieu, réutilisée sans modifier app.py)

CARBURANTS = ["Gazole", "SP95", "SP98", "E10", "E85", "GPLc"]
PRIX_RECENT_JOURS = 7  # au-delà, un prix est jugé ancien (proposition I5 du rapport)
NB_TOP = 5
JOURS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]

# Couleurs (les mêmes que le thème du lanceur). Listes [rouge, vert, bleu, opacité] pour la carte.
BLEU, VERT, ROUGE = [36, 83, 212, 255], [30, 158, 90, 230], [217, 72, 59, 230]
LIBELLES_TENSION = {"vert": "Normale", "jaune": "Tendue", "rouge": "Forte"}

# Styles des blocs dessinés à la main (cartes, pastilles). Les couleurs sont écrites
# en clair pour rester lisibles même si l'ordinateur est en mode sombre.
CSS = """
<style>
:root {
  --encre: #13203A; --doux: #5B6780; --trait: #DDE3EC; --surface: #FFFFFF;
  --bleu: #2453D4; --bleu-pale: #E8EEFC; --vert: #1E9E5A; --vert-pale: #E4F5EC;
  --rouge: #D9483B; --rouge-pale: #FBE9E7; --ambre: #9A6A12; --ambre-pale: #FBF1DD;
}
.block-container { padding-top: 4.2rem; max-width: 1240px; }
.entete-sous-titre { color: var(--doux); font-size: 1.02rem; margin: -.6rem 0 1.2rem; }
.entete-surtitre { font: 600 .78rem/1 "Public Sans", sans-serif; letter-spacing: .08em;
  text-transform: uppercase; color: var(--bleu); margin-bottom: .35rem; }
.pastille { display: inline-flex; align-items: center; gap: .4rem; padding: .25rem .65rem;
  border-radius: 999px; font-size: .82rem; font-weight: 600; white-space: nowrap; }
.pastille.neutre { background: #EEF1F6; color: var(--doux); }
.pastille.vert { background: var(--vert-pale); color: var(--vert); }
.pastille.jaune { background: var(--ambre-pale); color: var(--ambre); }
.pastille.rouge { background: var(--rouge-pale); color: var(--rouge); }
.point { width: .55rem; height: .55rem; border-radius: 50%; background: currentColor; }
.grille-indic { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 1rem; margin: .4rem 0 1.4rem; }
.indic { background: var(--surface); border: 1px solid var(--trait); border-radius: 14px;
  padding: 1rem 1.15rem; color: var(--encre); }
.indic-titre { font-size: .8rem; color: var(--doux); font-weight: 600; margin-bottom: .45rem; }
.indic-valeur { font: 800 1.7rem/1.1 "Manrope", sans-serif; font-variant-numeric: tabular-nums; }
.indic-valeur small { font-size: 1rem; font-weight: 600; color: var(--doux); }
.indic-note { font-size: .78rem; color: var(--doux); margin-top: .5rem; }
.jauge { height: 6px; border-radius: 99px; background: #EEF1F6; margin-top: .6rem; overflow: hidden; }
.jauge > span { display: block; height: 100%; background: var(--vert); border-radius: 99px; }
.grille-top { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: .8rem; }
.top { background: var(--surface); border: 1px solid var(--trait); border-radius: 14px;
  padding: .9rem 1rem; color: var(--encre); display: flex; flex-direction: column; gap: .35rem; }
.top-haut { display: flex; align-items: center; justify-content: space-between; }
.rang { width: 1.7rem; height: 1.7rem; border-radius: 50%; background: var(--bleu); color: #fff;
  display: grid; place-items: center; font: 700 .85rem/1 "Manrope", sans-serif; }
.prix { font: 800 1.45rem/1 "Manrope", sans-serif; font-variant-numeric: tabular-nums; }
.prix small { font-size: .75rem; font-weight: 600; color: var(--doux); }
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
  h1 { font-size: 1.9rem !important; }
  [data-testid="stButtonGroup"] > div { flex-wrap: wrap; }
  .grille-top { grid-auto-flow: column; grid-template-columns: none; grid-auto-columns: 78%;
    overflow-x: auto; scroll-snap-type: x mandatory; padding-bottom: .4rem; }
  .top { scroll-snap-align: start; }
  .grille-indic { grid-template-columns: 1fr 1fr; gap: .6rem; }
  .grille-indic .indic:first-child { grid-column: 1 / -1; }
  .indic { padding: .8rem .9rem; }
}
.pied { margin-top: 2.5rem; padding-top: 1rem; border-top: 1px solid var(--trait);
  font-size: .78rem; color: var(--doux); }
</style>
"""


def en_euros(prix: float) -> str:
    """2.317 -> « 2,32 € »."""
    return f"{prix:.2f} €".replace(".", ",")


def anciennete(jours: int) -> str:
    """Nombre de jours -> texte court : « aujourd'hui », « il y a 3 j »."""
    return "aujourd'hui" if jours == 0 else f"il y a {jours} j"


def pastille(texte: str, couleur: str = "neutre", point: bool = False) -> str:
    """Petite étiquette arrondie (HTML)."""
    rond = '<span class="point"></span>' if point else ""
    return f'<span class="pastille {couleur}">{rond}{escape(texte)}</span>'


def etat_ouverture(horaires: str, automate: bool) -> tuple[str, str] | None:
    """Dit si la station est ouverte maintenant (heure de Paris), à partir du texte
    d'horaires de stations.py (« Lun 07:00-20:00; Mar ... »). Renvoie (texte, couleur)
    ou None si on ne sait pas."""
    if horaires.startswith("24/24") or (automate and horaires == "Non renseigné"):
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
        return None if horaires == "Non renseigné" else ("Fermé aujourd'hui", "rouge")
    return "Fermé en ce moment", "rouge"


def horaires_en_lignes(horaires: str) -> str:
    """Horaires regroupés par la fonction de Mathieu, une ligne par groupe de jours (HTML)."""
    texte = formater_horaires(horaires)
    if texte in ("Non renseigné", "") or texte.startswith("24/24"):
        return f'<div class="horaires"><div><span>Horaires</span><span>{escape(texte)}</span></div></div>'
    lignes = "".join(
        f"<div><span>{escape(groupe.split(' ', 1)[0])}</span><span>{escape(groupe.split(' ', 1)[1])}</span></div>"
        if " " in groupe and not groupe.startswith("Tous") else
        f"<div><span>Tous les jours</span><span>{escape(groupe.removeprefix('Tous les jours '))}</span></div>"
        for groupe in texte.split("; ")
    )
    # stations.py n'écrit pas les jours de fermeture : on les ajoute pour ne pas laisser de trou.
    jours_ouverts = {morceau.split(" ", 1)[0] for morceau in horaires.split("; ")}
    fermes = [jour for jour in JOURS if jour not in jours_ouverts]
    if fermes:
        lignes += f"<div><span>{', '.join(fermes)}</span><span>Fermé</span></div>"
    return f'<div class="horaires">{lignes}</div>'


def afficher_fiche(s) -> None:
    """Encart de la station choisie (sur la carte ou dans la liste) : prix, ouverture,
    horaires, boutons Itinéraire et Fiche."""
    with st.container(border=True):
        rang = f'<span class="rang">{s["rang"]}</span>' if s["rang"] else ""
        etat = etat_ouverture(s["horaires"], bool(s["automate_24_24"]))
        st.html(
            f'<div class="fiche-titre">{rang}<span>{escape(s["adresse"])}</span></div>'
            f'<div class="fiche-sous">{escape(s["ville"])} · {escape(s["prix_texte"])}</div>'
            + '<div class="legende" style="margin-top:0">'
            + (pastille(etat[0], etat[1], point=True) if etat else pastille("Ouverture non renseignée"))
            + ("" if s["disponible"] else pastille("Carburant en rupture", "rouge", point=True))
            + "</div>" + horaires_en_lignes(s["horaires"])
        )
        if s["lien_itineraire"]:
            b1, b2 = st.columns(2)
            b1.link_button("Itinéraire", s["lien_itineraire"], type="primary", icon="🚗", width="stretch")
            b2.link_button("Fiche de la station", s["lien_station"], width="stretch")


# --- Page ---------------------------------------------------------------------

st.set_page_config(page_title="Info Carburant", page_icon="⛽", layout="wide")
st.html(CSS)

st.title("Info Carburant")
st.html('<div class="entete-sous-titre">Prix et disponibilité des stations près de chez vous, en direct</div>')

col_carburant, col_ville = st.columns([3, 2], gap="large", vertical_alignment="bottom")
carburant = col_carburant.segmented_control(
    "Carburant", CARBURANTS, default="Gazole", selection_mode="single",
) or "Gazole"
texte = col_ville.text_input("Ville ou code postal", "Bastia", placeholder="Ex. : Bastia, 20200")

commune = communes.chercher_commune(texte) if texte.strip() else None
if commune is None:
    st.html(f'<div class="encadre bleu">Aucune commune trouvée pour « {escape(texte)} ». '
            "Vérifiez l'orthographe ou essayez un code postal à 5 chiffres.</div>")
    st.stop()

try:
    toutes = stations.charger_stations(commune["codes_postaux"])
    maj = stations.derniere_mise_a_jour()
except RuntimeError:
    st.html('<div class="encadre bleu">Les données officielles ne répondent pas pour le moment. '
            "Réessayez dans quelques minutes.</div>")
    st.stop()

disponibles = correspondance.filtrer(toutes, carburant)
t = tension.calculer_tension(toutes, carburant)

st.html(
    '<div class="legende">'
    + pastille(f"{commune['nom']} · {', '.join(commune['codes_postaux'])}")
    + pastille(f"Données officielles du {maj:%d/%m} à {maj:%H:%M}", point=True)
    + "</div>"
)

if t["nb_total"] == 0:
    st.html(f'<div class="encadre bleu">Aucune station de {escape(commune["nom"])} '
            f"ne vend de {escape(carburant)}.</div>")
    st.stop()

# --- Deux indicateurs -----------------------------------------------------------

part = t["nb_disponibles"] / t["nb_total"]
note_fiable = "" if t.get("fiable", True) else '<div class="indic-note">Peu de stations : à nuancer.</div>'

st.html(f"""
<div class="grille-indic">
  <div class="indic">
    <div class="indic-titre">Stations où le {escape(carburant)} est disponible</div>
    <div class="indic-valeur">{t['nb_disponibles']} <small>sur {t['nb_total']}</small></div>
    <div class="jauge"><span style="width:{part:.0%}"></span></div>
  </div>
  <div class="indic">
    <div class="indic-titre">Tension dans la ville, maintenant</div>
    <div>{pastille(LIBELLES_TENSION.get(t['couleur'], t['couleur']), t['couleur'], point=True)}</div>
    <div class="indic-note">{round(t['taux_rupture'] * 100)} % des stations en rupture.</div>
    {note_fiable}
  </div>
</div>
""")

# --- Les 5 moins chères (prix récents seulement) --------------------------------

recents = disponibles[disponibles["anciennete_prix_jours"] <= PRIX_RECENT_JOURS]
top = recents.head(NB_TOP)
rang_top = {id_station: rang for rang, id_station in enumerate(top["id"], start=1)}

if not disponibles.empty:
    st.subheader(f"Les {len(top)} moins chères" if len(top) else "Les moins chères")
    if top.empty:
        st.html(f'<div class="encadre ambre">Aucun prix mis à jour depuis moins de '
                f"{PRIX_RECENT_JOURS} jours : consultez la liste complète.</div>")
    cartes_html = "".join(
        f"""<div class="top">
              <div class="top-haut"><span class="rang">{rang}</span>{pastille(anciennete(s.anciennete_prix_jours))}</div>
              <div class="prix">{en_euros(s.prix)} <small>/ litre</small></div>
              <div class="adresse">{escape(s.adresse)}</div>
              <div class="ville">{escape(s.ville)}</div>
              <div class="liens"><a href="{s.lien_itineraire}" target="_blank">Itinéraire →</a>
                <a href="{s.lien_station}" target="_blank">Fiche</a></div>
            </div>"""
        for rang, s in enumerate(top.itertuples(), start=1)
    )
    st.html(f'<div class="grille-top">{cartes_html}</div>')

    # Stations écartées alors qu'elles affichent un prix plus bas : on dit pourquoi.
    seuil = recents["prix"].iloc[0] if not recents.empty else float("inf")
    ecartees = disponibles[(disponibles["anciennete_prix_jours"] > PRIX_RECENT_JOURS)
                           & (disponibles["prix"] < seuil)]
    if len(ecartees):
        details = ", ".join(f"{escape(s.adresse)} ({en_euros(s.prix)}, prix vieux de {s.anciennete_prix_jours} j)"
                            for s in ecartees.itertuples())
        st.html(f'<div class="encadre ambre"><b>Prix plus bas mais anciens, non retenus :</b> {details}. '
                "La station a pu changer de prix ou être en rupture depuis.</div>")

# --- Carte à gauche, liste à droite ---------------------------------------------

carte = toutes[toutes["carburant"] == carburant].copy()
carte["rang"] = carte["id"].map(rang_top).fillna(0).astype(int)
carte["couleur"] = [BLEU if rang else (VERT if dispo else ROUGE)
                    for rang, dispo in zip(carte["rang"], carte["disponible"])]
carte["prix_texte"] = carte["prix"].map(lambda p: "en rupture" if p != p else en_euros(p) + "/L")
carte["etiquette"] = [str(rang) if rang else "" for rang in carte["rang"]]
carte = carte.merge(disponibles[["id", "lien_itineraire", "lien_station"]], on="id", how="left")
carte = carte.fillna({"lien_itineraire": "", "lien_station": ""}).reset_index(drop=True)

st.write("")
gauche, droite = st.columns([3, 2], gap="large")

with gauche:
    # Pas de titre au-dessus de la carte : son haut s'aligne sur celui de la fiche à droite.
    # Tailles en pixels pour que les points ne grossissent pas au zoom. Les guillemets
    # doublés sont voulus : pydeck prend tout texte simple pour un nom de colonne.
    calques = [
        pdk.Layer("ScatterplotLayer", data=carte[carte["rang"] == 0], id="stations",
                  get_position=["lon", "lat"], get_fill_color="couleur",
                  radius_units='"pixels"', get_radius=7, stroked=True,
                  get_line_color=[255, 255, 255], line_width_min_pixels=1.5, pickable=True),
        pdk.Layer("ScatterplotLayer", data=carte[carte["rang"] > 0], id="top",
                  get_position=["lon", "lat"], get_fill_color="couleur",
                  radius_units='"pixels"', get_radius=12, stroked=True,
                  get_line_color=[255, 255, 255], line_width_min_pixels=2, pickable=True),
        pdk.Layer("TextLayer", data=carte[carte["rang"] > 0], id="numeros",
                  get_position=["lon", "lat"], get_text="etiquette",
                  get_size=14, get_color=[255, 255, 255], font_weight='"bold"'),
    ]
    evenement = st.pydeck_chart(
        pdk.Deck(
            layers=calques,
            initial_view_state=pdk.ViewState(latitude=commune["lat"], longitude=commune["lon"], zoom=12),
            map_provider="carto", map_style=pdk.map_styles.CARTO_LIGHT,
            tooltip={"text": "{adresse}\n{ville}\n{prix_texte}"},
        ),
        on_select="rerun", selection_mode="single-object", key="carte", height=480,
    )
    st.html('<div class="legende">'
            + pastille("1 à 5 : les moins chères", "neutre")
            + pastille("Disponible", "vert", point=True)
            + pastille("En rupture", "rouge", point=True)
            + "</div>")

with droite:
    panneau = st.container()  # la fiche s'affiche ici, au-dessus du tableau

    st.subheader(f"{len(disponibles)} stations disponibles")
    liste = disponibles.reset_index(drop=True)
    liste["mise_a_jour"] = [("🕓 " if j > PRIX_RECENT_JOURS else "") + anciennete(j)
                            for j in liste["anciennete_prix_jours"]]
    evenement_liste = st.dataframe(
        liste[["prix", "mise_a_jour", "adresse", "ville"]],
        column_config={
            "prix": st.column_config.NumberColumn("Prix", format="%.3f €"),
            "mise_a_jour": "Mis à jour",
            "adresse": "Adresse",
            "ville": "Commune",
        },
        hide_index=True, height=400, width="stretch",
        on_select="rerun", selection_mode="single-row", key="liste",
    )
    st.caption("Cochez une ligne pour afficher la station.")

    # Station choisie : le dernier clic, sur la carte ou dans le tableau. On compare avec
    # les clics de l'affichage précédent (st.session_state garde ces valeurs).
    objets = evenement.selection.get("objects", {})
    clic_carte = (objets.get("top") or objets.get("stations") or [{}])[0].get("id")
    lignes = evenement_liste.selection.get("rows", [])
    clic_liste = liste.loc[lignes[0], "id"] if lignes else None
    precedents = st.session_state.get("derniers_clics", (None, None))
    if clic_carte and clic_carte != precedents[0]:
        choix = clic_carte
    elif clic_liste and clic_liste != precedents[1]:
        choix = clic_liste
    else:
        choix = st.session_state.get("station_choisie")
    st.session_state["derniers_clics"] = (clic_carte, clic_liste)
    if choix not in set(carte["id"]):  # autre ville ou autre carburant
        choix = None
    st.session_state["station_choisie"] = choix

    with panneau:
        if choix:
            afficher_fiche(carte[carte["id"] == choix].iloc[0])
        else:
            st.html('<div class="encadre bleu" style="margin-top:0">Touchez un point de la carte '
                    "ou cochez une ligne du tableau pour voir la station, ses horaires et l'itinéraire.</div>")

st.html('<div class="pied">Source : flux officiel des prix des carburants (data.economie.gouv.fr), '
        "mis à jour toutes les 10 minutes. Les prix et les ruptures sont déclarés par les stations ; "
        "🕓 signale un prix qui n'a pas été mis à jour depuis plus de 7 jours.</div>")
