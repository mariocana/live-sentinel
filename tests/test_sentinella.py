"""La sentinella con file finti dei connettori: niente VPS, niente conto."""
import datetime as dt
import json
from pathlib import Path

import pytest

from sentinella.formato import RigaCattiva, leggi
from sentinella.lettore import Lettore
from sentinella.motore import CT, UTC, Motore, giorno_cme, mercato_aperto, micro_di
from sentinella.regole import Regole, RegoleConto, carica
from sentinella.sentinella import Config, Sentinella

ACC = "LTX123"
LUCID = RegoleConto(conto="2026-12-03_lucidflex50k_dpb", account=ACC, destinazione="prop", nome="LucidFlex 50k",
                    conto_usd=50000, target=3000, mll=2000, trailing="eod", lock_sopra_conto=100, dll=None,
                    max_micro=4)


def riga(equity, ts="2026-12-01T09:00:00", account=ACC, pnl=0.0, pos=()):
    return json.dumps({"v": 1, "fonte": "mc", "account": account, "ts": ts, "equity": equity, "pnl_aperto": pnl,
                       "posizioni": [{"simbolo": s, "qta": q, "prezzo_medio": 21000.0, "pnl_aperto": 0.0} for s, q in pos]})


def foto(*a, **k):
    return leggi(riga(*a, **k))


def ct(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=CT).astimezone(UTC)


def test_il_contratto():
    f = foto(50120.5, pnl=-15, pos=[("MNQZ26", -2)])
    assert (f.account, f.equity, f.saldo_chiuso, f.posizioni[0].qta, f.valida) == (ACC, 50120.5, 50135.5, -2, True)
    assert not foto(0).valida
    for cattiva in ("{", '{"v":2}', '{"v":1,"fonte":"mc"}'):
        with pytest.raises(RigaCattiva):
            leggi(cattiva)


def test_il_lettore_prende_solo_le_righe_complete(tmp_path):
    f = tmp_path / "mc" / f"{ACC}_20261201.jsonl"
    f.parent.mkdir()
    f.write_text(riga(50000) + "\n" + riga(50010)[:20])
    lt = Lettore(tmp_path)
    assert [x.equity for _, x in lt.nuove()] == [50000]
    assert lt.nuove() == []                                   # la seconda riga è a metà
    with f.open("a") as fh:
        fh.write(riga(50010)[20:] + "\nnon json\n")
    assert [x.equity for _, x in lt.nuove()] == [50010] and lt.cattive == 1
    lt2 = Lettore(tmp_path, lt.posizioni)                     # dopo un riavvio non rilegge
    assert lt2.nuove() == []


def test_giornata_mercato_micro():
    assert giorno_cme(ct("2026-12-01T16:59:00")) == "2026-12-01"
    assert giorno_cme(ct("2026-12-01T17:00:00")) == "2026-12-02"
    assert mercato_aperto(ct("2026-12-01T10:00:00")) and not mercato_aperto(ct("2026-12-01T16:30:00"))
    assert not mercato_aperto(ct("2026-12-05T12:00:00")) and not mercato_aperto(ct("2026-12-06T16:00:00"))
    assert mercato_aperto(ct("2026-12-06T17:30:00")) and not mercato_aperto(ct("2026-12-04T16:10:00"))
    assert (micro_di("MNQZ26"), micro_di("NQZ6"), micro_di("@MGC"), micro_di("ES")) == (1, 10, 1, 10)


