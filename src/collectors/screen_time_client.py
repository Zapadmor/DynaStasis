from __future__ import annotations

import contextlib
import os
import re
import shutil
import socket
import subprocess
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from src.config import get_secret, get_secret_all
from src.core.tz import now_local

# ADB stocke ses clés RSA dans $HOME/.android — on force HOME pour que le
# daemon ne tente pas de créer un chemin invalide si la variable est absente.
_ADB_ENV = {**os.environ, "HOME": str(Path.home())}

# Préférer la version platform-tools Google (≥r31) si installée, sinon fallback système.
_ADB_CANDIDATES = [
    Path.home() / ".local" / "android-platform-tools" / "adb",
    Path("/tmp/platform-tools/adb"),
    Path("/usr/bin/adb"),
]
_ADB_BIN = next((str(p) for p in _ADB_CANDIDATES if p.exists()), "adb")

# Service mDNS publié par le débogage sans fil d'Android 11+ (jumelé une fois, sans IP fixe).
_MDNS_CONNECT = "_adb-tls-connect._tcp"
_MDNS_WAIT_S = 10  # attente maximale de l'apparition de l'appareil après découverte

# Le débogage sans fil d'Android 11+ écoute sur un port aléatoire de cette plage (observé :
# 39309, 42987, 46253). Quand le téléphone n'annonce pas son service en mDNS, on le cherche
# par balayage de ce seul intervalle, et uniquement sur l'hôte configuré (SAMSUNG_ADB_HOST).
_SCAN_PORTS = range(30000, 50001)
_SCAN_BUDGET_S = 30.0
# (délai, connexions simultanées) : un Wi-Fi ou un VPN chargé perd près de la moitié des réponses de la
# première passe ; les ports restés muets sont redemandés plus lentement, sinon le bon peut être raté.
_SCAN_PASSES = ((0.3, 500), (0.6, 200), (1.0, 150), (2.0, 100))

_EVENT_RE = re.compile(r'time="(?P<ts>[^"]+)" type=(?P<type>\S+) package=(?P<pkg>\S+)')

# Human-readable names for well-known package IDs
KNOWN_APPS: dict[str, str] = {
    "com.instagram.android": "Instagram",
    "com.twitter.android": "X (Twitter)",
    "com.facebook.katana": "Facebook",
    "com.google.android.youtube": "YouTube",
    "com.whatsapp": "WhatsApp",
    "com.snapchat.android": "Snapchat",
    "com.reddit.frontpage": "Reddit",
    "com.netflix.mediaclient": "Netflix",
    "com.spotify.music": "Spotify",
    "com.google.android.gm": "Gmail",
    "com.android.chrome": "Chrome",
    "com.discord": "Discord",
    "com.telegram.messenger": "Telegram",
    "com.linkedin.android": "LinkedIn",
    "com.zhiliaoapp.musically": "TikTok",
    "com.samsung.android.health": "Samsung Health",
    "com.samsung.android.messaging": "Messages",
    "com.google.android.apps.maps": "Google Maps",
    "com.google.android.apps.photos": "Google Photos",
    "com.google.android.keep": "Google Keep",
    "com.duolingo": "Duolingo",
    "com.chess": "Chess.com",
    "com.google.android.calendar": "Google Calendar",
    "com.kakao.talk": "KakaoTalk",
    "notion.id": "Notion",
    "com.beeper.android": "Beeper",
    "fr.leboncoin": "Leboncoin",
    "com.google.android.apps.messaging": "Messages Google",
    "deezer.android.app": "Deezer",
    "com.supercell.brawlstars": "Brawl Stars",
    "com.google.android.apps.docs.editors.docs": "Google Docs",
    "com.google.android.apps.docs.editors.sheets": "Google Sheets",
    "com.google.android.apps.docs": "Google Drive",
}

