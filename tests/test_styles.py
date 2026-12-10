def test_ops_traduit_chaque_pigment(monkeypatch):
    from src import styles

    for variante in ("clair", "sombre"):
        manuscrit, ops = (styles._TEINTES[h][variante] for h in ("manuscrit", "ops"))
        for section, teintes in manuscrit.items():
            assert teintes.keys() == ops[section].keys()
            for cle, couleur in teintes.items():
                assert ops[section][cle] != couleur, f"{variante}.{section}.{cle} non traduit"

    monkeypatch.setattr(styles, "habillage", lambda: "ops")
    assert styles.PALETTE["encre"] == "#1a1815"