def test_trailing_eod_con_il_lock_e_gli_avvisi():
    m = Motore(Regole("r", {ACC: LUCID}))
    assert m.foto(foto(50000, "2026-12-01T09:00:00")) == []
    assert m.foto(foto(51000, "2026-12-01T11:00:00")) == []
    assert m.misure(LUCID, m.conti[ACC], 51000)["limite"] == 48000         # EOD: dentro la giornata non sale
    m.foto(foto(50800, "2026-12-01T15:59:00"))
    m.foto(foto(50800, "2026-12-01T17:05:00"))                              # giornata nuova: picco 50.800
    assert m.misure(LUCID, m.conti[ACC], 50800)["limite"] == 48800
    ev = m.foto(foto(49700, "2026-12-01T18:00:00"))                         # mancano 900 su 2000: attenzione
    assert [(e["livello"], e["codice"]) for e in ev] == [("attenzione", "mll")] and ev[0]["distanza"] == 900
    assert m.foto(foto(49650, "2026-12-01T18:01:00")) == []                 # non si ripete
    ev = m.foto(foto(49200, "2026-12-01T18:02:00"))
    assert [e["livello"] for e in ev] == ["pericolo"]
    ev = m.foto(foto(48790, "2026-12-01T18:03:00"))
    assert [e["livello"] for e in ev] == ["sfondato"] and "SFONDATO" in ev[0]["testo"]
    # il lock: il limite non supera conto + 100
    m2 = Motore(Regole("r", {ACC: LUCID}))
    m2.foto(foto(53000, "2026-12-01T09:00:00"))
    m2.foto(foto(53000, "2026-12-02T09:00:00"))
    assert m2.misure(LUCID, m2.conti[ACC], 53000)["limite"] == 50100
    ev = m2.foto(foto(53000, "2026-12-02T09:01:00"))
    assert ev == []                                                         # il target si è già detto al primo giorno


def test_intraday_dll_target_micro_sconosciuto():
    r = RegoleConto(conto="c", account=ACC, destinazione="prop", nome="Apex", conto_usd=50000, target=3000, mll=2500,
                    trailing="intraday", lock_sopra_conto=100, dll=1000, max_micro=4)
    m = Motore(Regole("r", {ACC: r}))
    m.foto(foto(50000, "2026-12-01T09:00:00"))
    m.foto(foto(50600, "2026-12-01T09:30:00"))
    assert m.misure(r, m.conti[ACC], 50600)["limite"] == 48100              # intraday: sale con l'equity
    ev = m.foto(foto(49400, "2026-12-01T10:00:00"))                         # −600 oggi su 1000 di DLL
    assert [(e["codice"], e["livello"]) for e in ev] == [("dll", "attenzione")]
    ev = m.foto(foto(48990, "2026-12-01T10:30:00"))
    assert ("dll", "sfondato") in [(e["codice"], e["livello"]) for e in ev] and "giornata chiusa" in ev[-1]["testo"]
    ev = m.foto(foto(50000, "2026-12-02T09:00:00", pos=[("NQZ26", 1)]))      # 1 NQ = 10 micro > 4
    assert [(e["codice"], e["livello"]) for e in ev] == [("max_micro", "pericolo")]
    ev = m.foto(foto(53100, "2026-12-02T10:00:00"))
    assert [(e["codice"], e["livello"]) for e in ev] == [("target", "info")]
    ev = m.foto(foto(50000, "2026-12-02T10:00:00", account="ALTRO"))
    assert [e["codice"] for e in ev] == ["sconosciuto"] and m.foto(foto(50000, account="ALTRO")) == []
    assert m.foto(foto(0, "2026-12-02T10:01:00")) == []                     # equity 0: non collegato, non conta


def test_il_file_fermo_solo_a_mercato_aperto():
    m = Motore(Regole("r", {ACC: LUCID}), soglia_fermo_s=120)
    m.foto(foto(50000, "2026-12-01T09:00:00"), ricevuto=ct("2026-12-01T09:00:00"))
    assert m.controlla(ct("2026-12-01T09:01:00")) == []
    ev = m.controlla(ct("2026-12-01T09:05:00"))
    assert [(e["codice"], e["livello"]) for e in ev] == [("fermo", "pericolo")] and "5 minuti" in ev[0]["testo"]
    assert m.controlla(ct("2026-12-01T09:10:00")) == []
    ev = m.foto(foto(50000, "2026-12-01T09:11:00"), ricevuto=ct("2026-12-01T09:11:00"))
    assert [e["codice"] for e in ev] == ["ripreso"]
    m.foto(foto(50000, "2026-12-04T15:59:00"), ricevuto=ct("2026-12-04T15:59:00"))
    assert m.controlla(ct("2026-12-05T12:00:00")) == []                     # sabato: il mercato è chiuso


class FintoTelegram:
    attivo = True

    def __init__(self):
        self.mandati = []

    def manda(self, e):
        self.mandati.append(e)
        return None


