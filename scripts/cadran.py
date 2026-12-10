#!/usr/bin/env python3
"""Cadran de bureau : le dessin de DynaStasie dans une petite fenêtre ronde, toujours au premier plan.

    python3 scripts/cadran.py               # ouvre le cadran (une seule instance)
    python3 scripts/cadran.py --installer   # « Détacher » dans l'application et entrée dans les menus
    python3 scripts/cadran.py --desinstaller

Clic : déployer. Glisser : déplacer. Clic droit : menu. Les données passent par l'API locale (port 8000,
`DYNASTASIS_API_TOKEN`). Utilise le Python du système : GTK 3 et WebKit2GTK 4.1
(Ubuntu : python3-gi gir1.2-webkit2-4.1).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from src.config import get_secret  # noqa: E402

COTE, RAYON, PETIT, MARGE = 330, 164, 60, 14  # fenêtre, cadran déployé, médaillon, bord d'écran
DECALAGE = COTE // 2 - PETIT  # centre du médaillon par rapport à celui de la fenêtre (105 px)
ETAT = Path.home() / ".config" / "dynastasie" / "cadran.json"
LANCEUR = Path.home() / ".local" / "share" / "applications" / "dynastasie-cadran.desktop"
PAGES = {  # clé du pilier -> adresse de la page dans l'application
    "VIGUEUR": "vigueur",
    "FORGE": "forge",
    "RESONNANCE": "resonance",
    "SYSTEME": "systeme",
    "LOGOS": "logos",
}


def ancre(centre: tuple[float, float], zone: tuple[int, int, int, int]) -> tuple[int, int]:
    """Coin de la fenêtre où se range le médaillon : le plus proche du bord de l'écran."""
    x, y, w, h = zone
    return (1 if centre[0] >= x + w / 2 else -1, 1 if centre[1] >= y + h / 2 else -1)


def placer(
    centre: tuple[float, float], zone: tuple[int, int, int, int]
) -> tuple[int, int, tuple[int, int]]:
    """Position de la fenêtre pour un médaillon centré en `centre`, gardée dans l'écran."""
    x, y, w, h = zone
    a = ancre(centre, zone)
    gx = centre[0] - a[0] * DECALAGE - COTE / 2
    gy = centre[1] - a[1] * DECALAGE - COTE / 2
    gx = max(x + MARGE, min(x + w - COTE - MARGE, gx))
    gy = max(y + MARGE, min(y + h - COTE - MARGE, gy))
    return round(gx), round(gy), a


def installer(api: str, application: str) -> None:
    LANCEUR.parent.mkdir(parents=True, exist_ok=True)
    script = str(Path(__file__).resolve())
    # Pas de %u : l'adresse ouverte par une page web n'est jamais transmise au programme
    LANCEUR.write_text(
        "[Desktop Entry]\nType=Application\nName=DynaStasie, cadran\n"
        f'Exec=/usr/bin/python3 "{script}" --api {api} --app {application}\nIcon={RACINE}/src/api/static/icon-192.png\n'
        "Categories=Utility;\nMimeType=x-scheme-handler/dynastasie;\n",
        encoding="utf-8",
    )
    subprocess.run(["xdg-mime", "default", LANCEUR.name, "x-scheme-handler/dynastasie"], check=True)
    subprocess.run(["update-desktop-database", str(LANCEUR.parent)], check=False)
    print(f"Cadran installé : {LANCEUR}")


