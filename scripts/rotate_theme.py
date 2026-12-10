#!/usr/bin/env python3
"""Rotation du thème Streamlit (à lancer par cron).

Les thèmes vivent dans .streamlit/themes/<nom>.toml et ne définissent que quatre couleurs.
Tirage aléatoire ; le thème remplace la variante claire ou sombre, selon sa luminosité.
"""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.app import theme


def main() -> None:
    themes = [t for t in theme.list_themes() if t != theme.current_theme_name()]
    if not themes:
        raise SystemExit("[rotate_theme] aucun autre thème disponible")
    choisi = random.choice(themes)
    print(f"[rotate_theme] {choisi} appliqué à la variante {theme.apply_theme(choisi)}")


if __name__ == "__main__":
    main()