# Package prefixes that are internal system services (not counted as screen time)
_SYSTEM_PREFIXES = (
    "android",
    "com.android.",
    "com.google.android.gms",
    "com.google.android.gsf",
    "com.google.android.ext.services",
    "com.google.android.permissioncontroller",
    "com.sec.",
    "com.qualcomm.",
    "com.qti.",
    "com.mediatek.",
    "com.samsung.android.providers",
    "com.samsung.android.app.",
    "com.samsung.android.wifi",
    "com.samsung.android.bluetooth",
    "com.samsung.android.net.",
    "com.samsung.android.nfc",
    "com.samsung.android.server",
    "com.samsung.android.incallui",
    "com.samsung.android.dialer",
    "com.sec.android.app.launcher",  # Samsung home screen launcher
)

# Minimum session duration to record (avoids noise from accidental taps)
_MIN_SESSION_SECONDS = 5.0


def parse_mdns_services(output: str) -> list[str]:
    """Extrait les `ip:port` des services `_adb-tls-connect._tcp` de `adb mdns services`."""
    addrs = []
    for line in output.splitlines():
        parts = line.split()
        if _MDNS_CONNECT in parts and parts[-1] != _MDNS_CONNECT:
            addrs.append(parts[-1])
    return addrs


def pick_device(devices_output: str, host: str = "") -> str | None:
    """Choisit le serial à utiliser dans la sortie de `adb devices -l`.

    Priorité au serial qui contient `host`. Sinon, un seul téléphone suffit, même s'il est
    listé deux fois (une fois par `ip:port` après `adb connect`, une fois par son nom mDNS
    `adb-<serial>-…._adb-tls-connect._tcp`) : on reconnaît le doublon à ses champs
    product/model/device identiques. Les états « offline » et « unauthorized » sont ignorés.
    """
    appareils: list[tuple[str, tuple[str, ...]]] = []
    for line in devices_output.splitlines():
        parts = line.split()
        # format : <serial> <state> [product:... model:... device:... transport_id:...]
        if len(parts) < 2 or parts[1] != "device":
            continue
        serial = parts[0]
        if host and host in serial:
            return serial
        identite = tuple(p for p in parts[2:] if p.startswith(("product:", "model:", "device:")))
        appareils.append((serial, identite))
    if not appareils:
        return None
    identites = {ident for _, ident in appareils}
    if len(appareils) == 1 or (len(identites) == 1 and next(iter(identites))):
        return appareils[0][0]
    return None


def _sonder(ip: str, port: int, timeout: float) -> bool | None:
    """True : port ouvert. False : refusé, donc l'hôte est là. None : aucune réponse."""
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except ConnectionRefusedError:
        return False
    except OSError:
        return None


def hote_repond(host: str) -> bool:
    """L'hôte accepte ou refuse au moins une connexion (trois essais : un téléphone en veille tarde)."""
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        return False
    return any(_sonder(ip, port, 2.0) is not None for port in _SCAN_PORTS[:3])


def open_ports(
    host: str, ports: Sequence[int] = _SCAN_PORTS, budget_s: float = _SCAN_BUDGET_S
) -> list[int]:
    """Ports TCP ouverts de `host` dans `ports` ; liste vide si l'hôte ne se résout pas ou ne
    répond pas. Le balayage s'arrête après `budget_s` secondes quoi qu'il arrive."""
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        return []
    fin = time.monotonic() + budget_s
    ouverts: list[int] = []
    muets = list(ports)
    for timeout, workers in _SCAN_PASSES:

        def sonde(port: int, timeout: float = timeout) -> bool | None:
            return None if time.monotonic() > fin else _sonder(ip, port, timeout)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            etats = list(zip(muets, pool.map(sonde, muets), strict=True))
        ouverts += [p for p, etat in etats if etat]
        muets = [p for p, etat in etats if etat is None]
        if not muets or time.monotonic() > fin:
            break
    return sorted(ouverts)


