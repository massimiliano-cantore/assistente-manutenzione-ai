"""Ricerca ibrida: scelta automatica del modo, fusione RRF, BM25, knowledge base e indice documenti."""
import dataclasses
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.documenti.indice import IndiceDocumenti
from app.documenti.semantica import IndiceSemantico, collega_da_config, pezzi_di
from app.rag.embedder import TfidfEmbedder
from app.ricerca import fondi, scegli_modo
from app.ricerca.bm25 import BM25
from tests.test_documenti import _archivio


# --- scelta del modo -----------------------------------------------------------------------------------------------
def test_codici_soli_ricerca_esatta():
    for q in ("SCA4660", "3560035", "U5", "1407/1811", "cerca il 40806"):
        s = scegli_modo(q)
        assert s.modo == "esatta", q
        assert s.peso_semantico == 0


def test_descrizione_ricerca_per_significato():
    s = scegli_modo("la serratura scatta ma non apre")
    assert s.modo == "semantica" and not s.codici and s.peso_semantico > s.peso_esatto


def test_codice_e_descrizione_ibrida():
    s = scegli_modo("SCA4660 il relè non chiude")
    assert s.modo == "ibrida" and s.codici == ["SCA4660"] and "relè" in s.parole


def test_parola_singola_ibrida():
    assert scegli_modo("nottolino").modo == "ibrida"


def test_domande_da_calcolare_vanno_all_agente():
    assert scegli_modo("quante volte si è guastato il SCA4660 nel 2025").serve_agente
    assert scegli_modo("quali articoli usano il relè RL12").serve_agente
    assert scegli_modo("da dove arriva il segnale al pin 3 di U5").serve_agente
    assert not scegli_modo("la serratura non apre").serve_agente


def test_scelta_del_tecnico_vince():
    s = scegli_modo("SCA4660", forzato="semantica")
    assert s.modo == "semantica" and s.scelto_da == "tecnico"


def test_fusione_rrf_pesata():
    ibrida = scegli_modo("SCA4660 non chiude")
    f = fondi(["a", "b", "c"], ["c", "d"], ibrida)
    assert f[0]["id"] == "c" and f[0]["trovato_per"] == "entrambi"     # in tutte e due le liste
    assert {x["id"]: x["trovato_per"] for x in f}["d"] == "significato"
    esatta = scegli_modo("SCA4660")
    assert [x["id"] for x in fondi(["a", "b"], ["z"], esatta)] == ["a", "b"]   # peso zero al significato


def test_bm25_codici_interi():
    b = BM25(["sostituire il ricambio SCA4660", "sostituire la molla", "relè SCA4661 bruciato"])
    assert b.classifica("SCA4660") == [0]
    assert b.classifica("sostituire")[:2] == [0, 1] or b.classifica("sostituire")[:2] == [1, 0]


# --- knowledge base (manuali) --------------------------------------------------------------------------------------
def test_manuali_codice_ricambio(kb):
    r = kb.cerca_manuali("RUO7702")
    assert r[0]["id"] == "serratura#il-motore-gira-ma-il-catenaccio-non-si-muove"
    assert r[0]["modo"] == "esatta" and r[0]["trovato_per"] == "esatto"


def test_manuali_codice_e_sintomo(kb):
    r = kb.cerca_manuali("BOB5510 il badge si legge solo da vicinissimo")
    # BOB5510 compare in due sezioni del lettore: il sintomo decide quale va più in alto
    assert "lettore#il-lettore-legge-solo-a-distanza-ravvicinata" in [x["id"] for x in r[:2]]
    assert all(x["id"].startswith("lettore#") for x in r[:2]) and r[0]["modo"] == "ibrida"


def test_manuali_modo_vettoriale_per_confronto(kb):
    r = kb.cerca_manuali("la porta resta chiusa", modo="vettoriale")
    assert r and all(x["trovato_per"] == "significato" for x in r)


def test_manuali_codice_inesistente_ripiega_sul_significato(kb):
    assert kb.cerca_manuali("ZZZ9999 la centralina non si accende")   # il codice non c'è: conta la descrizione


# --- indice documenti ----------------------------------------------------------------------------------------------
def _indice(tmp_path: Path) -> IndiceDocumenti:
    r = _archivio(tmp_path)
    ix = IndiceDocumenti(tmp_path / "i.db", r)
    ix.aggiorna()
    emb = TfidfEmbedder(dim=16)
    IndiceSemantico(ix.db, emb).aggiorna()
    assert ix.attiva_semantica(emb)
    return ix


