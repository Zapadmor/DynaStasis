"""Connexion ADB : découverte mDNS avant l'IP configurée, échec signalé par le bot logos."""

from __future__ import annotations

import subprocess

import pytest

from bots import logos_bot
from src.collectors import screen_time_client as stc

TLS = "adb-RZCX10V7YWF-m9hYRI._adb-tls-connect._tcp"


def test_parse_mdns_services():
    sortie = (
        "List of discovered mdns services\n"
        "adb-ABC\t_adb-tls-connect._tcp\t192.168.1.20:41234\n"
        "adb-ABC\t_adb-tls-pairing._tcp\t192.168.1.20:37000\n"
    )
    assert stc.parse_mdns_services(sortie) == ["192.168.1.20:41234"]
    assert stc.parse_mdns_services("List of discovered mdns services\n") == []


class _Faux:
    """Remplace `AdbClient._adb` : rejoue des sorties prévues et mémorise les appels."""

    def __init__(self, devices=(), mdns="", connect_out="failed to connect"):
        self.devices = list(devices)  # un élément par appel à `devices`; le dernier se répète
        self.mdns = mdns
        self.connect_out = connect_out
        self.appels: list[list[str]] = []

    def __call__(self, args, timeout=60):
        self.appels.append(args)
        out = ""
        if args[0] == "devices":
            out = self.devices.pop(0) if len(self.devices) > 1 else self.devices[0]
        elif args[0] == "mdns":
            out = self.mdns
        elif args[0] == "connect":
            out = self.connect_out
        return subprocess.CompletedProcess(args, 0, out, "")


def _client(monkeypatch, faux, host="", hotes=(), port=None):
    monkeypatch.setattr(stc.shutil, "which", lambda _: "/usr/bin/adb")
    monkeypatch.setattr(stc.AdbClient, "_ensure_new_daemon", lambda self: None)
    monkeypatch.setattr(stc.time, "sleep", lambda _: None)
    monkeypatch.setattr(stc, "_MDNS_WAIT_S", 0)
    monkeypatch.setattr(stc, "get_secret", lambda *a, **k: None)
    monkeypatch.setattr(stc, "get_secret_all", lambda *a, **k: list(hotes))
    monkeypatch.setattr(stc, "open_ports", lambda host, *a, **k: [])  # jamais de vrai balayage
    monkeypatch.setattr(stc, "hote_repond", lambda host: False)
    client = stc.AdbClient(host=host or None, port=port)
    monkeypatch.setattr(client, "_adb", faux)
    return client


def _liste(*lignes):
    return "List of devices attached\n" + "".join(f"{x}\n" for x in lignes)


def test_appareil_deja_connecte_sans_ip(monkeypatch):
    faux = _Faux(devices=[_liste(f"{TLS} device product:x")])
    client = _client(monkeypatch, faux)
    client.connect()
    assert client.target == TLS
    assert not any(a[0] == "connect" for a in faux.appels)


def test_mdns_utilise_avant_l_ip_perimee(monkeypatch):
    faux = _Faux(
        devices=[_liste(), _liste(f"{TLS} device")],
        mdns="adb-ABC\t_adb-tls-connect._tcp\t192.168.1.20:41234\n",
        connect_out="connected to 192.168.1.20:41234",
    )
    client = _client(monkeypatch, faux, host="192.168.13.99")
    client.connect()
    assert client.target == TLS
    assert [a for a in faux.appels if a[0] == "connect"] == [["connect", "192.168.1.20:41234"]]


def test_repli_sur_l_ip_et_le_port_configures(monkeypatch):
    faux = _Faux(devices=[_liste()], connect_out="connected to 192.168.1.5:5555")
    client = _client(monkeypatch, faux, host="192.168.1.5", port=5555)
    client.connect()
    assert client.target == "192.168.1.5:5555"


def test_aucun_port_5555_par_defaut(monkeypatch):
    """Sans SAMSUNG_ADB_PORT, jamais de `adb connect <ip>:5555` (inexistant en débogage sans fil)."""
    faux = _Faux(devices=[_liste()])
    client = _client(monkeypatch, faux, hotes=["192.168.1.26"])
    with pytest.raises(RuntimeError, match="192.168.1.26"):
        client.connect()
    assert not any(a[0] == "connect" for a in faux.appels)


def test_balayage_essaie_chaque_hote(monkeypatch):
    """Trois réseaux, trois SAMSUNG_ADB_HOST : le téléphone n'est que sur le troisième."""
    faux = _Faux(
        devices=[_liste(), _liste(), _liste("192.168.1.237:42987 device")],
        connect_out="connected",
    )
    hotes = ["192.168.1.26", "192.168.0.36", "192.168.1.237"]
    client = _client(monkeypatch, faux, hotes=hotes)
    vus = []

    def ports(host, *a, **k):
        vus.append(host)
        return [42987] if host == "192.168.1.237" else []

    monkeypatch.setattr(stc, "open_ports", ports)
    monkeypatch.setattr(stc, "hote_repond", lambda host: True)
    client.connect()
    assert vus == hotes
    assert client.host == "192.168.1.237"
    assert client.target == "192.168.1.237:42987"


