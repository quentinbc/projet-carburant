"""Lance la maquette avec son thème graphique, sans toucher à la configuration du projet.

Lancement, depuis le dossier du projet :
    uv run python tests_assemblage/lancer_maquette.py

Pourquoi un lanceur : le thème d'une app Streamlit se règle d'habitude dans
.streamlit/config.toml, mais ce fichier changerait aussi l'app de l'équipe
(app.py). Ici, le thème est passé en options de ligne de commande, pour la
maquette seulement.
"""

import subprocess
import sys
from pathlib import Path

MAQUETTE = Path(__file__).resolve().parent / "maquette_carte.py"

# Palette et typographie de la maquette (voir aussi le CSS en tête de maquette_carte.py).
THEME = {
    "theme.base": "light",
    "theme.primaryColor": "#2453D4",            # bleu profond : actions, 5 moins chères
    "theme.backgroundColor": "#F4F6FA",         # fond gris-bleu très clair
    "theme.secondaryBackgroundColor": "#EAEFF6",  # champs de saisie
    "theme.textColor": "#13203A",               # encre bleu nuit, plus douce que le noir
    "theme.linkColor": "#2453D4",
    "theme.borderColor": "#DDE3EC",
    "theme.baseRadius": "12px",
    "theme.font": "Public Sans:https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;500;600;700&display=swap",
    "theme.headingFont": "Manrope:https://fonts.googleapis.com/css2?family=Manrope:wght@600;700;800&display=swap",
    "browser.gatherUsageStats": "false",
}

options = [f"--{cle}={valeur}" for cle, valeur in THEME.items()]
sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(MAQUETTE), *options, *sys.argv[1:]]))
