import json

from app.collegamenti.genera import controlla, estrai_json, genera

SCHEMA = {
    "titolo": "Consolle 76612 - Elettroserratura XYZ 24V",
    "dispositivi": [
        {"id": "A", "nome": "Consolle 76612", "produttore": "l'azienda", "morsetti": [
            {"nome": "+12V", "tensione": "12Vdc", "tipo": "alimentazione"},
            {"nome": "GND", "tensione": "0V", "tipo": "massa"},
            {"nome": "OUT1", "tensione": "12Vdc", "tipo": "uscita"}]},
        {"id": "K1", "nome": "Relè", "aggiunto": True, "specifiche": "bobina 12Vdc, contatto 5A",
         "morsetti": [{"nome": "A1", "tensione": "12Vdc"}, {"nome": "A2"}, {"nome": "COM"}, {"nome": "NO"}]},
        {"id": "B", "nome": "Elettroserratura XYZ", "produttore": "Altro", "morsetti": [
            {"nome": "+", "tensione": "24Vdc"}, {"nome": "-"}]},
    ],
    "collegamenti": [
        {"da": "A:OUT1", "a": "K1:A1", "segnale": "comando", "filo": "giallo 0,5 mm²", "fonte": "schema",
         "verificato": True},
        {"da": "K1:A2", "a": "A:GND", "segnale": "massa", "filo": "nero 0,5 mm²", "fonte": "schema"},
        {"da": "K1:NO", "a": "B:+", "segnale": "24V", "filo": "rosso 1 mm²", "fonte": "manuale", "verificato": False},
        {"da": "A:+12V", "a": "B:+", "segnale": "sbagliato", "filo": "rosso"},
    ],
    "note": ["Alimentatore 24V separato"], "fonti": [{"titolo": "Manuale XYZ", "url": "https://esempio.it/xyz.pdf"}],
}


def test_controlli():
    avvisi = controlla(SCHEMA)
    assert any("Tensioni diverse" in a for a in avvisi)
    assert any("Da verificare" in a for a in avvisi)


def test_estrai_json_ultimo_oggetto():
    testo = "Ho cercato il manuale... {\"x\": 1} ecco lo schema:\n" + json.dumps(SCHEMA)
    assert estrai_json(testo)["titolo"].startswith("Consolle")


def test_genera_pdf(tmp_path):
    class Finto:
        def invoke(self, _):
            class R:
                content = [{"type": "text", "text": "fatto\n" + json.dumps(SCHEMA)}]
            return R()
    r = genera("76612", "XYZ", "", {"documentato": True}, {"documentato": False}, Finto(), tmp_path)
    pdf = tmp_path / r["pdf"]
    assert pdf.exists() and pdf.stat().st_size > 2000
    assert r["componenti_aggiunti"][0].startswith("K1")
    from pypdf import PdfReader
    assert len(PdfReader(str(pdf)).pages) >= 2


def _odg(percorso, png):
    import zipfile
    contenuto = """<?xml version="1.0"?><office:document-content
 xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:xlink="http://www.w3.org/1999/xlink">
<office:body><office:drawing><draw:page>
<draw:frame svg:x="2cm" svg:y="2cm" svg:width="4cm" svg:height="3cm">
<draw:image xlink:href="Pictures/a.png"/></draw:frame>
<draw:line svg:x1="5.9cm" svg:y1="4cm" svg:x2="12cm" svg:y2="4cm"/>
<draw:frame svg:x="2cm" svg:y="5.3cm" svg:width="4cm" svg:height="0.6cm"><draw:text-box>
<text:p>Alimentatore Art. 09320</text:p></draw:text-box></draw:frame>
</draw:page></office:drawing></office:body></office:document-content>"""
    with zipfile.ZipFile(percorso, "w") as z:
        z.writestr("content.xml", contenuto)
        z.writestr("Pictures/a.png", png)