def test_pezzi_titolo_sempre_presente():
    assert pezzi_di("Schema X", "") == ["Schema X"]
    p = pezzi_di("Manuale", "parola " * 400)
    assert p[0] == "Manuale" and len(p) > 2 and all(len(x) <= 700 for x in p[1:])


def test_documenti_codice_ricerca_esatta(tmp_path):
    j = _indice(tmp_path).cerca_auto("2480035")
    assert j["ricerca"]["modo"] == "esatta"
    assert j["istruzioni"] and all(d["trovato_per"] == "esatto" for d in j["istruzioni"] + j["schemi"])


def test_documenti_trova_per_significato_quello_che_le_parole_esatte_perdono(tmp_path):
    ix = _indice(tmp_path)
    domanda = "va ingrassato il nottolino della serratura"
    assert ix.cerca_auto(domanda, modo="esatta")["totale"] == 0     # 'serratura' non compare: l'AND fallisce
    j = ix.cerca_auto(domanda)
    assert j["ricerca"]["modo"] == "semantica"
    primo = j["proposti"][0]
    assert primo["percorso"].endswith("note varie.md")
    assert primo["trovato_per"] in ("significato", "entrambi") and "nottolino" in primo["passaggio"]


def test_documenti_codice_assente_avvisa(tmp_path):
    j = _indice(tmp_path).cerca_auto("9999999 nottolino da ingrassare")
    assert j["ricerca"].get("codici_assenti") and j["totale"] > 0


def test_documenti_codici_restano_un_vincolo(tmp_path):
    j = _indice(tmp_path).cerca_auto("SP112A schema della scheda")
    assert j["ricerca"]["modo"] == "ibrida"
    tutti = j["istruzioni"] + j["schemi"] + j["altri"]
    assert tutti and all(d["trovato_per"] != "significato" for d in tutti)   # tutti contengono SP112A


def test_documenti_senza_livello_semantico_resta_esatta(tmp_path):
    r = _archivio(tmp_path)
    ix = IndiceDocumenti(tmp_path / "i.db", r)
    ix.aggiorna()
    j = ix.cerca_auto("la serratura non apre")
    assert j["ricerca"]["modo"] == "esatta" and not j["ricerca"]["semantica_disponibile"]


def test_semantica_incrementale_e_documenti_rimossi(tmp_path):
    ix = _indice(tmp_path)
    n = ix.db.execute("SELECT COUNT(DISTINCT percorso) FROM pezzi").fetchone()[0]
    assert n == 6
    (ix.radice / "Arca" / "note varie.md").unlink()
    ix.aggiorna()
    r = IndiceSemantico(ix.db, TfidfEmbedder(dim=16)).aggiorna()
    assert ix.db.execute("SELECT COUNT(DISTINCT percorso) FROM pezzi").fetchone()[0] == 5
    assert r["documenti"] == 5   # TF-IDF si riadatta sempre: rifà tutto (fastembed solo i nuovi)


def test_collega_da_config_senza_livello_non_carica_modelli(tmp_path, cfg):
    r = _archivio(tmp_path)
    ix = IndiceDocumenti(tmp_path / "i.db", r)
    ix.aggiorna()
    assert collega_da_config(ix, cfg) is False and ix.semantica is None


def test_api_ricerca_con_modo(tmp_path: Path, cfg):
    from app.api import crea_app
    r = _archivio(tmp_path)
    ix = IndiceDocumenti(r / "indice_documenti.db", r)
    ix.aggiorna()
    c = SimpleNamespace(cfg=dataclasses.replace(cfg, dati_azienda=r), extra={"indice_documenti": ix})
    emb = TfidfEmbedder(dim=16)
    IndiceSemantico(ix.db, emb).aggiorna()
    ix.attiva_semantica(emb)
    with TestClient(crea_app(componenti=c, frontend=None)) as cl:
        j = cl.get("/api/documenti/cerca", params={"q": "va ingrassato il nottolino della serratura"}).json()
        assert j["ricerca"]["modo"] == "semantica" and j["ricerca"]["alternativa"] == "esatta"
        j = cl.get("/api/documenti/cerca", params={"q": "nottolino", "modo": "esatta"}).json()
        assert j["ricerca"]["modo"] == "esatta" and j["ricerca"]["scelto_da"] == "tecnico"
        j = cl.get("/api/documenti/cerca", params={"q": "nottolino", "modo": "inventato"}).json()
        assert j["ricerca"]["scelto_da"] == "automatico"
        assert "cerca invece" in cl.get("/documenti").text


