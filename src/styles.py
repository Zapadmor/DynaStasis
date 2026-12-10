"""DynaStasie — source unique de vérité pour les couleurs.

Lit src/styles.toml. Ne définir aucune valeur hex ou rgba ici : éditer uniquement styles.toml.

Les teintes dépendent de la variante affichée (claire ou sombre), propre à chaque session :
les lire au moment du rendu (`PALETTE["ocre"]`), jamais dans une constante de module.
"""

from __future__ import annotations

import sys
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path

from src.core import user_config

_CFG_PATH = Path(__file__).parent / "styles.toml"
with open(_CFG_PATH, "rb") as _f:
    _cfg = tomllib.load(_f)


def variante() -> str:
    """« clair » ou « sombre », selon le thème de la session ; « clair » hors Streamlit."""
    st = sys.modules.get("streamlit")  # la CLI n'importe pas Streamlit
    if st is None:
        return "clair"
    return "sombre" if st.context.theme.type == "dark" else "clair"


def habillage() -> str:
    """« manuscrit » ou « ops » : choix fait dans « Réglages », gardé dans un cookie du navigateur."""
    st = sys.modules.get("streamlit")
    if st is None:
        return "manuscrit"
    choix = st.session_state.get("habillage") or st.context.cookies.get("habillage")
    return "ops" if choix == "ops" else "manuscrit"


def _en_ops(variante_: str) -> dict:
    """Les teintes d'une variante, chaque pigment remplacé par son équivalent « Ops »."""

    def rvb(h: str) -> str:
        return ",".join(str(int(h[i : i + 2], 16)) for i in (1, 3, 5))

    def traduire(couleur: str) -> str:
        for avant, apres in _cfg["ops"][variante_].items():
            couleur = couleur.replace(avant, apres).replace(f"({rvb(avant)},", f"({rvb(apres)},")
        return couleur

    return {
        section: {cle: traduire(c) for cle, c in teintes.items()}
        for section, teintes in _cfg[variante_].items()
    }


_TEINTES = {
    "manuscrit": {v: _cfg[v] for v in ("clair", "sombre")},
    "ops": {v: _en_ops(v) for v in ("clair", "sombre")},
}


class _Teintes(Mapping[str, str]):
    """Section de styles.toml, résolue à chaque lecture dans la variante affichée."""

    def __init__(self, section: str) -> None:
        self._section = section

    def __getitem__(self, cle: str) -> str:
        return _TEINTES[habillage()][variante()][self._section][cle]

    def __iter__(self) -> Iterator[str]:
        return iter(_cfg["clair"][self._section])

    def __len__(self) -> int:
        return len(_cfg["clair"][self._section])


TRANSPARENT = "rgba(0,0,0,0)"
POLICE = "Fell, Georgia, serif"

# Couleurs des modes : définies par mode dans config/user.toml
MODE_COLORS: dict[str, str] = {
    code: m.couleur for code, m in user_config.modes().items() if m.couleur
}
PALETTE = _Teintes("palette")
RANK_COLORS = _Teintes("rank")
VIGUEUR_COLORS = _Teintes("vigueur")
SANKEY_NODE_COLORS = _Teintes("sankey_nodes")
SANKEY_LINK_ALPHA = _Teintes("sankey_links")
TREEMAP_COLORS = _Teintes("treemap")
CHART_COLORS = _Teintes("chart")
HTML: dict[str, str] = _cfg["html"]