def _is_system_package(package: str) -> bool:
    return any(package == p or package.startswith(p) for p in _SYSTEM_PREFIXES)


def _resolve_app_name(package: str) -> str:
    if package in KNOWN_APPS:
        return KNOWN_APPS[package]
    parts = [p for p in package.split(".") if p not in ("com", "android", "app", "apps")]
    return parts[-1].capitalize() if parts else package


class AdbClient:
    def __init__(self, host: str | None = None, port: int | None = None) -> None:
        if shutil.which(_ADB_BIN) is None:
            raise RuntimeError(
                "`adb` est introuvable. Installez android-tools (apt install adb) ou, avec Docker, "
                "reconstruisez l'image avec la cible adb : DYNASTASIS_TARGET=adb docker compose up -d --build."
            )
        # L'IP est facultative : sans elle (ou si elle est périmée après un changement de réseau),
        # l'appareil jumelé est retrouvé par mDNS.
        # Plusieurs `SAMSUNG_ADB_HOST` possibles (un par réseau Wi-Fi) : on les essaie tous.
        self.hosts = [host] if host else get_secret_all("samsung", "adb_host")
        self.host = self.hosts[0] if self.hosts else ""
        self.presents: list[str] = []  # hôtes qui répondent, connus après le balayage
        # Le port fixe n'existe qu'avec l'ancien `adb tcpip` : repli utilisé seulement s'il est configuré.
        port_cfg = port or get_secret("samsung", "adb_port") or ""
        self.port = int(port_cfg) if port_cfg else None
        self.target = f"{self.host}:{self.port}" if self.host and self.port else ""

    def _adb(self, args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
        return subprocess.run(
            [_ADB_BIN, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_ADB_ENV,
        )

    def _find_connected_device(self) -> str | None:
        """
        Retourne le serial d'un appareil déjà connecté qui correspond à self.host,
        ou le premier appareil connecté si un seul est présent.
        Utile quand Android 11+ wireless debug utilise un serial TLS au lieu d'IP:port.
        """
        result = self._adb(["devices", "-l"], timeout=8)
        return pick_device(result.stdout, self.host)

    def _ensure_new_daemon(self) -> None:
        """
        Si le daemon ADB en cours vient du paquet Debian système (/usr/bin/adb,
        version 28.0.2), il ne supporte pas les appareils TLS Android 11+.
        On détecte ça en regardant le binaire du processus adb serveur en cours.
        """
        try:
            import glob

            for pid_path in glob.glob("/proc/*/exe"):
                try:
                    exe = os.readlink(pid_path)
                except OSError:
                    continue
                if exe == "/usr/bin/adb":
                    # Vieux daemon Debian — le remplacer
                    subprocess.run(
                        [_ADB_BIN, "kill-server"], capture_output=True, env=_ADB_ENV, timeout=5
                    )
                    subprocess.run(
                        [_ADB_BIN, "start-server"], capture_output=True, env=_ADB_ENV, timeout=10
                    )
                    break
        except Exception:
            pass

    def _mdns_addresses(self) -> list[str]:
        """Adresses `ip:port` des appareils qui annoncent le débogage sans fil (mDNS)."""
        try:
            out = self._adb(["mdns", "services"], timeout=8).stdout
        except (subprocess.TimeoutExpired, OSError):
            return []
        return parse_mdns_services(out)

    def _connect_via_mdns(self) -> str | None:
        """Retrouve l'appareil jumelé sur le réseau courant, sans connaître son IP."""
        for addr in self._mdns_addresses():
            try:
                self._adb(["connect", addr], timeout=8)
            except (subprocess.TimeoutExpired, OSError):
                continue
        deadline = time.monotonic() + _MDNS_WAIT_S
        while True:
            device = self._find_connected_device()
            if device or time.monotonic() >= deadline:
                return device
            time.sleep(1)

    def _connect_via_port_scan(self) -> str | None:
        """Repli quand le téléphone n'annonce pas son service mDNS : cherche le port du débogage
        sans fil sur l'hôte configuré et s'y connecte. Le port du jumelage, ouvert seulement
        pendant le jumelage, est essayé comme les autres et ignoré s'il ne donne pas d'appareil."""
        with ThreadPoolExecutor() as pool:
            reponses = list(pool.map(hote_repond, self.hosts))
        self.presents = [h for h, present in zip(self.hosts, reponses, strict=True) if present]
        for host in self.presents:
            print(f"[ADB] balayage des ports 30000-50000 de {host}…", flush=True)
            for port in open_ports(host):
                addr = f"{host}:{port}"
                try:
                    self._adb(["connect", addr], timeout=8)
                except (subprocess.TimeoutExpired, OSError):
                    continue
                device = self._find_connected_device()
                if device:
                    self.host = host
                    return device
                with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                    self._adb(["disconnect", addr], timeout=5)
        return None

    def connect(self) -> None:
        self._ensure_new_daemon()

        # 1. Appareil déjà visible (mDNS auto-découverte Android 11+)
        already = self._find_connected_device()
        if already:
            self.target = already
            return

        # 2. Découverte mDNS : indépendante de l'IP, donc valable d'un réseau à l'autre
        print("[ADB] aucun appareil connecté, recherche mDNS…", flush=True)
        found = self._connect_via_mdns()
        if found:
            self.target = found
            return

        # 3. Téléphone sans annonce mDNS : balayage des ports de l'hôte configuré
        scanned = self._connect_via_port_scan()
        if scanned:
            self.target = scanned
            return

        # 4. Dernier repli : IP et port fixes, seulement si SAMSUNG_ADB_PORT est configuré
        #    (ancien `adb tcpip`). Plus de port 5555 par défaut : il n'existe pas en débogage sans fil.
        if not self.target:
            if self.presents:
                raise RuntimeError(
                    f"{', '.join(self.presents)} répond, mais aucun port de débogage n'y donne accès au "
                    "téléphone. Si c'est bien lui, réactivez le débogage sans fil (Options pour les "
                    "développeurs) : Android peut le couper au redémarrage ou au changement de réseau."
                )
            essayes = f" Hôtes essayés : {', '.join(self.hosts)}." if self.hosts else ""
            raise RuntimeError(
                "Aucun téléphone trouvé (mDNS, puis balayage des ports 30000-50000)."
                + essayes
                + " Vérifiez que le débogage sans fil est activé, que le téléphone est sur le même "
                "réseau et déjà jumelé, et que SAMSUNG_ADB_HOST contient l'IP de ce réseau."
            )
        try:
            result = self._adb(["connect", self.target], timeout=8)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"ADB connect vers {self.target} a expiré (8s) — "
                "vérifier que le Samsung est sur le même réseau WiFi et que "
                "le débogage WiFi ADB est activé (Paramètres → Options développeur)."
            ) from exc
        output = (result.stdout + result.stderr).lower()
        if "connected" not in output and "already" not in output:
            raise RuntimeError(
                f"ADB connect vers {self.target} a échoué (mDNS et balayage des ports sans résultat) : "
                f"{(result.stdout + result.stderr).strip()}"
            )

    def shell(self, command: str, timeout: int = 60) -> str:
        result = self._adb(["-s", self.target, "shell", command], timeout=timeout)
        if result.returncode != 0:
            raise RuntimeError(f"ADB shell a échoué : {result.stderr.strip()}")
        return result.stdout


def _parse_events_to_sessions(raw: str, since: datetime) -> list[dict]:
    """
    Parse ACTIVITY_RESUMED/PAUSED events from dumpsys usagestats output.

    Returns a list of completed sessions:
        {package, name, start (ISO str), end (ISO str), duration_seconds}

    Deduplication anchor: (package, start) is unique per app session.
    SCREEN_NON_INTERACTIVE closes all open sessions at screen-off time.
    Sessions shorter than _MIN_SESSION_SECONDS are discarded (tap noise).
    """
    sessions: list[dict] = []
    active: dict[str, datetime] = {}  # package -> resumed_at
    screen_on = True
    now = now_local()

    for line in raw.splitlines():
        m = _EVENT_RE.search(line)
        if not m:
            continue
        try:
            ts = datetime.strptime(m.group("ts"), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue

        event_type = m.group("type")
        pkg = m.group("pkg")

        if event_type == "SCREEN_NON_INTERACTIVE":
            screen_on = False
            for p, start in list(active.items()):
                _maybe_add(sessions, p, start, min(ts, now), since)
            active.clear()

        elif event_type == "SCREEN_INTERACTIVE":
            screen_on = True

        elif event_type == "ACTIVITY_RESUMED":
            if screen_on and not _is_system_package(pkg):
                active[pkg] = ts

        elif event_type in ("ACTIVITY_PAUSED", "ACTIVITY_STOPPED"):
            if pkg in active:
                start = active.pop(pkg)
                _maybe_add(sessions, pkg, start, min(ts, now), since)

    # Close sessions still open when the dump was taken (app in foreground right now)
    for pkg, start in active.items():
        _maybe_add(sessions, pkg, start, now, since)

    return sessions


def _maybe_add(
    sessions: list[dict],
    pkg: str,
    start: datetime,
    end: datetime,
    since: datetime,
) -> None:
    """Add a session to the list if it passes the start and duration filters."""
    if start < since:
        start = since  # clip to week boundary instead of discarding
    dur = (end - start).total_seconds()
    if dur < _MIN_SESSION_SECONDS:
        return
    sessions.append(
        {
            "package": pkg,
            "name": _resolve_app_name(pkg),
            "start": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "end": end.strftime("%Y-%m-%dT%H:%M:%S"),
            "duration_seconds": round(dur, 1),
        }
    )


def get_screen_time_summary(
    host: str | None = None,
    top_n: int = 5,
    min_minutes: float = 1.0,
) -> dict:
    """
    Fetch events from Samsung, merge into the persistent store,
    and return the aggregated weekly summary.
    """
    from src.collectors.screen_time_store import (
        aggregate_week,
        load_store,
        merge_sessions,
        purge_old_sessions,
        save_store,
        week_start_dt,
    )

    now = now_local()
    ws = week_start_dt()

    client = AdbClient(host=host)
    adb_error: str | None = None
    new_sessions: list[dict] = []
    try:
        client.connect()
        raw = client.shell("dumpsys usagestats")
        new_sessions = _parse_events_to_sessions(raw, ws)
    except RuntimeError as exc:
        adb_error = str(exc)
        print(f"[ADB] connexion échouée : {adb_error}")

    store = load_store()
    if adb_error is None:
        merged, added = merge_sessions(store["sessions"], new_sessions)
        store["sessions"] = purge_old_sessions(merged)
        store["last_fetched"] = now.strftime("%Y-%m-%dT%H:%M:%S")
        save_store(store)
        print(
            f"ADB: {len(new_sessions)} sessions parsées, "
            f"{added} nouvelles ajoutées, "
            f"{len(store['sessions'])} total en base."
        )
    else:
        added = 0
        print(
            f"ADB: collecte ignorée (erreur réseau) — "
            f"{len(store['sessions'])} sessions en cache utilisées."
        )

    weekly = aggregate_week(store["sessions"], ws)
    weekly = [a for a in weekly if a["foreground_minutes"] >= min_minutes]
    total_minutes = round(sum(a["foreground_minutes"] for a in weekly), 1)

    return {
        "total_screen_time_minutes": total_minutes,
        "top_apps": weekly[:top_n],
        "all_apps": weekly,
        "new_sessions_added": added,
        "adb_error": adb_error,
    }
