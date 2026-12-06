"""Il trasporto verso il bridge, contro un bridge finto (http.server): righe complete e chiavi come le leggeva il Lab,
ripresa dopo un errore, regole con l'ETag, barre tagliate all'ultima riga, storico che aspetta di stare fermo."""
import gzip
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sentinella.diario import Diario
from sentinella.trasporto import Trasporto


class Finto:
    def __init__(self):
        self.righe, self.barre, self.regole, self.giu = {}, {}, None, False
        self.richieste = []


@pytest.fixture
def bridge():
    f = Finto()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _rispondi(self, st, corpo=b"", h=None):
            self.send_response(st)
            for k, v in (h or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def _corpo(self):
            return self.rfile.read(int(self.headers.get("Content-Length", 0)))

        def do_POST(self):
            f.richieste.append(("POST", self.path, self.headers.get("Authorization")))
            if f.giu:
                return self._rispondi(503)
            for r in json.loads(self._corpo())["righe"]:
                f.righe[(r["file"], r["riga"])] = r["testo"]
            self._rispondi(200, b"{}")

        def do_PUT(self):
            f.richieste.append(("PUT", self.path, self.headers.get("Authorization")))
            f.barre[self.path.split("/")[-1]] = (self.headers["X-Sha256"], int(self.headers["X-Byte"]),
                                                 gzip.decompress(self._corpo()))
            self._rispondi(200, b"{}")

        def do_GET(self):
            f.richieste.append(("GET", self.path, self.headers.get("If-None-Match")))
            if f.regole is None:
                return self._rispondi(404)
            etag = '"' + hashlib.sha256(f.regole).hexdigest() + '"'
            if self.headers.get("If-None-Match") == etag:
                return self._rispondi(304, h={"ETag": etag})
            self._rispondi(200, f.regole, {"ETag": etag})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    f.url = f"http://127.0.0.1:{srv.server_address[1]}"
    yield f
    srv.shutdown()


def tr(bridge, tmp_path, **k):
    return Trasporto(bridge.url, "t" * 40, tmp_path / "uscita", tmp_path / "dal_lab" / "regole.json", tmp_path / "stato",
                     tmp_path / "Dati", log=lambda *a, **k: None, **k)


def test_il_diario(bridge, tmp_path):
    d = Diario(tmp_path / "uscita")
    d.scrivi([{"tipo": "battito", "ts": "2026-12-05T10:00:00+00:00"}, {"tipo": "avvio", "ts": "2026-12-05T10:00:01+00:00"}])
    f = tmp_path / "uscita" / "2026-12-05" / "diario_20261205T10.jsonl"
    assert b"\r\n" not in f.read_bytes()
    with f.open("ab") as fh:
        fh.write(b'{"tipo": "a me')                                  # una riga a metà: aspetta
    t = tr(bridge, tmp_path)
    assert t.diario() == 2
    assert set(bridge.righe) == {("2026-12-05/diario_20261205T10.jsonl", 1), ("2026-12-05/diario_20261205T10.jsonl", 2)}
    assert json.loads(bridge.righe[("2026-12-05/diario_20261205T10.jsonl", 1)])["tipo"] == "battito"
    assert bridge.richieste[0][2] == "Bearer " + "t" * 40
    assert t.diario() == 0                                           # niente di nuovo
    with f.open("ab") as fh:
        fh.write(b'ta"}\r\n')                                        # finita (anche con \r\n)
    bridge.giu = True
    with pytest.raises(Exception):
        t.diario()
    bridge.giu = False
    t2 = tr(bridge, tmp_path)                                        # dopo un riavvio riprende da dove era
    assert t2.diario() == 1 and bridge.righe[("2026-12-05/diario_20261205T10.jsonl", 3)] == '{"tipo": "a meta"}'


def test_le_regole(bridge, tmp_path):
    t = tr(bridge, tmp_path)
    assert not t.regole_dal_lab()                                    # il Lab non le ha ancora mandate
    bridge.regole = b'{"v": 1, "conti": []}'
    assert t.regole_dal_lab()
    assert json.loads((tmp_path / "dal_lab" / "regole.json").read_text()) == {"v": 1, "conti": []}
    assert not t.regole_dal_lab()                                    # 304
    assert bridge.richieste[-1][2] is not None


def test_le_barre(bridge, tmp_path):
    dati = tmp_path / "Dati"
    dati.mkdir()
    (dati / "NQ_recent.csv").write_bytes(b"date,time\n20261204,1701\n20261204,17")   # l'ultima riga a metà
    (dati / "NQ_1min.csv").write_bytes(b"date,time\n" + b"20200102,1701\n" * 100)
    (dati / "altro.txt").write_text("x")
    t = tr(bridge, tmp_path)
    import os
    import time
    adesso = time.time()
    assert t.barre(adesso) == ["NQ_recent.csv"]                      # lo storico è appena cambiato: aspetta
    sha, byte, testo = bridge.barre["NQ_recent.csv"]
    assert testo == b"date,time\n20261204,1701\n" and byte == len(testo) and sha == hashlib.sha256(testo).hexdigest()
    assert t.barre(adesso + 700) == ["NQ_1min.csv"]                  # fermo da 10 minuti: va
    assert t.barre(adesso + 800) == []                               # niente è cambiato
    # lo storico riscritto da capo da ExportBars, a metà: non si manda
    (dati / "NQ_1min.csv").write_bytes(b"date,time\n" + b"20200102,1701\n" * 10)
    os.utime(dati / "NQ_1min.csv", (adesso - 1000, adesso - 1000))
    assert t.barre(adesso + 900) == [] and "non lo mando" in t.errori["barre"]


def test_il_giro_non_si_ferma_col_bridge_giu(tmp_path):
    t = Trasporto("http://127.0.0.1:9", "t" * 40, tmp_path / "u", tmp_path / "r.json", tmp_path / "s", None,
                  timeout=1, log=lambda *a, **k: None)
    Diario(tmp_path / "u").scrivi([{"tipo": "battito", "ts": "2026-12-05T10:00:00+00:00"}])
    t.giro(1000.0)
    assert "diario" in t.errori and "regole" in t.errori


def test_i_giorni_finiti_si_dimenticano(bridge, tmp_path):
    import datetime as dt
    for giorno in ("2026-12-01", "2026-12-02", "2026-12-05"):
        f = tmp_path / "uscita" / giorno / f"diario_{giorno.replace('-', '')}T10.jsonl"
        f.parent.mkdir(parents=True)
        f.write_bytes(b'{"tipo": "battito"}\n')
    (tmp_path / "uscita" / "2026-12-02" / "diario_20261202T11.jsonl").write_bytes(b'{"tipo": "a me')   # a metà
    t = tr(bridge, tmp_path)
    assert t.diario(dt.date(2026, 12, 5)) == 3
    assert t.s["giorni_fatti_fino"] == "2026-12-01" and not any(k.startswith("2026-12-01/") for k in t.s["diario"])
    with (tmp_path / "uscita" / "2026-12-02" / "diario_20261202T11.jsonl").open("ab") as fh:
        fh.write(b'ta"}\n')
    assert t.diario(dt.date(2026, 12, 5)) == 1 and t.s["giorni_fatti_fino"] == "2026-12-02"
    assert list(t.s["diario"]) == ["2026-12-05/diario_20261205T10.jsonl"]
    assert t.diario(dt.date(2026, 12, 5)) == 0 and len(bridge.righe) == 4
