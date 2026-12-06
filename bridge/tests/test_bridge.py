"""Il bridge: chi può fare cosa, i nomi dei file, un caricamento interrotto, l'ETag, il diario idempotente e la
pulizia solo delle righe confermate."""
import datetime as dt
import gzip
import hashlib

import pytest
from fastapi.testclient import TestClient

VPS, MAC = "v" * 40, "m" * 40


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_TOKEN_VPS", VPS)
    monkeypatch.setenv("BRIDGE_TOKEN_MAC", MAC)
    monkeypatch.setenv("BRIDGE_DATA", str(tmp_path))
    from bridge import app
    with TestClient(app) as c:
        yield c


def h(t, **extra):
    return {"Authorization": f"Bearer {t}", **extra}


def carica(client, nome, testo, token=VPS):
    raw = testo.encode()
    return client.put(f"/barre/{nome}", content=gzip.compress(raw, mtime=0),
                      headers=h(token, **{"X-Sha256": hashlib.sha256(raw).hexdigest(), "X-Byte": str(len(raw))}))


def test_chi_puo_cosa(client):
    assert client.get("/health").status_code == 200
    assert client.get("/stato").status_code == 401
    assert client.get("/stato", headers=h("x" * 40)).status_code == 401
    assert client.get("/stato", headers=h(VPS)).status_code == 200 and client.get("/stato", headers=h(MAC)).status_code == 200
    assert carica(client, "NQ_recent.csv", "a\n", token=MAC).status_code == 403          # le barre le scrive il VPS
    assert client.post("/diario", json={"righe": []}, headers=h(MAC)).status_code == 403
    assert client.get("/diario", headers=h(VPS)).status_code == 403                     # il diario lo legge il Mac
    assert client.put("/regole", content=b"{}", headers=h(VPS)).status_code == 403      # le regole le scrive il Lab
    assert client.get("/barre/NQ_recent.csv", headers=h(VPS)).status_code == 403


def test_token_corti_o_uguali(tmp_path, monkeypatch):
    from bridge import app
    monkeypatch.setenv("BRIDGE_DATA", str(tmp_path))
    monkeypatch.setenv("BRIDGE_TOKEN_VPS", VPS)
    monkeypatch.setenv("BRIDGE_TOKEN_MAC", VPS)
    with pytest.raises(RuntimeError, match="diversi"):
        with TestClient(app):
            pass
    monkeypatch.setenv("BRIDGE_TOKEN_MAC", "corto")
    with pytest.raises(RuntimeError, match="32 caratteri"):
        with TestClient(app):
            pass


def test_barre(client):
    assert carica(client, "../x.csv", "a\n").status_code in (400, 404)
    assert carica(client, "nq_recent.csv", "a\n").status_code == 400
    assert carica(client, "NQ_5min.csv", "a\n").status_code == 400
    assert client.get("/barre/NQ_recent.csv", headers=h(MAC)).status_code == 404
    testo = "date,time,open\n20261204,1701,1\n"
    m = carica(client, "NQ_recent.csv", testo).json()
    sha = hashlib.sha256(testo.encode()).hexdigest()
    assert m["sha256"] == sha and m["byte"] == len(testo)
    r = client.get("/barre/NQ_recent.csv", headers=h(MAC))
    assert r.status_code == 200 and r.headers["x-sha256"] == sha
    assert gzip.decompress(r.content).decode() == testo
    assert client.get("/barre/NQ_recent.csv", headers=h(MAC, **{"If-None-Match": f'"{sha}"'})).status_code == 304
    assert client.head("/barre/NQ_recent.csv", headers=h(MAC)).headers["etag"] == f'"{sha}"'
    # lo sha sbagliato nell'intestazione o un corpo vuoto: niente
    assert client.put("/barre/NQ_recent.csv", content=b"x" * 30,
                      headers=h(VPS, **{"X-Sha256": "zz", "X-Byte": "1"})).status_code == 400
    assert client.put("/barre/NQ_recent.csv", content=b"",
                      headers=h(VPS, **{"X-Sha256": "a" * 64, "X-Byte": "1"})).status_code == 400
    assert client.get("/barre/NQ_recent.csv", headers=h(MAC)).headers["x-sha256"] == sha    # la versione di prima
    assert [b["nome"] for b in client.get("/barre", headers=h(MAC)).json()["barre"]] == ["NQ_recent.csv"]