def lancer(api: str, application: str, jeton: str) -> int:
    # Sous Wayland, une fenêtre ne choisit ni sa position ni le premier plan : on passe par XWayland
    os.environ["GDK_BACKEND"] = "x11"
    import cairo
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2

    adresse = urlsplit(api)  # les filtres de WebKit ignorent le port
    origine = f"{adresse.scheme}://{adresse.hostname}"

    class Cadran(Gtk.Application):
        def __init__(self) -> None:
            super().__init__(application_id="fr.dynastasie.Cadran")
            self.fenetre = None
            self.ouvert = False
            self.appui = None

        def do_activate(self) -> None:
            if self.fenetre:
                self.fenetre.present()
                return
            f = self.fenetre = Gtk.ApplicationWindow(application=self, title="DynaStasie, cadran")
            f.set_default_size(COTE, COTE)
            f.set_resizable(False)
            f.set_decorated(False)
            f.set_keep_above(True)
            f.set_skip_taskbar_hint(True)
            f.set_skip_pager_hint(True)
            f.set_type_hint(Gdk.WindowTypeHint.UTILITY)
            f.set_accept_focus(True)
            f.set_focus_on_map(False)
            f.stick()
            f.set_app_paintable(True)
            visuel = f.get_screen().get_rgba_visual()
            if visuel:
                f.set_visual(visuel)

            centre = self.lire_centre()
            x, y, self.ancre = placer(centre, self.zone(centre))
            f.move(x, y)

            contenu = WebKit2.UserContentManager()
            contenu.register_script_message_handler("cadran")
            contenu.connect("script-message-received::cadran", self.message)
            amorce = {
                "jeton": jeton,
                "x": self.ancre[0],
                "y": self.ancre[1],
            }
            contenu.add_script(
                WebKit2.UserScript.new(
                    f"window.CADRAN = {json.dumps(amorce)}",
                    WebKit2.UserContentInjectedFrames.TOP_FRAME,
                    WebKit2.UserScriptInjectionTime.START,
                    [f"{origine}/*"],
                    None,
                )
            )
            v = self.vue = WebKit2.WebView.new_with_user_content_manager(contenu)
            v.set_size_request(COTE, COTE)
            v.set_background_color(Gdk.RGBA(0, 0, 0, 0))
            v.connect("decide-policy", self.filtrer)
            v.connect("load-failed", self.reessayer)
            v.connect("context-menu", lambda *_: True)
            v.connect("button-press-event", self.appuyer)
            v.connect("motion-notify-event", self.glisser)
            v.connect("button-release-event", self.relacher)
            v.connect("leave-notify-event", self.survoler, False)
            v.connect("enter-notify-event", self.survoler, True)
            f.connect("configure-event", self.deplacee)
            f.add(v)
            f.show_all()
            self.decouper()
            v.load_uri(f"{api}/cadran.html")

        # ── Écran ────────────────────────────────────────────────────────────
        def zone(self, centre) -> tuple[int, int, int, int]:
            ecran = Gdk.Display.get_default().get_monitor_at_point(*map(round, centre))
            z = ecran.get_workarea()
            return z.x, z.y, z.width, z.height

        def lire_etat(self) -> dict:
            try:
                etat = json.loads(ETAT.read_text(encoding="utf-8"))
                return etat if isinstance(etat, dict) else {}
            except (OSError, ValueError):
                return {}

        def retenir(self, **valeurs) -> None:
            ETAT.parent.mkdir(parents=True, exist_ok=True)
            ETAT.write_text(json.dumps({**self.lire_etat(), **valeurs}), encoding="utf-8")

        def lire_centre(self) -> tuple[float, float]:
            try:
                x, y = self.lire_etat()["centre"]
                return float(x), float(y)
            except (ValueError, KeyError, TypeError):
                affichage = Gdk.Display.get_default()
                z = (affichage.get_primary_monitor() or affichage.get_monitor(0)).get_workarea()
                return z.x + z.width, z.y + z.height  # en bas à droite

        def decouper(self) -> None:
            """Seul le disque reçoit la souris : autour, les clics vont aux fenêtres du dessous."""
            r = RAYON if self.ouvert else PETIT
            cx, cy = (COTE / 2 + (0 if self.ouvert else a * DECALAGE) for a in self.ancre)
            region = cairo.Region()
            for ligne in range(math.floor(cy - r), math.ceil(cy + r)):
                demi = math.sqrt(max(0, r * r - (ligne + 0.5 - cy) ** 2))
                region.union(cairo.RectangleInt(round(cx - demi), ligne, round(2 * demi), 1))
            self.fenetre.input_shape_combine_region(region)

        # ── Souris ───────────────────────────────────────────────────────────
        def appuyer(self, _vue, e) -> bool:
            if e.button == 3:
                self.menu(e)
                return True
            self.appui = (e.x_root, e.y_root) if e.button == 1 else None
            return False

        def relacher(self, *_) -> bool:
            self.appui = None
            return False

        def survoler(self, _vue, e, dedans: bool) -> bool:
            """La page ne voit pas toujours la souris quitter une fenêtre découpée : on le lui dit."""
            if e.mode == Gdk.CrossingMode.NORMAL:
                self.js(f"window.survoler?.({json.dumps(dedans)})")
            return False

        def glisser(self, _vue, e) -> bool:
            if self.appui and math.dist(self.appui, (e.x_root, e.y_root)) > 6:
                self.appui = None
                self.fenetre.begin_move_drag(1, round(e.x_root), round(e.y_root), e.time)
            return False

        def deplacee(self, *_) -> bool:
            if getattr(self, "attente", 0):
                GLib.source_remove(self.attente)
            self.attente = GLib.timeout_add(350, self.ranger)
            return False

        def ranger(self) -> bool:
            """Après un déplacement : change de coin si besoin, sans bouger le médaillon, et retient."""
            self.attente = 0
            if self.ouvert:
                return False
            x, y = self.fenetre.get_position()
            centre = tuple(
                p + COTE / 2 + a * DECALAGE for p, a in zip((x, y), self.ancre, strict=True)
            )
            nx, ny, nouvelle = placer(centre, self.zone(centre))
            if nouvelle != self.ancre:
                self.ancre = nouvelle
                self.js(f"ancrer({nouvelle[0]}, {nouvelle[1]})")
                self.decouper()
            if (nx, ny) != (x, y):
                self.fenetre.move(nx, ny)
            centre = [p + COTE / 2 + a * DECALAGE for p, a in zip((nx, ny), nouvelle, strict=True)]
            self.retenir(centre=centre)
            return False

        def menu(self, e) -> None:
            menu = Gtk.Menu()
            for texte, action in (
                ("Ouvrir DynaStasie", lambda *_: self.naviguer("")),
                ("Fermer le cadran", lambda *_: self.quit()),
            ):
                ligne = Gtk.MenuItem(label=texte)
                ligne.connect("activate", action)
                menu.append(ligne)
            menu.attach_to_widget(self.fenetre)
            menu.show_all()
            menu.popup_at_pointer(e)

        # ── Page ─────────────────────────────────────────────────────────────
        def js(self, code: str) -> None:
            self.vue.evaluate_javascript(code, -1, None, None, None, None)

        def naviguer(self, page: str) -> None:
            Gio.AppInfo.launch_default_for_uri(f"{application}/{page}", None)

        def message(self, _contenu, resultat) -> None:
            recu = json.loads(resultat.get_js_value().to_string())
            if recu.get("fermer"):
                self.quit()
            elif "ouvert" in recu:
                self.ouvert = bool(recu["ouvert"])
                self.decouper()
                if not self.ouvert:
                    self.ranger()  # déplacé pendant qu'il était déployé
            elif recu.get("page") in PAGES:
                self.naviguer(PAGES[recu["page"]])

        def filtrer(self, _vue, decision, genre) -> bool:
            """La fenêtre porte le jeton : elle n'affiche que la page du cadran."""
            if genre == WebKit2.PolicyDecisionType.RESPONSE:
                return False
            adresse = decision.get_navigation_action().get_request().get_uri()
            if adresse == f"{api}/cadran.html":
                return False
            decision.ignore()
            return True

        def reessayer(self, *_) -> bool:
            GLib.timeout_add_seconds(10, lambda: self.vue.load_uri(f"{api}/cadran.html") and False)
            return True

    return Cadran().run([])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    p.add_argument("--installer", action="store_true")
    p.add_argument("--desinstaller", action="store_true")
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("--app", default="http://localhost:8501")
    a = p.parse_args(argv)
    if a.installer:
        installer(a.api, a.app)
        return 0
    if a.desinstaller:
        LANCEUR.unlink(missing_ok=True)
        return 0
    jeton = get_secret("dynastasis_api", "token")
    if not jeton:
        print("DYNASTASIS_API_TOKEN absent de secrets.env", file=sys.stderr)
        return 1
    return lancer(a.api.rstrip("/"), a.app.rstrip("/"), jeton)


if __name__ == "__main__":
    raise SystemExit(main())