def test_balayage_des_ports_quand_le_mdns_est_vide(monkeypatch):
    """Le téléphone n'annonce rien (cas réel) : on retrouve le port par balayage de l'hôte."""
    faux = _Faux(
        devices=[_liste(), _liste(), _liste("192.168.1.20:42987 device product:x")],
        connect_out="connected to 192.168.1.20:42987",
    )
    client = _client(monkeypatch, faux, host="192.168.1.20")
    monkeypatch.setattr(stc, "open_ports", lambda host, *a, **k: [42987])
    monkeypatch.setattr(stc, "hote_repond", lambda host: True)
    client.connect()
    assert client.target == "192.168.1.20:42987"
    assert ["connect", "192.168.1.20:42987"] in faux.appels


def test_balayage_deconnecte_le_port_de_jumelage(monkeypatch):
    """Un port ouvert qui ne donne pas d'appareil (jumelage) est déconnecté, le suivant essayé."""
    faux = _Faux(
        devices=[
            _liste(),
            _liste(),
            _liste("192.168.1.20:43969 offline"),
            _liste("192.168.1.20:42987 device"),
        ],
        connect_out="connected",
    )
    client = _client(monkeypatch, faux, host="192.168.1.20")
    monkeypatch.setattr(stc, "open_ports", lambda host, *a, **k: [43969, 42987])
    monkeypatch.setattr(stc, "hote_repond", lambda host: True)
    client.connect()
    assert ["disconnect", "192.168.1.20:43969"] in faux.appels
    assert client.target == "192.168.1.20:42987"


def test_open_ports_trouve_un_port_local():
    import socket

    with socket.socket() as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen()
        port = srv.getsockname()[1]
        assert stc.open_ports("127.0.0.1", range(port - 2, port + 3)) == [port]


def test_open_ports_redemande_les_ports_muets(monkeypatch):
    """La première passe perd la réponse du bon port : il est retrouvé à la suivante."""
    vus = []

    def sonder(ip, port, timeout):
        vus.append(port)
        return (None if vus.count(port) == 1 else True) if port == 42987 else False

    monkeypatch.setattr(stc, "_sonder", sonder)
    assert stc.open_ports("127.0.0.1", range(42980, 42990)) == [42987]
    assert len(vus) == 11  # les ports refusés ne sont pas redemandés


def test_debogage_coupe_nomme_dans_l_erreur(monkeypatch):
    client = _client(monkeypatch, _Faux(devices=[_liste()]), hotes=["192.168.1.20", "192.168.1.26"])
    monkeypatch.setattr(stc, "hote_repond", lambda host: host == "192.168.1.20")
    with pytest.raises(RuntimeError, match="^192.168.1.20 répond.*réactivez le débogage sans fil"):
        client.connect()


def test_open_ports_hote_inconnu():
    assert stc.open_ports("hote-inexistant.invalid", range(30000, 30010)) == []


def test_echec_sans_ip_ni_mdns(monkeypatch):
    client = _client(monkeypatch, _Faux(devices=[_liste()]))
    with pytest.raises(RuntimeError, match="mDNS"):
        client.connect()


def test_echec_avec_ip_mentionne_mdns(monkeypatch):
    client = _client(monkeypatch, _Faux(devices=[_liste()]), host="192.168.1.5", port=5555)
    with pytest.raises(RuntimeError, match="mDNS et balayage"):
        client.connect()


def test_bot_logos_signale_l_echec_adb(monkeypatch, capsys):
    monkeypatch.setattr(
        logos_bot,
        "run",
        lambda **kw: {"summary": {"adb_error": "No route to host"}},
    )
    monkeypatch.setattr("sys.argv", ["logos"])
    assert logos_bot.main() == 1
    sortie = capsys.readouterr().out
    assert "ÉCHEC ADB" in sortie and "No route to host" in sortie


def test_bot_logos_ok(monkeypatch):
    monkeypatch.setattr(logos_bot, "run", lambda **kw: {"summary": {"adb_error": None}})
    monkeypatch.setattr("sys.argv", ["logos"])
    assert logos_bot.main() == 0


_MOTO = "product:paros_ge model:moto_g75_5G device:sorap"


def test_pick_device_meme_telephone_liste_deux_fois():
    sortie = (
        "List of devices attached\n"
        f"192.168.1.101:39491    device {_MOTO} transport_id:2\n"
        f"adb-ZY22LFVXD2-FS5zd5._adb-tls-connect._tcp device {_MOTO} transport_id:1\n"
    )
    assert stc.pick_device(sortie) == "192.168.1.101:39491"


def test_pick_device_deux_telephones_differents_ambigu():
    sortie = (
        "List of devices attached\n"
        f"192.168.1.101:39491    device {_MOTO} transport_id:2\n"
        "R5CX:41000 device product:a55 model:SM_A556B device:a55x transport_id:3\n"
    )
    assert stc.pick_device(sortie) is None
    assert stc.pick_device(sortie, host="192.168.1.101") == "192.168.1.101:39491"


def test_pick_device_ignore_offline():
    sortie = (
        "List of devices attached\n"
        "192.168.1.101:53601    offline transport_id:3\n"
        f"192.168.1.101:39491    device {_MOTO} transport_id:2\n"
    )
    assert stc.pick_device(sortie) == "192.168.1.101:39491"
