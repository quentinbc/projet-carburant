# Étude de la prévision de pénurie (retirée de l'application)

La prévision à 48 heures a été testée, puis retirée de l'application le 13 octobre 2026 : 82 % de ses alertes étaient fausses. L'étude complète est dans `docs/Etude_prediction_penurie.pdf`. Ce dossier garde le code et le modèle entraîné, pour mémoire et pour la présentation.

| Fichier | Rôle |
| --- | --- |
| `entrainer_modele.py` | Lit les archives officielles de 2010 à 2025, construit le tableau département × jour, compare des règles simples, une régression logistique et une forêt aléatoire, puis enregistre le modèle. |
| `modele.py` | La prévision en direct (`predire_risque`), telle qu'elle tournait dans l'application avant son retrait. |
| `models/modele_risque.joblib` | Le modèle entraîné le 08/10/2026. |

## Relancer l'étude

scikit-learn et joblib ne font plus partie des bibliothèques de l'application. On les ajoute seulement le temps de la commande. Depuis le dossier du projet :

```bash
uv run --with scikit-learn --with joblib python etude_prediction/modele.py             # démonstration en direct
uv run --with scikit-learn --with joblib python etude_prediction/entrainer_modele.py   # tout l'entraînement
```

L'entraînement télécharge d'abord les archives (environ 350 Mo) dans `etude_prediction/data/archives/`, ignoré par Git. Il dure ensuite environ 15 minutes.
