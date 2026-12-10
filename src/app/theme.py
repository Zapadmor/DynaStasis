from __future__ import annotations

import re
import tomllib
from pathlib import Path

from src.styles import PALETTE, POLICE, TRANSPARENT, habillage, variante

_THEMES_DIR = Path(__file__).resolve().parents[2] / ".streamlit" / "themes"
_CONFIG_FILE = Path(__file__).resolve().parents[2] / ".streamlit" / "config.toml"

_COLOR_FIELDS = ["primaryColor", "backgroundColor", "secondaryBackgroundColor", "textColor"]

_MANUSCRIT = {"light": "manuscrit_clair", "dark": "manuscrit_sombre"}

_FALLBACK = {
    "primaryColor": "#5a3214",
    "backgroundColor": "#f1e6cc",
    "secondaryBackgroundColor": "#e8dbbb",
    "textColor": "#3a1f0d",
}


def _section() -> str:
    """Section de config.toml affichée dans cette session : « light » ou « dark »."""
    return "dark" if variante() == "sombre" else "light"


def _load() -> dict[str, str]:
    try:
        raw = tomllib.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
        return {**_FALLBACK, **raw["theme"][_section()]}
    except Exception:
        return _FALLBACK


def _load_by_name(name: str) -> dict[str, str]:
    try:
        toml_path = _THEMES_DIR / f"{name}.toml"
        raw = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        return raw.get("theme", _FALLBACK)
    except Exception:
        return _FALLBACK


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _luminance(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)
    vals = []
    for c in (r, g, b):
        s = c / 255.0
        vals.append(s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def variables_css() -> str:
    """Couleurs des deux variantes pour custom.css ; le navigateur choisit selon `color-scheme`."""
    raw = tomllib.loads(_CONFIG_FILE.read_text(encoding="utf-8"))["theme"]
    noms = {
        "--encre": "textColor",
        "--accent": "primaryColor",
        "--feuille": "backgroundColor",
        "--filet": "borderColor",
    }
    corps = "".join(
        f"{nom}:light-dark({raw['light'][champ]},{raw['dark'][champ]});"
        for nom, champ in noms.items()
    )
    return f":root{{{corps}}}"


# ── Public accessors ──────────────────────────────────────────────────────────


def primary() -> str:
    return _load().get("primaryColor", _FALLBACK["primaryColor"])


def bg() -> str:
    return _load().get("backgroundColor", _FALLBACK["backgroundColor"])


def secondary_bg() -> str:
    return _load().get("secondaryBackgroundColor", _FALLBACK["secondaryBackgroundColor"])


def text() -> str:
    if habillage() == "ops":
        return PALETTE["encre"]
    return _load().get("textColor", _FALLBACK["textColor"])


def is_dark() -> bool:
    return _luminance(bg()) < 0.18


def contrast_text(hex_color: str) -> str:
    """Return '#ffffff' or a dark color depending on the background luminance."""
    try:
        lum = _luminance(hex_color)
    except Exception:
        return "#ffffff"
    return "#ffffff" if lum < 0.35 else "#1a1a1a"


def plotly_layout() -> dict:
    return {
        "paper_bgcolor": TRANSPARENT,  # le papier de la page reste visible
        "plot_bgcolor": TRANSPARENT,
        "font": {"color": text(), "family": POLICE},
        "margin": {"t": 30, "b": 30, "l": 10, "r": 10},
    }


def _hex_with_alpha(hex_color: str, alpha: float) -> str:
    """Convert a hex color + alpha [0-1] to an rgba() string Plotly accepts."""
    r, g, b = _hex_to_rgb(hex_color)
    return f"rgba({r},{g},{b},{alpha})"


def axis_style(show_grid: bool = True) -> dict:
    text_color = text()
    style: dict = {
        "tickfont": {"color": text_color, "size": 14},
        "title_font": {"color": text_color},
        "linecolor": _hex_with_alpha(text_color, 0.27),  # ~44/255
        "showgrid": show_grid,
    }
    if show_grid:
        style["gridcolor"] = _hex_with_alpha(text_color, 0.13)  # ~22/255
    return style


# ── Theme management ──────────────────────────────────────────────────────────


def list_themes() -> list[str]:
    return sorted(p.stem for p in _THEMES_DIR.glob("*.toml"))


def current_theme_name() -> str:
    """Thème dont les couleurs sont celles de la variante affichée."""
    actuel = _load()
    for name in list_themes():
        if all(_load_by_name(name).get(f) == actuel[f] for f in _COLOR_FIELDS):
            return name
    return "personnalisé"


def _rewrite_config_colors(section: str, colors: dict[str, str]) -> None:
    """Réécrit les couleurs de [theme.<section>] et de sa barre latérale, sans toucher au reste."""
    lignes, courante = [], ""
    for ligne in _CONFIG_FILE.read_text(encoding="utf-8").splitlines(keepends=True):
        if ligne.startswith("["):
            courante = ligne.strip()
        if courante in (f"[theme.{section}]", f"[theme.{section}.sidebar]"):
            for field, couleur in colors.items():
                ligne = re.sub(rf'^({field}\s*=\s*)"[^"]*"', rf'\1"{couleur}"', ligne)
        lignes.append(ligne)
    _CONFIG_FILE.write_text("".join(lignes), encoding="utf-8")


def apply_theme(name: str) -> str:
    """Applique un thème à la variante qui lui correspond ; renvoie « light » ou « dark »."""
    raw = tomllib.loads((_THEMES_DIR / f"{name}.toml").read_text(encoding="utf-8"))
    colors = {k: v for k, v in raw["theme"].items() if k in _COLOR_FIELDS}
    section = "dark" if _luminance(colors["backgroundColor"]) < 0.18 else "light"
    _rewrite_config_colors(section, colors)
    return section


def create_theme(name: str, colors: dict[str, str]) -> str:
    safe_name = re.sub(r"[^a-z0-9_-]", "_", name.lower().strip())
    if not safe_name:
        raise ValueError("Nom de thème invalide.")
    toml_path = _THEMES_DIR / f"{safe_name}.toml"
    lines = ["[theme]\n"]
    for field in _COLOR_FIELDS:
        val = colors.get(field, "#000000")
        lines.append(f'{field:<28} = "{val}"\n')
    toml_path.write_text("".join(lines), encoding="utf-8")
    return safe_name


def delete_theme(name: str) -> None:
    """Supprime un thème ; s'il est affiché, la variante revient à « Manuscrit »."""
    if name in _MANUSCRIT.values():
        raise ValueError("Les thèmes « Manuscrit » servent de repli et ne se suppriment pas.")
    actif = current_theme_name() == name
    (_THEMES_DIR / f"{name}.toml").unlink(missing_ok=True)
    if actif:
        apply_theme(_MANUSCRIT[_section()])


def color_swatches_html(colors: dict[str, str]) -> str:
    labels = {
        "primaryColor": "Primaire",
        "backgroundColor": "Fond",
        "secondaryBackgroundColor": "Fond sec.",
        "textColor": "Texte",
    }
    parts = []
    for field in _COLOR_FIELDS:
        c = colors.get(field, "#888")
        label = labels.get(field, field)
        parts.append(
            f'<span title="{label}: {c}" style="display:inline-block;width:30px;height:30px;'
            f"background:{c};margin-right:6px;"
            f'border:1px solid rgba(128,128,128,.35);vertical-align:middle;"></span>'
        )
    return "".join(parts)