def test_caricamento_interrotto(client, tmp_path):
    carica(client, "GC_1min.csv", "vecchio\n")

    def a_meta():
        yield b"\x1f\x8b" + b"x" * 100
        raise ConnectionError("rete caduta")
    with pytest.raises(ConnectionError):
        client.put("/barre/GC_1min.csv", content=a_meta(), headers=h(VPS, **{"X-Sha256": "b" * 64, "X-Byte": "9"}))
    r = client.get("/barre/GC_1min.csv", headers=h(MAC))
    assert gzip.decompress(r.content) == b"vecchio\n"


def test_diario(client):
    righe = [{"file": "2026-12-05/diario_20261205T10.jsonl", "riga": i, "testo": f'{{"n": {i}}}'} for i in (1, 2, 3)]
    assert client.post("/diario", json={"righe": righe}, headers=h(VPS)).json() == {"ricevute": 3, "nuove": 3}
    assert client.post("/diario", json={"righe": righe[1:]}, headers=h(VPS)).json() == {"ricevute": 2, "nuove": 0}
    r = client.get("/diario", params={"dopo": 0}, headers=h(MAC)).json()["righe"]
    assert [x["riga"] for x in r] == [1, 2, 3] and r[0]["testo"] == '{"n": 1}'
    assert client.get("/diario", params={"dopo": r[1]["seq"]}, headers=h(MAC)).json()["righe"][0]["riga"] == 3
    assert client.get("/diario", params={"dopo": 0, "limite": 2}, headers=h(MAC)).json()["righe"][-1]["riga"] == 2
    cattivo = {"righe": [{"file": "../fuori.jsonl", "riga": 1, "testo": "x"}]}
    assert client.post("/diario", json=cattivo, headers=h(VPS)).status_code == 422
    assert client.post("/diario", json={"righe": [righe[0]] * 2001}, headers=h(VPS)).status_code == 422
    s = client.get("/stato", headers=h(MAC)).json()
    assert s["diario"]["righe"] == 3 and s["diario"]["ultima_arrivata"]
    assert s["archivio"] == client.get("/diario", headers=h(MAC)).json()["archivio"] and len(s["archivio"]) == 32


def test_si_cancella_solo_quello_che_il_mac_ha_preso(client):
    a = client.app.state.archivio
    righe = [{"file": "d.jsonl", "riga": i, "testo": "x"} for i in range(1, 5)]
    client.post("/diario", json={"righe": righe}, headers=h(VPS))
    vecchio = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=40)).isoformat(timespec="seconds")
    a.db.execute("UPDATE riga SET arrivata = ?", (vecchio,))
    # il Mac non ha confermato niente: anche vecchie, restano tutte
    assert len(client.get("/diario", params={"dopo": 0}, headers=h(MAC)).json()["righe"]) == 4
    # conferma fino alla seconda: le prime due vanno, le altre due no (non ancora prese)
    assert [x["riga"] for x in client.get("/diario", params={"dopo": 2}, headers=h(MAC)).json()["righe"]] == [3, 4]
    assert [r[0] for r in a.db.execute("SELECT riga FROM riga ORDER BY seq")] == [3, 4]


def test_regole(client):
    assert client.get("/regole", headers=h(VPS)).status_code == 404
    assert client.put("/regole", content=b"non json", headers=h(MAC)).status_code == 400
    r = client.put("/regole", content=b'{"v": 1, "conti": []}', headers=h(MAC)).json()
    assert r["cambiate"]
    assert not client.put("/regole", content=b'{"v": 1, "conti": []}', headers=h(MAC)).json()["cambiate"]
    g = client.get("/regole", headers=h(VPS))
    assert g.json() == {"v": 1, "conti": []} and g.headers["etag"] == f'"{r["sha256"]}"'
    assert client.get("/regole", headers=h(VPS, **{"If-None-Match": g.headers["etag"]})).status_code == 304
    assert client.get("/stato", headers=h(VPS)).json()["regole"]["sha256"] == r["sha256"]


def test_l_archivio_resta_lo_stesso_finche_c_e_il_volume(tmp_path):
    from bridge import Archivio
    a = Archivio(tmp_path / "v").archivio
    assert Archivio(tmp_path / "v").archivio == a and Archivio(tmp_path / "altro").archivio != a