# --- firmware: il caso "dove trovo il firmware della 283?" -----------------------------------------------------------
def _archivio_firmware(tmp: Path) -> Path:
    r = tmp / "DatiAzienda"
    base = r / "Gate - Legion seriale 02" / "28300 Gate Lock Motorizzato"
    princ = base / "Programmazione Schede" / "Scheda circuito principale"
    (princ / "Old").mkdir(parents=True)
    (base / "Programmazione Schede" / "Scheda Circuito Motore").mkdir(parents=True)
    hexdati = ":020000040800F2\n:00000001FF\n"
    (princ / "01830_v01_05_04.hex").write_text(hexdati)
    (princ / "Old" / "01830_v01_05_03.hex").write_text(hexdati)
    (base / "Programmazione Schede" / "Scheda Circuito Motore" / "01830_v01_01_00.hex").write_text(hexdati)
    istruzioni = "Istruzioni: per aggiornare il firmware della 28300 usare il programmatore ST-Link"
    (base / "Istruzioni programmazione 283xx.txt").write_text(istruzioni, "utf-8")
    (r / "datasheet").mkdir()
    (r / "datasheet" / "PIC24 datasheet.txt").write_text("firmware bootloader 2830 pagine", "utf-8")
    return r


def test_firmware_della_283(tmp_path):
    r = _archivio_firmware(tmp_path)
    ix = IndiceDocumenti(tmp_path / "i.db", r)
    ix.aggiorna()
    for domanda in ("dove trovo il firmware della 283?", "firmware 28300", "fw 28300", "dov'è il firmware del 28300"):
        j = ix.cerca_auto(domanda)
        assert j["domanda"]["tipo"] == "firmware", domanda
        nomi = [Path(d["percorso"]).name for d in j["proposti"]]
        assert nomi[:2] == ["01830_v01_05_04.hex", "01830_v01_01_00.hex"] or \
            nomi[:2] == ["01830_v01_01_00.hex", "01830_v01_05_04.hex"], (domanda, nomi)
        assert nomi[-1] == "01830_v01_05_03.hex" and j["proposti"][-1]["superato"]   # la versione Old in fondo
        assert all(n.endswith(".hex") for n in nomi)          # né il datasheet né le istruzioni


def test_catalogo_firmware_per_articolo_abbreviato():
    from app.elettrico.catalogo import Catalogo
    c = Catalogo({}, [], None, {}, {})
    cartella = "Gate/28300 Gate Lock Motorizzato/Programmazione Schede"
    c.binari = [{"file": f"{cartella}/A/01830_v01_05_04.hex", "scheda": "OPR053"},
                {"file": f"{cartella}/B/01830_v01_01_00.hex", "scheda": None},
                {"file": "Altro/12830 Prodotto/fw.hex", "scheda": None}]
    assert len(c.cerca_firmware("283")) == 2                  # '283' vale come inizio di '28300', non dentro '12830'
    assert len(c.cerca_firmware("28300")) == 2
    assert len(c.cerca_firmware("opr053")) == 1               # sigla della scheda
    assert c.cerca_firmware("999") == []


def test_correzione_a_mano_scheda_del_firmware(tmp_path):
    from app.elettrico.catalogo import Catalogo
    (tmp_path / "firmware_schede.yaml").write_text(
        '"28300 Gate Lock Motorizzato/Programmazione Schede/Scheda Circuito Motore": OPR051\n', "utf-8")
    c = Catalogo({}, [], tmp_path, {}, {})
    motore = {"file": "Gate/28300 Gate Lock Motorizzato/Programmazione Schede/Scheda Circuito Motore/01830_v01.hex",
              "scheda": "OPR053"}
    principale = {"file": "Gate/28300 Gate Lock Motorizzato/Programmazione Schede/Scheda circuito principale/01830.hex",
                  "scheda": "OPR053"}
    c.binari, c.firmware = [motore, principale], {"OPR053": [motore, principale]}
    assert c.applica_correzioni_firmware() == 1
    assert motore["scheda"] == "OPR051" and c.firmware["OPR051"] == [motore] and c.firmware["OPR053"] == [principale]
    assert [b["scheda"] for b in c.cerca_firmware("283")] == ["OPR051", "OPR053"]
