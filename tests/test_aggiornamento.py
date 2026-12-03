from types import SimpleNamespace

from fastapi.testclient import TestClient


def test_sistema_occupato_durante_aggiornamento(tmp_path, monkeypatch):
    import app.api as api
    monkeypatch.setenv("DATI_AZIENDA", str(tmp_path))
    ricaricato = []
    monkeypatch.setattr(api, "costruisci", lambda: ricaricato.append(1) or SimpleNamespace(extra={}))
    app = api.crea_app(componenti=SimpleNamespace(extra={}), frontend=None)
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        (tmp_path / "aggiornamento_in_corso.txt").write_text("alle 17:00", encoding="utf-8")
        r = c.post("/api/chat", json={"messaggio": "ciao"})
        assert r.status_code == 503 and "alle 17:00" in r.json()["detail"] and r.json()["occupato"]
        assert "Sistema occupato" in c.get("/documenti").text
        (tmp_path / "aggiornamento_in_corso.txt").unlink()
        c.get("/non-esiste")               # prima richiesta dopo la fine: ricarica tutto
        assert ricaricato == [1] and not app.state.in_pausa


def test_avvio_durante_aggiornamento(tmp_path, monkeypatch):
    import app.api as api
    monkeypatch.setenv("DATI_AZIENDA", str(tmp_path))
    (tmp_path / "aggiornamento_in_corso.txt").write_text("alle 17:00", encoding="utf-8")
    caricato = []
    monkeypatch.setattr(api, "costruisci", lambda: caricato.append(1) or SimpleNamespace(extra={}))
    app = api.crea_app(frontend=None)
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        assert caricato == [] and c.get("/documenti").status_code == 503
        (tmp_path / "aggiornamento_in_corso.txt").unlink()
        c.get("/non-esiste")
        assert caricato == [1]
