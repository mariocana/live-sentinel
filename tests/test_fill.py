"""I fill dalle foto del connettore (PIANO-LIVE fase 2): niente VPS, niente conto."""
import json

from sentinella.fill import Fill
from sentinella.formato import leggi
from sentinella.sentinella import Config, Sentinella
from tests.test_sentinella import ACC, LUCID, FintoTelegram, _regole, ct

CONTO = LUCID.conto


def riga(ts, pos=(), equity=50000.0, pnl=0.0, v=2, motivo="posizione"):
    d = {"v": v, "fonte": "mc", "account": ACC, "ts": ts, "equity": equity, "pnl_aperto": pnl,
         "posizioni": [{"simbolo": s, "qta": q, "prezzo_medio": p, "pnl_aperto": 0.0} for s, q, p in pos]}
    if v == 2:
        d["motivo"] = motivo
    return json.dumps(d)


def fill(fl, ts, pos=(), **k):
    return fl.da(leggi(riga(ts, pos, **k)), CONTO, ct(ts))


def test_la_prima_foto_e_il_riferimento_poi_i_fill():
    fl = Fill()
    assert fill(fl, "2026-12-01T09:00:00") == []                                   # nessuna posizione: niente
    e = fill(fl, "2026-12-01T09:00:07", [("MNQZ26", 2, 21000.25)])
    assert [(x["tipo"], x["qta_prima"], x["qta_dopo"], x["prezzo_medio_dopo"]) for x in e] == [("fill", 0, 2, 21000.25)]
    assert e[0]["ts_prima"] == ct("2026-12-01T09:00:00").isoformat() and e[0]["conto"] == CONTO
    assert fill(fl, "2026-12-01T09:00:12", [("MNQZ26", 2, 21000.25)], pnl=30.0) == []   # solo il P&L aperto: niente
    e = fill(fl, "2026-12-01T09:05:00", [("MNQZ26", 1, 21000.25)], equity=50040.0, pnl=20.0)   # chiusura parziale
    assert (e[0]["qta_prima"], e[0]["qta_dopo"], e[0]["saldo_chiuso_prima"], e[0]["saldo_chiuso_dopo"]) == (2, 1, 49970.0, 50020.0)
    e = fill(fl, "2026-12-01T09:06:00", [("MNQZ26", -1, 21010.0)], equity=50050.0)   # girata
    assert (e[0]["qta_prima"], e[0]["qta_dopo"], e[0]["prezzo_medio_dopo"]) == (1, -1, 21010.0)
    e = fill(fl, "2026-12-01T09:07:00", [("MGCG27", 1, 2650.0)], equity=50060.0)     # due simboli nella stessa foto
    assert sorted((x["simbolo"], x["qta_dopo"], x["simboli_cambiati"]) for x in e) == [("MGCG27", 1, 2), ("MNQZ26", 0, 2)]


def test_posizioni_aperte_al_primo_avvio_e_righe_non_valide():
    fl = Fill()
    e = fill(fl, "2026-12-01T09:00:00", [("MNQZ26", -3, 21000.0)])
    assert [(x["tipo"], x["posizioni"][0]["qta"]) for x in e] == [("posizioni_iniziali", -3)]
    assert fill(fl, "2026-12-01T09:00:05", equity=0.0) == []                       # non collegato: si salta
    e = fill(fl, "2026-12-01T09:00:10")                                            # il riferimento è la foto valida
    assert [(x["qta_prima"], x["qta_dopo"], x["ts_prima"]) for x in e] == [(-3, 0, ct("2026-12-01T09:00:00").isoformat())]
    assert fill(Fill(), "2026-12-01T09:00:00", v=1) == []                          # la v1 si legge ancora


def test_un_riavvio_non_inventa_fill_e_l_orologio(tmp_path):
    cfg = Config(ingresso=tmp_path / "i", uscita=tmp_path / "u", regole=tmp_path / "r" / "regole.json",
                 stato=tmp_path / "s")
    _regole(cfg.regole, [dict(LUCID.__dict__)])
    f = cfg.ingresso / "mc" / f"{ACC}_20261201.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text(riga("2026-12-01T09:00:00", [("MNQZ26", 1, 21000.0)]) + "\n")
    s = Sentinella(cfg, FintoTelegram())
    ev = s.giro(ct("2026-12-01T09:00:01"))
    assert [e["tipo"] for e in ev if e["tipo"] in ("fill", "posizioni_iniziali")] == ["posizioni_iniziali"]
    s2 = Sentinella(cfg, FintoTelegram())                                          # riavvio
    with f.open("a") as fh:
        fh.write(riga("2026-12-01T09:00:30", [("MNQZ26", 1, 21000.0)], motivo="tempo") + "\n")
        fh.write(riga("2026-12-01T09:01:00") + "\n")
    ev = s2.giro(ct("2026-12-01T09:01:01"))
    assert [(e["tipo"], e.get("qta_dopo")) for e in ev if e["tipo"] in ("fill", "posizioni_iniziali")] == [("fill", 0)]
    righe = [json.loads(x) for p in sorted(cfg.uscita.rglob("*.jsonl")) for x in p.read_text().splitlines()]
    assert [r["tipo"] for r in righe].count("fill") == 1
    # un VPS in UTC con fuso_connettori Chicago: le ore lette sono 6 ore avanti
    with f.open("a") as fh:
        fh.write(riga("2026-12-01T15:02:00") + "\n" + riga("2026-12-01T15:02:05") + "\n")
    tg = FintoTelegram()
    s3 = Sentinella(cfg, tg)
    ev = s3.giro(ct("2026-12-01T09:02:06"))
    assert [e["codice"] for e in ev if e["tipo"] == "avviso"].count("orologio") == 1
    assert "orologio" in [e["codice"] for e in tg.mandati]