def test_libreria_e_impaginazione(tmp_path):
    import io

    from PIL import Image

    from app.collegamenti.disegno import disegna
    from app.collegamenti.libreria import Libreria, costruisci
    buf = io.BytesIO()
    Image.new("RGB", (200, 150), "white").save(buf, "PNG")
    (tmp_path / "schemi").mkdir()
    _odg(tmp_path / "schemi" / "prova.odg", buf.getvalue())
    r = costruisci([tmp_path / "schemi"], tmp_path / "lib")
    assert r["disegni"] == 1 and r["con_codice"] == 1 and r["con_morsetti"] == 1
    voce = Libreria(tmp_path / "lib").trova("09320", "Alimentatore")
    assert voce and abs(voce["ancore"][0][0] - 0.975) < 0.01 and voce["dim_cm"] == [4.0, 3.0]
    schema = {"titolo": "Prova", "dispositivi": [
        {"id": "A", "nome": "Alimentatore", "codice": "09320", "morsetti": [{"nome": "+"}, {"nome": "-"}],
         "disegno": {"file": voce["file"], "ancore": voce["ancore"], "dim_cm": voce["dim_cm"], "mappa": {"+": 0}}},
        {"id": "B", "nome": "Relè", "tipo": "rele", "morsetti": [{"nome": "A1"}, {"nome": "A2"}]}],
        "collegamenti": [{"da": "A:+", "a": "B:A1"}, {"da": "A:-", "a": "B:A2"}]}
    disegna(schema, tmp_path / "s.pdf")
    assert (tmp_path / "s.pdf").stat().st_size > 2000


def test_json_spezzato_dalle_citazioni_e_riprova(tmp_path):
    from app.collegamenti.genera import _testo
    pezzi = json.dumps(SCHEMA)
    class R:
        content = [{"type": "text", "text": "cercato.\n" + pezzi[:100]},
                   {"type": "web_search_tool_result", "content": []},
                   {"type": "text", "text": pezzi[100:]}]
    assert estrai_json(_testo(R()))["titolo"]
    assert estrai_json('```json\n{"dispositivi": [], "collegamenti": [],}\n```') == {"dispositivi": [],
                                                                                       "collegamenti": []}

    class Rotto:
        n = 0

        def invoke(self, _):
            Rotto.n += 1

            class X:
                content = "niente JSON" if Rotto.n == 1 else json.dumps(SCHEMA)
            return X()
    r = genera("a", "b", "", {"documentato": False}, {"documentato": False}, Rotto(), tmp_path)
    assert r["collegamenti"] == 4 and Rotto.n == 2


def test_approvazione_e_odg(tmp_path):
    import json
    import zipfile

    from app.collegamenti.approva import approva, trova_approvato
    schema = {"titolo": "Prova", "prodotti": ["71010A", "18100"], "stato": "BOZZA",
              "dispositivi": [{"id": "A", "nome": "Centrale", "morsetti": [{"nome": "+"}]},
                              {"id": "B", "nome": "Magnete", "morsetti": [{"nome": "+"}]}],
              "collegamenti": [{"da": "A:+", "a": "B:+", "filo": "rosso"}]}
    (tmp_path / "bozze").mkdir()
    (tmp_path / "bozze" / "s1.json").write_text(json.dumps(schema), encoding="utf-8")
    r = approva(tmp_path, "s1", "Mario")
    assert "APPROVATO" in r["stato"]
    odg = tmp_path / "approvati" / "s1.odg"
    assert (tmp_path / "approvati" / "s1.pdf").is_file() and odg.is_file()
    with zipfile.ZipFile(odg) as z:
        assert z.read("mimetype") == b"application/vnd.oasis.opendocument.graphics"
        assert "Mario" in z.read("content.xml").decode()
    assert trova_approvato(tmp_path, "18100", "71010a")["nome"] == "s1"
    assert trova_approvato(tmp_path, "18100", "99999") is None