def _regole(path: Path, conti, avvisi=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"v": 1, "generato_il": "2026-12-02T10:00:00+00:00", "da": "lab", "conti": conti}
                               | ({"avvisi": avvisi} if avvisi else {})))


def test_la_sentinella_dai_file_al_diario(tmp_path):
    cfg = Config(ingresso=tmp_path / "ingresso", uscita=tmp_path / "uscita", regole=tmp_path / "dal_lab" / "regole.json",
                 stato=tmp_path / "stato")
    tg = FintoTelegram()
    s = Sentinella(cfg, tg)
    ev = s.giro(ct("2026-12-01T09:00:00"))
    assert [e["codice"] for e in ev if e["tipo"] == "avviso"] == ["regole"]    # niente regole: avviso, si va avanti
    _regole(cfg.regole, [{k: v for k, v in LUCID.__dict__.items()}, {"conto": "senza_numero", "account": None,
                                                                      "destinazione": "prop", "nome": "x"}])
    assert set(carica(cfg.regole).conti) == {ACC}
    f = cfg.ingresso / "mc" / f"{ACC}_20261201.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text("".join(riga(e, f"2026-12-01T09:00:{s_:02d}") + "\n" for s_, e in ((5, 50000), (10, 50010), (15, 49900))))
    ev = s.giro(ct("2026-12-01T09:00:20"))
    tipi = [e["tipo"] for e in ev]
    assert "regole" in tipi and tipi.count("foto") == 1 and "battito" not in tipi   # una foto al minuto
    with f.open("a") as fh:
        fh.write(riga(49700, "2026-12-01T09:01:30", pos=[("MNQZ26", 2)]) + "\n")
    ev = s.giro(ct("2026-12-01T09:01:31"))
    assert [e["tipo"] for e in ev].count("foto") == 1 and [e["tipo"] for e in ev].count("battito") == 1
    assert [e["codice"] for e in tg.mandati] == ["regole"]
    with f.open("a") as fh:
        fh.write(riga(48900, "2026-12-01T09:02:00") + "\n")
    ev = s.giro(ct("2026-12-01T09:02:01"))
    assert [(e["codice"], e["livello"]) for e in tg.mandati[1:]] == [("mll", "attenzione")]   # 900 su 2000 al limite 48.000
    diario = sorted((cfg.uscita).rglob("*.jsonl"))
    assert [p.name for p in diario] == ["diario_20261201T15.jsonl"]          # 09:00 CT = 15 UTC
    righe = [json.loads(x) for p in diario for x in p.read_text().splitlines()]
    assert {r["tipo"] for r in righe} == {"avvio", "avviso", "regole", "foto", "fill", "battito"}
    assert next(r for r in righe if r["tipo"] == "foto")["conto"] == LUCID.conto
    # dopo un riavvio: non rilegge i file, ricorda picco e avvisi
    s2 = Sentinella(cfg, FintoTelegram())
    ev = s2.giro(ct("2026-12-01T09:02:30"))
    assert not [e for e in ev if e["tipo"] in ("foto", "avviso") and e.get("codice") != "regole"]
    assert s2.motore.conti[ACC].picco == 50000 and s2.motore.conti[ACC].avvisati


def test_le_soglie_le_manda_il_lab(tmp_path):
    cfg = Config(ingresso=tmp_path / "i", uscita=tmp_path / "u", regole=tmp_path / "r" / "regole.json",
                 stato=tmp_path / "s")
    _regole(cfg.regole, [dict(LUCID.__dict__)], {"soglie": [0.6, 0.3], "soglia_fermo_s": 300})
    s = Sentinella(cfg, FintoTelegram())
    ev = s.giro(ct("2026-12-01T09:00:00"))
    assert next(e for e in ev if e["tipo"] == "regole")["soglie"] == [0.6, 0.3]
    assert s.motore.soglie == (0.6, 0.3) and s.motore.soglia_fermo.total_seconds() == 300
    _regole(cfg.regole, [dict(LUCID.__dict__)], {"soglie": [0.2, 0.5]})
    import os
    os.utime(cfg.regole, (1, 1))                           # mtime diverso: si ricarica
    ev = s.giro(ct("2026-12-01T09:00:05"))
    assert [e["codice"] for e in ev if e["tipo"] == "avviso"] == ["regole"] and s.motore.soglie == (0.6, 0.3)
