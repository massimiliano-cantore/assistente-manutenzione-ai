"""Indice di tutti i documenti dei prodotti (DatiAzienda): ricerca per articolo, codice, particolare o parte di parola.

Per ogni file si salvano percorso, titolo, data, categoria (istruzioni / schemi / altri), prodotto (cartella di primo
livello) e il testo estratto (PDF, Word, Excel, testo). La ricerca usa SQLite FTS5 (libreria standard): parole
intere, inizio di parola e, sui nomi dei file, anche parti di parola. L'indice è incrementale: alla ricostruzione si
rileggono solo i file nuovi o modificati.

Le stesse idee di kb-parser (titolo, data normalizzata AAAA-MM-GG, estratto, decodifica dei testi), estese ai
formati dei documenti tecnici.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

log = logging.getLogger("documenti")

CARTELLE_ESCLUSE = {"storico", "firmware_analisi", ".cache", "__pycache__"}
FILE_ESCLUSI = {"thumbs.db", "desktop.ini", ".ds_store"}   # file di sistema di Windows/Mac, non documenti
TESTO_MAX = 200_000
PAGINE_PDF_MAX = 40
ISTRUZIONI = re.compile(r"(?i)istruz|manual|installaz|montaggio|uso e manut|guida|user.?guide|\bist[_ -]|libretto")
SCHEMI = re.compile(r"(?i)(^|[ _\-/])(sch|schema|schemi|schematic|elettric|asm)[ _\-.]|wiring|cablaggio|\.schdoc")
VERSIONE = re.compile(r"(?i)[ _\-.]*(rev|ver|vers|v)\.?[ _]?\d+([._]\d+)*[a-z]?\b|[ _\-]\(\d+\)$|[ _\-]copia$")
DATA_TESTO = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b|\b(\d{4})-(\d{2})-(\d{2})\b")


@dataclass
class Documento:
    percorso: str          # relativo alla radice, con '/'
    nome: str
    titolo: str
    data: str              # AAAA-MM-GG
    categoria: str         # istruzioni | schemi | altri
    prodotto: str
    gruppo: str            # stesso documento in versioni diverse
    estensione: str
    estratto: str


# --- estrazione del testo ---------------------------------------------------------------------------------------

def _testo_pdf(f: Path) -> str:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(f))
    try:
        parti = []
        for i in range(min(len(pdf), PAGINE_PDF_MAX)):
            pagina = pdf[i]
            tp = pagina.get_textpage()
            parti.append(tp.get_text_range())
            tp.close()
            pagina.close()
        return "\n".join(parti)
    finally:
        pdf.close()


def _testo_docx(f: Path) -> str:
    with zipfile.ZipFile(f) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    return re.sub(r"<[^>]+>", " ", xml.replace("</w:p>", "\n"))


def _testo_excel(f: Path) -> str:
    import pandas as pd
    fogli = pd.read_excel(f, sheet_name=None, header=None, dtype=str)
    righe = []
    for df in fogli.values():
        for r in df.fillna("").values.tolist():
            riga = " ".join(c for c in r if c and c.lower() != "nan")
            if riga.strip():
                righe.append(riga)
    return "\n".join(righe)


def _testo_semplice(f: Path) -> str:
    dati = f.read_bytes()[:2_000_000]
    if dati.startswith((b"\xff\xfe", b"\xfe\xff")):
        return dati.decode("utf-16", "replace")
    for cod in ("utf-8-sig", "cp1252"):
        try:
            return dati.decode(cod)
        except UnicodeDecodeError:
            pass
    return dati.decode("latin-1", "replace")


def _testo_odf(f: Path) -> str:
    """Documenti LibreOffice (odg, odt, ods, odp): il testo sta in content.xml dentro lo zip."""
    import zipfile
    with zipfile.ZipFile(f) as z:
        xml = z.read("content.xml").decode("utf-8", "replace")
    xml = re.sub(r"</text:(p|h)>|<text:line-break/>|<text:tab/>", "\n", xml)
    return re.sub(r"<[^>]+>", " ", xml).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")


def _testo_solidworks(f: Path) -> str:
    """Tavole, assiemi e particolari SolidWorks: codice, denominazione e righe della distinta."""
    from app.meccanica.solidworks import leggi
    sw = leggi(f)
    righe = [sw.codice, sw.denominazione, sw.proprieta.get("DATA", "")]
    righe += [f"{c} {d}" for c, d in zip(sw.distinta, sw.descrizioni, strict=False)] or sw.descrizioni
    return "\n".join(r for r in righe if r)


LETTORI = {".pdf": _testo_pdf, ".docx": _testo_docx, ".xlsx": _testo_excel, ".xls": _testo_excel,
           ".xlsm": _testo_excel, ".txt": _testo_semplice, ".md": _testo_semplice, ".csv": _testo_semplice,
           ".odg": _testo_odf, ".sldasm": _testo_solidworks, ".slddrw": _testo_solidworks,
           ".sldprt": _testo_solidworks, ".odt": _testo_odf, ".ods": _testo_odf, ".odp": _testo_odf}


def estrai_testo(f: Path) -> str:
    lettore = LETTORI.get(f.suffix.lower())
    if not lettore:
        return ""
    try:
        return re.sub(r"[ \t]+", " ", lettore(f))[:TESTO_MAX]
    except Exception as e:  # noqa: BLE001 - un file illeggibile si indicizza solo per nome
        log.info("testo non estratto da %s: %s", f.name, e)
        return ""


# --- metadati --------------------------------------------------------------------------------------------------

def data_scelta(testo: str, f: Path, cat: str) -> str:
    """La data scritta nel documento vale solo per gli schemi in PDF (il cartiglio); per BOM, fogli, istruzioni
    la prima data del testo è spesso un'altra cosa (date code di un componente, storico revisioni): si usa la
    data di modifica del file, la stessa di Esplora risorse."""
    if cat == "schemi" and f.suffix.lower() == ".pdf":
        return data_documento(testo, f)
    return datetime.fromtimestamp(f.stat().st_mtime).date().isoformat()


def data_documento(testo: str, f: Path) -> str:
    """Prima data valida nel testo (es. il cartiglio di uno schema), altrimenti la data di modifica del file."""
    oggi = date.today()
    for m in DATA_TESTO.finditer(testo[:5000]):
        try:
            d = date(int(m[3]), int(m[2]), int(m[1])) if m[1] else date(int(m[4]), int(m[5]), int(m[6]))
        except ValueError:
            continue
        if date(1990, 1, 1) <= d <= oggi:
            return d.isoformat()
    return datetime.fromtimestamp(f.stat().st_mtime).date().isoformat()


def titolo_documento(testo: str, f: Path) -> str:
    """Il nome del file è il titolo più affidabile per i documenti tecnici (i PDF hanno titoli interni vaghi);
    per i testi brevi senza nome parlante si usa la prima riga."""
    nome = re.sub(r"[_]+", " ", f.stem).strip()
    if f.suffix.lower() in (".txt", ".md") and testo.strip() and len(nome) < 4:
        return testo.strip().splitlines()[0][:120]
    return nome


def categoria(rel: str, testo: str, schemi_noti: set[str]) -> str:
    nome = rel.rsplit("/", 1)[-1]
    tabella = nome.lower().endswith((".xls", ".xlsx", ".xlsm", ".csv"))    # BOM e distinte: non sono schemi
    if rel in schemi_noti or (SCHEMI.search(nome) and not tabella):
        return "schemi"
    if ISTRUZIONI.search(rel):
        return "istruzioni"
    if rel.lower().endswith(".pdf") and re.search(r"(?i)ALTIUM PRJ|SchDoc|PcbDoc|SHEET:\s*\d+ of", testo[:20000]):
        return "schemi"
    return "altri"


def gruppo(nome: str) -> str:
    """Chiave che accomuna le versioni dello stesso documento: 'Istruzioni_EP_rev3.pdf' ~ 'Istruzioni EP v4.pdf'."""
    base = Path(nome).stem.lower()
    for _ in range(3):
        base = VERSIONE.sub("", base)
    base = re.sub(r"(?<![a-z0-9])(19|20)\d{2}([-_.]?\d{2}){0,2}(?![a-z0-9])", "", base)   # date nel nome
    return re.sub(r"[^a-z0-9]+", " ", base).strip()


# --- indice ----------------------------------------------------------------------------------------------------

VERSIONE_INDICE = 3


class IndiceDocumenti:
    def __init__(self, file_db: str | Path, radice: str | Path | None = None):
        """radice: cartella da indicizzare; se manca si usa quella registrata nell'indice."""
        # timeout: breve: se lo script di aggiornamento sta scrivendo si mostra subito "occupato"
        self.db = sqlite3.connect(str(file_db), check_same_thread=False, timeout=5)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS impostazioni(chiave TEXT PRIMARY KEY, valore TEXT);
            CREATE TABLE IF NOT EXISTS meta(percorso TEXT PRIMARY KEY, dimensione INTEGER, mtime REAL, nome TEXT,
                titolo TEXT, data TEXT, categoria TEXT, prodotto TEXT, gruppo TEXT, estensione TEXT, estratto TEXT);
            CREATE VIRTUAL TABLE IF NOT EXISTS testi USING fts5(percorso UNINDEXED, titolo, cartelle, testo,
                tokenize = "unicode61 remove_diacritics 2");
        """)
        registrata = self.db.execute("SELECT valore FROM impostazioni WHERE chiave='radice'").fetchone()
        if radice is None:
            if not registrata:
                raise ValueError("indice senza cartella registrata: ricostruiscilo con scripts.indicizza_documenti")
            radice = registrata[0]
        elif registrata and Path(registrata[0]).resolve() != Path(radice).resolve():
            self.db.executescript("DELETE FROM meta; DELETE FROM testi;")   # cambiata cartella: si riparte
        self.radice = Path(radice)
        self.semantica = None          # IndiceSemantico, collegato con attiva_semantica()
        self.interprete = None         # InterpreteDomande (AI), collegato all'avvio dell'assistente
        from app.documenti.tipi_appresi import TipiAppresi
        try:
            self.tipi_appresi = TipiAppresi(self.db)   # sigle dei file imparate (Sch_ = schema elettrico...)
        except sqlite3.OperationalError:
            self.tipi_appresi = None
        versione = self.db.execute("SELECT valore FROM impostazioni WHERE chiave='versione'").fetchone()
        if not versione or int(versione[0]) < VERSIONE_INDICE:   # file LibreOffice prima senza testo: si rileggono
            vecchi = [r[0] for r in self.db.execute(
                "SELECT percorso FROM meta WHERE estensione IN ('odg','odt','ods','odp')")]
            for v in vecchi:
                self.db.execute("DELETE FROM meta WHERE percorso=?", (v,))
                self.db.execute("DELETE FROM testi WHERE percorso=?", (v,))
            # versione 3: data di modifica del file per tutto tranne gli schemi PDF (senza rileggere i file)
            for perc, mtime, cat, est in self.db.execute(
                    "SELECT percorso, mtime, categoria, estensione FROM meta").fetchall():
                if not (cat == "schemi" and est == "pdf"):
                    self.db.execute("UPDATE meta SET data=? WHERE percorso=?",
                                    (datetime.fromtimestamp(mtime).date().isoformat(), perc))
            self.db.execute("INSERT OR REPLACE INTO impostazioni VALUES ('versione', ?)", (str(VERSIONE_INDICE),))
        if not registrata or registrata[0] != str(self.radice):
            self.db.execute("INSERT OR REPLACE INTO impostazioni VALUES ('radice', ?)", (str(self.radice),))
        self.db.commit()

    def aggiorna(self, schemi_noti: set[str] | None = None, avanzamento=None,
                 cartelle: list[str] | None = None) -> dict:
        """Indicizza i file nuovi o modificati e toglie quelli spariti.
        cartelle: sottocartelle della radice da indicizzare (le altre si saltano); None = tutta la radice."""
        schemi_noti = schemi_noti or set()
        salta_radice = (self.radice / "prodotti.yaml").exists()
        visti, nuovi, errori = set(), 0, 0
        presenti = {p: (d, m) for p, d, m in self.db.execute("SELECT percorso, dimensione, mtime FROM meta")}
        cartelle_abs = [self.radice] if cartelle is None else [self.radice / c for c in dict.fromkeys(cartelle)]
        self.registra_cartelle(cartelle_abs)
        base = self.radice.resolve()
        for c in cartelle_abs:
            for f in sorted(c.rglob("*")):
                rel_parti = f.relative_to(c).parts
                if not f.is_file() or any(p.startswith(".") or p in CARTELLE_ESCLUSE for p in rel_parti) \
                        or f.name.lower() in FILE_ESCLUSI or f.name.startswith("~$"):
                    continue
                if f.parent == self.radice and salta_radice:   # rapporti e configurazioni dell'assistente
                    continue
                try:      # dentro la cartella principale: percorso relativo; altrove: percorso completo
                    rel = f.resolve().relative_to(base).as_posix()
                except ValueError:
                    rel = f.resolve().as_posix()
                if rel in visti:
                    continue
                visti.add(rel)
                st = f.stat()
                if presenti.get(rel) == (st.st_size, st.st_mtime):
                    continue
                try:
                    self._indicizza(f, rel, st, schemi_noti)
                    nuovi += 1
                except Exception as e:  # noqa: BLE001
                    errori += 1
                    log.warning("non indicizzato %s: %s", rel, e)
                if avanzamento and nuovi % 200 == 0 and nuovi:
                    avanzamento(nuovi)
        spariti = set(presenti) - visti
        for p in spariti:
            self.db.execute("DELETE FROM meta WHERE percorso=?", (p,))
            self.db.execute("DELETE FROM testi WHERE percorso=?", (p,))
        self.db.commit()
        return {"documenti": len(visti), "indicizzati_ora": nuovi, "rimossi": len(spariti), "errori": errori}

    def registra_cartelle(self, cartelle: list[Path]) -> None:
        import json
        self.db.execute("INSERT OR REPLACE INTO impostazioni VALUES ('cartelle', ?)",
                        (json.dumps([str(Path(c).resolve()) for c in cartelle]),))

    def cartelle_consentite(self) -> list[Path]:
        """Cartelle i cui file si possono aprire dai link: la principale più quelle indicizzate."""
        import json
        r = self.db.execute("SELECT valore FROM impostazioni WHERE chiave='cartelle'").fetchone()
        return [self.radice.resolve()] + [Path(c) for c in (json.loads(r[0]) if r else [])]

    def file_di(self, percorso: str) -> Path | None:
        """File su disco per un percorso dell'indice, solo se sta in una cartella consentita."""
        p = Path(percorso)
        f = (p if p.is_absolute() else self.radice / p).resolve()
        if f.is_file() and any(c == f or c in f.parents for c in self.cartelle_consentite()):
            return f
        return None

    def _indicizza(self, f: Path, rel: str, st, schemi_noti: set[str]) -> None:
        testo = estrai_testo(f)
        prodotto = rel.split("/", 1)[0] if not Path(rel).is_absolute() else f.parent.name
        cat = categoria(rel, testo, schemi_noti)
        doc = Documento(rel, f.name, titolo_documento(testo, f), data_scelta(testo, f, cat),
                        cat, prodotto, gruppo(f.name), f.suffix.lower().lstrip("."),
                        re.sub(r"\s+", " ", testo[:400]).strip()[:200])
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (rel, st.st_size, st.st_mtime, doc.nome, doc.titolo, doc.data, doc.categoria, doc.prodotto,
                         doc.gruppo, doc.estensione, doc.estratto))
        self.db.execute("DELETE FROM testi WHERE percorso=?", (rel,))
        cartelle = " ".join(rel.split("/")[:-1])
        self.db.execute("INSERT INTO testi VALUES (?,?,?,?)", (rel, doc.titolo + " " + f.stem, cartelle, testo))

    # --- ricerca -----------------------------------------------------------------------------------------------
    @staticmethod
    def _query_fts(testo: str) -> str:
        """Ogni parola cercata deve comparire (anche come inizio di parola). '1407/1811' diventa la frase
        '1407 1811*'; i codici restano interi."""
        termini = []
        for parola in testo.split():
            pezzi = [p for p in re.split(r"[^\w]+", parola, flags=re.UNICODE) if p]
            if pezzi:
                termini.append('"' + " ".join(pezzi) + '"*')
        return " AND ".join(termini)

    def _con_termine(self, termine: str, limite: int = 2000) -> set[str]:
        """Documenti che contengono il termine (testo, titolo, cartelle) o lo hanno nel percorso."""
        out = set()
        q = self._query_fts(termine)
        if q:
            out |= {p for (p,) in self.db.execute("SELECT percorso FROM testi WHERE testi MATCH ? LIMIT ?",
                                                  (q, limite))}
        out |= {p for (p,) in self.db.execute("SELECT percorso FROM meta WHERE lower(percorso) LIKE ? LIMIT ?",
                                              (f"%{termine.lower()}%", limite))}
        return out

    def cerca_domanda(self, domanda: str, limite: int = 300) -> dict:
        """Ricerca da una frase ("trova lo schema di collegamento della 3560035 con la consolle 71012").
        Si tengono i documenti del tipo chiesto (schemi, istruzioni) che citano più codici della domanda: prima
        quelli con tutti i codici, altrimenti quelli con il maggior numero, avvisando quali mancano. Un codice con
        lettere finali (71010A) vale anche senza (71010). Gli elenchi (codici a barre, listini) si scartano."""
        d = interpreta_domanda(domanda)
        if self.interprete is not None:          # modello piccolo: capisce qualsiasi modo di chiedere
            try:
                d = self.interprete(domanda, d)
            except Exception as e:  # noqa: BLE001 - senza AI restano le regole
                log.warning("interpretazione della domanda non riuscita, uso le regole: %s", e)
        d.setdefault("parole_tipo", {})
        if not d["codici"] and not d["parole"]:
            return {**self.cerca(domanda, limite), "domanda": d}
        vuoto = {"istruzioni": [], "schemi": [], "altri": [], "totale": 0, "proposti": [], "domanda": d}
        per_codice, esatti = {}, {}
        for c in d["codici"]:
            trovati = self._con_termine(c)
            esatti[c] = set(trovati)
            base = re.sub(r"[A-Z]+$", "", c)
            if base != c and len(re.sub(r"\D", "", base)) >= 4:
                trovati |= self._con_termine(base)
            per_codice[c] = trovati
        per_parola = {w: self._con_termine(w) for w in d["parole"]}
        if per_codice:
            candidati = set().union(*per_codice.values())
        else:
            candidati = set.intersection(*per_parola.values()) if per_parola else set()
        if not candidati:
            return vuoto
        segnaposti = ",".join("?" * len(candidati))
        righe = self.db.execute(f"SELECT percorso, nome, titolo, data, categoria, prodotto, gruppo, estensione, "
                                f"estratto FROM meta WHERE percorso IN ({segnaposti})", list(candidati)).fetchall()
        docs = [dict(zip(("percorso", "nome", "titolo", "data", "categoria", "prodotto", "gruppo", "estensione",
                          "estratto"), r, strict=True)) for r in righe]
        testi = dict(self.db.execute(f"SELECT percorso, testo FROM testi WHERE percorso IN ({segnaposti})",
                                     list(candidati)).fetchall())
        for doc in docs:
            testo = testi.get(doc["percorso"], "") or ""
            nome = (doc["titolo"] + " " + doc["percorso"]).lower()
            # elenchi (codici a barre, listini, distinte di magazzino): tanti codici diversi, nessun legame col tipo
            doc["elenco"] = len(set(re.findall(r"\b\d{5,14}[a-z]?\b", testo.lower()))) > 40 or (
                doc["estensione"] in FOGLI and "codic" in nome)
            foglio = doc["estensione"] in FOGLI      # un foglio di calcolo non è uno schema né un manuale
            doc["tipo_appreso"] = self.tipi_appresi.tipo(doc["nome"]) if self.tipi_appresi else None
            doc["tipi_ok"] = [t for t in d["tipi"] if _del_tipo(t, doc, nome, testo, foglio, d["parole_tipo"].get(t))]
            doc["tipo_ok"] = bool(doc["tipi_ok"])
            doc["superato"] = any(p.lower() == "old" for p in doc["percorso"].split("/")[:-1])
            doc["codici_trovati"] = [c for c, v in per_codice.items() if doc["percorso"] in v]
            parole_ok = sum(doc["percorso"] in v for v in per_parola.values())
            nel_titolo = sum(w in nome for w in d["parole"])
            # 71010A: prima i documenti che hanno proprio 71010A (nel nome più che nel testo), poi quelli del 71010
            def ha(t: str, c: str) -> bool:
                return re.search(rf"(?<![0-9a-z]){re.escape(c.lower())}(?![0-9a-z])", t.lower()) is not None
            cartelle = "/".join(doc["percorso"].split("/")[:-1])
            nel_file = sum(ha(doc["nome"], c) for c in esatti)           # 71010A_istruzione_it.pdf
            nel_titolo_c = sum(ha(doc["titolo"], c) for c in esatti)
            nelle_cartelle = sum(ha(cartelle, c) for c in esatti)
            nel_testo = sum(doc["percorso"] in v for v in esatti.values())
            doc["codice_esatto"] = bool(nel_testo or nel_file)
            doc["punteggio"] = -(parole_ok * 2 + nel_titolo * 3 + nel_file * 20 + nel_titolo_c * 6
                                 + nelle_cartelle * 4 + nel_testo * 4)
        d["elenchi_esclusi"] = sum(x["elenco"] for x in docs)
        pool = [x for x in docs if not x["elenco"] and (x["tipo_ok"] or not d["tipo"])]
        d["altri_esclusi"] = sum(not x["elenco"] and not x["tipo_ok"] for x in docs) if d["tipo"] else 0
        if not pool:
            return vuoto
        massimo = max(len(x["codici_trovati"]) for x in pool)
        if per_codice:
            pool = [x for x in pool if len(x["codici_trovati"]) == massimo]
        d["tutti_i_codici"] = massimo == len(per_codice)
        d["codici_mancanti"] = [c for c in per_codice if not any(c in x["codici_trovati"] for x in pool)]
        pool.sort(key=lambda x: x["punteggio"])
        migliore = pool[0]["punteggio"]
        d["solo_codice_base"] = [c for c in esatti if re.sub(r"[A-Z]+$", "", c) != c
                                 and not any(x["percorso"] in esatti[c] for x in pool if x["punteggio"] == migliore)]
        # prima le versioni in uso, poi quelle nelle cartelle Old; a parità, la più recente
        def migliori(gruppo, quanti):
            if not gruppo:
                return []
            top = min(x["punteggio"] for x in gruppo)
            return sorted((x for x in gruppo if x["punteggio"] == top),
                          key=lambda x: (not x["superato"], x["data"], x["nome"]), reverse=True)[:quanti]
        if len(d["tipi"]) > 1:      # più tipi chiesti: i migliori di ciascuno, non solo del tipo più frequente
            proposti, visti = [], set()
            for t in d["tipi"]:
                for x in migliori([x for x in pool if t in x["tipi_ok"]], 5):
                    if x["percorso"] not in visti:
                        visti.add(x["percorso"])
                        proposti.append({**x, "tipo_doc": t})
            d["tipi_mancanti"] = [t for t in d["tipi"] if not any(t in x["tipi_ok"] for x in pool)]
            # un piano di montaggio spesso non nomina il prodotto (è un disegno): si cerca nelle stesse cartelle
            # dei documenti trovati per gli altri tipi (es. accanto allo schema elettrico Sch_00777E02_...)
            if d["tipi_mancanti"] and proposti and self.tipi_appresi:
                cartelle = {x["percorso"].rsplit("/", 1)[0] for x in proposti}
                for perc, nome, titolo, data in self.db.execute("SELECT percorso, nome, titolo, data FROM meta"):
                    t = self.tipi_appresi.tipo(nome)
                    if t in d["tipi_mancanti"] and perc.rsplit("/", 1)[0] in cartelle and perc not in visti:
                        visti.add(perc)
                        proposti.append({"percorso": perc, "nome": nome, "titolo": titolo, "data": data,
                                         "tipo_doc": t, "superato": "/old/" in perc.lower(),
                                         "nella_cartella_di": True})
                d["tipi_mancanti"] = [t for t in d["tipi_mancanti"] if not any(x["tipo_doc"] == t for x in proposti)]
        else:
            proposti = migliori(pool, 10)
        return {"istruzioni": self._ultime_versioni([x for x in pool if x["categoria"] == "istruzioni"]),
                "schemi": sorted((x for x in pool if x["categoria"] == "schemi"), key=lambda x: x["data"],
                                 reverse=True),
                "altri": sorted((x for x in pool if x["categoria"] == "altri"),
                                key=lambda x: (x["punteggio"], -int(x["data"].replace("-", "")))),
                "totale": len(pool), "proposti": proposti, "domanda": d}

    def testo(self, percorso: str, cerca: str = "", massimo: int = 7000) -> dict:
        """Testo di un documento indicizzato. Con 'cerca' si restituiscono i passaggi attorno alle parole
        cercate (codici, morsetti...), altrimenti l'inizio del documento."""
        r = self.db.execute("SELECT testo FROM testi WHERE percorso=?", (percorso,)).fetchone()
        m = self.db.execute("SELECT titolo, data, categoria, estensione FROM meta WHERE percorso=?",
                            (percorso,)).fetchone()
        if not r or not m:
            return {"errore": "documento non trovato nell'indice: usa il percorso dato da cerca_documenti"}
        t = re.sub(r"[ \t]+", " ", r[0] or "")
        out = {"titolo": m[0], "data": m[1], "categoria": m[2], "percorso": percorso, "caratteri": len(t)}
        if len(t.strip()) < 30:
            out["nota"] = ("il documento non ha testo leggibile (scansione o disegno): va aperto e guardato, "
                           "dai al tecnico il link")
            return out
        parole = [w for w in re.findall(r"[\w/.-]{3,}", cerca.lower())] if cerca else []
        if not parole:
            out["testo"] = t[:massimo]
            return out
        basso, finestre = t.lower(), []
        for w in parole:
            for mm in re.finditer(re.escape(w), basso):
                finestre.append((max(0, mm.start() - 400), min(len(t), mm.end() + 600)))
        finestre.sort()
        unite: list[list[int]] = []
        for a, b in finestre:
            if unite and a <= unite[-1][1]:
                unite[-1][1] = max(unite[-1][1], b)
            else:
                unite.append([a, b])
        pezzi, tot = [], 0
        for a, b in unite:
            if tot > massimo:
                break
            pezzi.append(t[a:b])
            tot += b - a
        out["passaggi"] = pezzi or [t[:massimo]]
        return out

    def cerca(self, testo: str, limite: int = 300) -> dict:
        testo = testo.strip()
        if not testo:
            return {"istruzioni": [], "schemi": [], "altri": [], "totale": 0}
        trovati: dict[str, float] = {}
        q = self._query_fts(testo)
        if q:
            for p, punteggio in self.db.execute(
                    "SELECT percorso, bm25(testi, 0, 10.0, 3.0, 1.0) FROM testi WHERE testi MATCH ? "
                    "ORDER BY 2 LIMIT ?", (q, limite)):
                trovati[p] = punteggio
        # parti di parola nel nome del file o nelle cartelle (es. '8003' dentro '2480035')
        simile = f"%{testo.lower()}%"
        for (p,) in self.db.execute("SELECT percorso FROM meta WHERE lower(percorso) LIKE ? LIMIT ?",
                                    (simile, limite)):
            trovati.setdefault(p, -100.0)
        if not trovati:
            return {"istruzioni": [], "schemi": [], "altri": [], "totale": 0}
        segnaposti = ",".join("?" * len(trovati))
        righe = self.db.execute(f"SELECT percorso, nome, titolo, data, categoria, prodotto, gruppo, estensione, "
                                f"estratto FROM meta WHERE percorso IN ({segnaposti})", list(trovati)).fetchall()
        docs = [dict(zip(("percorso", "nome", "titolo", "data", "categoria", "prodotto", "gruppo", "estensione",
                          "estratto"), r, strict=True)) for r in righe]
        for d in docs:
            d["punteggio"] = trovati[d["percorso"]]
        return {"istruzioni": self._ultime_versioni([d for d in docs if d["categoria"] == "istruzioni"]),
                "schemi": sorted((d for d in docs if d["categoria"] == "schemi"), key=lambda d: d["data"],
                                 reverse=True),
                "altri": sorted((d for d in docs if d["categoria"] == "altri"),
                                key=lambda d: (d["punteggio"], -int(d["data"].replace("-", "")))),
                "totale": len(docs)}

    @staticmethod
    def _ultime_versioni(docs: list[dict]) -> list[dict]:
        """Per ogni documento di istruzioni la versione più recente, con le precedenti a parte."""
        gruppi: dict[tuple, list[dict]] = {}
        for d in docs:
            gruppi.setdefault((d["prodotto"], d["gruppo"]), []).append(d)
        out = []
        for versioni in gruppi.values():
            versioni.sort(key=lambda d: (d["data"], d["nome"]), reverse=True)
            out.append({**versioni[0], "versioni_precedenti": versioni[1:]})
        return sorted(out, key=lambda d: d["data"], reverse=True)

    def statistiche(self) -> dict:
        per = dict(self.db.execute("SELECT categoria, COUNT(*) FROM meta GROUP BY categoria").fetchall())
        return {"documenti": sum(per.values()), **per}

    # --- ricerca ibrida -----------------------------------------------------------------------------------------
    def attiva_semantica(self, embedder) -> bool:
        """Collega il livello semantico se è stato costruito con questo modello. Senza, la ricerca resta esatta."""
        from app.documenti.semantica import IndiceSemantico
        s = IndiceSemantico(self.db, embedder)
        self.semantica = s if s.disponibile() else None
        return self.semantica is not None

    def cerca_auto(self, testo: str, modo: str | None = None, limite: int = 300) -> dict:
        """Ricerca con il modo scelto in automatico (o forzato dal tecnico): esatta, semantica o ibrida.
        - esatta: la ricerca di sempre (FTS5, codici e parole);
        - ibrida con codici: i documenti devono contenere i codici, il significato serve a ordinarli;
          se nessun documento contiene i codici si mostrano quelli più vicini per significato, avvisando;
        - semantica: significato, con un piccolo peso alle parole esatte.
        Ogni documento porta 'trovato_per' (esatto, significato, entrambi) e, se trovato per significato, il
        passaggio più vicino alla domanda."""
        from app.ricerca import fondi, scegli_modo
        from app.ricerca.modo import alternativa
        testo = testo.strip()
        scelta = scegli_modo(testo, modo)
        esatta = self.cerca_domanda(testo, limite) if e_domanda(testo) else self.cerca(testo, limite)
        info = {**scelta.dict(), "semantica_disponibile": self.semantica is not None,
                "alternativa": alternativa(scelta)}
        if scelta.modo == "esatta" or self.semantica is None or not testo:
            if scelta.modo != "esatta" and self.semantica is None:
                info.update(modo="esatta", motivo="la ricerca per significato non è attiva (si costruisce con "
                                                  "scripts.indicizza_documenti)")
            for gruppo_docs in (esatta["istruzioni"], esatta["schemi"], esatta["altri"]):
                for d in gruppo_docs:
                    d["trovato_per"] = "esatto"
            return {**esatta, "ricerca": info}
        ordine_esatto = [d["percorso"] for d in esatta.get("proposti", [])] + [
            d["percorso"] for d in sorted(esatta["istruzioni"] + esatta["schemi"] + esatta["altri"],
                                          key=lambda d: d.get("punteggio", 0))]
        ammessi = None
        if scelta.codici and ordine_esatto:   # i codici sono un vincolo: il significato ordina, non allarga
            ammessi = set(ordine_esatto)
        elif scelta.codici:
            info["motivo"] = ("nessun documento contiene " + ", ".join(scelta.codici[:3]) +
                              ": mostrati i più vicini per significato")
            info["codici_assenti"] = True
        semantici = self.semantica.cerca(testo, limite=min(limite, 80), ammessi=ammessi)
        passaggi = {r["percorso"]: r["passaggio"] for r in semantici}
        fusi = fondi(ordine_esatto, [r["percorso"] for r in semantici], scelta, limite)
        if not fusi:
            return {**esatta, "ricerca": info}
        rango = {f["id"]: n for n, f in enumerate(fusi)}
        segnaposti = ",".join("?" * len(fusi))
        righe = self.db.execute(f"SELECT percorso, nome, titolo, data, categoria, prodotto, gruppo, estensione, "
                                f"estratto FROM meta WHERE percorso IN ({segnaposti})", list(rango)).fetchall()
        docs = [dict(zip(("percorso", "nome", "titolo", "data", "categoria", "prodotto", "gruppo", "estensione",
                          "estratto"), r, strict=True)) for r in righe]
        per_percorso = {f["id"]: f for f in fusi}
        for d in docs:
            f = per_percorso[d["percorso"]]
            d.update(punteggio=-f["punteggio"], trovato_per=f["trovato_per"], passaggio=passaggi.get(d["percorso"], ""))
        docs.sort(key=lambda d: rango[d["percorso"]])
        istruzioni = sorted(self._ultime_versioni([d for d in docs if d["categoria"] == "istruzioni"]),
                            key=lambda d: rango[d["percorso"]])
        out = {"istruzioni": istruzioni, "schemi": [d for d in docs if d["categoria"] == "schemi"],
               "altri": [d for d in docs if d["categoria"] == "altri"], "totale": len(docs),
               "proposti": docs[:5], "ricerca": info}
        if esatta.get("proposti") and (esatta.get("domanda") or {}).get("tipi"):
            # tipi chiesti (schema elettrico, piano di montaggio...): la risposta resta quella per tipo, il
            # significato ordina solo gli elenchi sotto (altrimenti una "procedura di collaudo" passa davanti)
            out["proposti"] = [{**x, "passaggio": passaggi.get(x["percorso"], x.get("passaggio", ""))}
                               for x in esatta["proposti"]]
        if "domanda" in esatta:
            out["domanda"] = esatta["domanda"]
        return out


# --- domande in linguaggio naturale -----------------------------------------------------------------------------

PAROLE_VUOTE = set("""trova trovami cerca cercami cercare dammi dai mostra mostrami fammi vedere voglio vorrei serve
servono mi ci si il lo la i gli le un uno una di del dello della dei degli delle da dal dallo dalla dai dagli dalle
in nel nello nella nei negli nelle con col coi su sul sullo sulla sui sugli sulle per tra fra a al allo alla ai agli
alle e ed o od che chi cosa quale quali dove come c è e' ha hanno sono c'è tutti tutte tutto ogni anche
trovo trovare trovarlo trovarla sta stanno si può posso devo prendo prendere scaricare recuperare dov
dov'è dov'e
documento documenti file articolo articoli codice prodotto modello per favore grazie""".split())
TIPI_DOCUMENTO = {
    "schemi": re.compile(r"^(schem|elettric|collegament|cablagg|wiring|circuit|layout|sch$)"),
    "istruzioni": re.compile(r"^(istruz|manual|montagg|installaz|guida|uso$|procedur|libretto)"),
    # 'firwmare': refuso presente nei nomi di alcune cartelle
    "firmware": re.compile(r"^(firmware|firwmare|fw$|hex$|programmazion|software|binari)"),
}
# il firmware si riconosce dall'estensione: un .hex non ha testo e spesso sta in "Programmazione Schede"
ESTENSIONI_FIRMWARE = {"hex", "ihx", "bin", "elf", "axf", "s19", "srec", "mot"}
# come riconoscere nel nome o nelle prime righe un documento del tipo chiesto, anche se non è nella categoria
TIPI_DOCUMENTO_NOME = {
    "schemi": re.compile(r"schem|collegament|cablagg|wiring|morsett"),
    "istruzioni": re.compile(r"istruz|manual|montagg|installaz|guida|libretto|procedur"),
}
# nel testo servono espressioni precise ("elettrico" da solo c'è anche in "Elettropistone")
TIPI_DOCUMENTO_TESTO = {
    "schemi": re.compile(r"schema (elettrico|di collegamento|dei collegamenti|di cablaggio)|cablaggio|wiring diagram|"
                         r"morsettiera"),
    "istruzioni": re.compile(r"istruzioni (di|per)|manuale (d'uso|di|per)|installazione|montaggio"),
}
# circuito elettrico della scheda (schema Altium) e schema di collegamento tra prodotti
CIRCUITO_NOME = re.compile(r"(^|[ _\-./])(sch|schematic|schematico|circuito|elettrico)([ _\-.]|$)|\.schdoc$")
CIRCUITO_TESTO = re.compile(r"(?i)ALTIUM PRJ|SchDoc|PcbDoc|SHEET:\s*\d+ of")
MONTAGGIO_NOME = re.compile(r"piano|assembl|montaggio comp|serigraf|layout|placement|pick|disposizion|"
                            r"(^|[ _\-.])(asm|mont|top|bot|bottom)([ _\-.]|$)")
MONTAGGIO_TESTO = re.compile(r"(?i)assembly drawing|assembly top|assembly bottom|top overlay|bottom overlay|"
                             r"pick ?(and|&|n) ?place|piano di montaggio|serigrafia")
COLLEGAMENTO_NOME = re.compile(r"collegament|cablagg|wiring|morsett|connession")
FOGLI = {"xls", "xlsx", "xlsm", "ods", "csv"}
CODICE = re.compile(r"^[\w./-]*\d[\w./-]*$")


def _parola_in(p: str, t: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", t) is not None


def _del_tipo(t: str, doc: dict, nome: str, testo: str, foglio: bool, parole: dict | None = None) -> bool:
    """Il documento è del tipo t? (istruzioni, schemi, circuiti, collegamenti, montaggio, firmware, oppure un
    tipo nuovo "altro:..." riconosciuto dalle parole suggerite dall'interprete)"""
    appreso = doc.get("tipo_appreso")
    if appreso and t in ("circuiti", "montaggio", "collegamenti", "istruzioni", "firmware"):
        return appreso == t                  # imparato dai file dell'azienda: vale più delle regole
    if appreso and t.startswith("altro:") and appreso in t:
        return True
    if parole:
        if any(_parola_in(p, nome) for p in parole.get("nome", [])):
            return True
        if any(p in testo[:8000].lower() for p in parole.get("testo", []) if len(p) > 5):
            return True
    if t.startswith("altro:"):
        return _parola_in(t[6:], nome)
    if t == "firmware":
        return (doc["estensione"] or "").lower() in ESTENSIONI_FIRMWARE
    if t == "montaggio":        # piano di montaggio della scheda (disposizione componenti, serigrafia)
        return not foglio and bool(MONTAGGIO_NOME.search(doc["nome"].lower()) or MONTAGGIO_TESTO.search(testo[:20000]))
    if t in ("circuiti", "collegamenti"):
        # il circuito elettrico della scheda (Altium, schematic) o lo schema di collegamento tra prodotti
        schema = doc["categoria"] == "schemi" or bool(
            not foglio and (TIPI_DOCUMENTO_NOME["schemi"].search(nome)
                            or TIPI_DOCUMENTO_TESTO["schemi"].search(testo[:5000].lower())))
        circuito = bool(CIRCUITO_NOME.search(doc["nome"].lower()) or CIRCUITO_TESTO.search(testo[:20000]))
        collegamento = bool(COLLEGAMENTO_NOME.search(nome) or " + " in doc["nome"])
        montaggio = bool(MONTAGGIO_NOME.search(doc["nome"].lower()))
        if t == "circuiti":
            return schema and circuito and not collegamento and not montaggio
        return schema and (collegamento or not circuito) and not montaggio
    rx_nome, rx_testo = TIPI_DOCUMENTO_NOME.get(t), TIPI_DOCUMENTO_TESTO.get(t)
    if t == "istruzioni" and MONTAGGIO_NOME.search(doc["nome"].lower()) and not rx_nome.search(doc["nome"].lower()):
        return False            # un piano di montaggio non è un manuale
    return doc["categoria"] == t or bool(not foglio and rx_nome and (
        rx_nome.search(nome) or rx_testo.search(testo[:5000].lower())))


def interpreta_domanda(testo: str) -> dict:
    """Da una frase ricava codici (parole con cifre, es. 3560035, 71012, SP112A), parole utili e tipo di
    documento chiesto (schemi o istruzioni). Niente AI: veloce e gratis anche per i colleghi."""
    codici, parole, tipo = [], [], None
    for w in re.findall(r"[\w./'-]+", testo.lower()):
        w = w.strip(".'-")
        if not w or w in PAROLE_VUOTE:
            continue
        if CODICE.match(w) and len(re.sub(r"\D", "", w)) >= 3:
            codici.append(w.upper())
            continue
        for t, rx in TIPI_DOCUMENTO.items():
            if rx.match(w):
                tipo = tipo or t
        if any(rx.match(w) for rx in TIPI_DOCUMENTO.values()):  # dice cosa cercare, non è da trovare nel file
            continue
        if len(w) > 2:
            parole.append(w)
    # tipi chiesti, anche più di uno: "circuiti elettrici e piani di montaggio della 71010"
    t = testo.lower()
    tipi = []
    if re.search(r"\b((pian|schem)\w* di montaggio|montaggio (dei )?componenti|assembly|serigrafi\w*|pick ?and ?place|"
                 r"disposizione (dei )?componenti|layout)\b", t):
        tipi.append("montaggio")
        t = re.sub(r"(pian|schem)\w* di montaggio|montaggio (dei )?componenti", " ", t)
    if re.search(r"\b(collegament\w*|cablagg\w*|wiring|morsett\w*|connession\w*|collegare)\b", t):
        tipi.append("collegamenti")
    circuito = r"\b(circuit\w*|schematic\w*|altium|sch)\b" if tipi[-1:] == ["collegamenti"] else \
        r"\b(circuit\w*|elettric[oi]|schematic\w*|altium|sch)\b"     # "collegamento elettrico" è un collegamento
    if re.search(circuito, t):
        tipi.append("circuiti")
    if re.search(r"\b(istruz\w*|manual\w*|montaggio|installaz\w*|guida|libretto|procedur\w*)\b", t):
        tipi.append("istruzioni")
    if tipo == "firmware":
        tipi.append("firmware")
    if not tipi and tipo:
        tipi = [tipo]
    tipo = tipi[0] if tipi else None
    return {"codici": list(dict.fromkeys(codici)), "parole": list(dict.fromkeys(parole)), "tipo": tipo,
            "tipi": tipi}


def e_domanda(testo: str) -> bool:
    """Frase (almeno tre parole, o due con una parola vuota tipo 'della') invece di un codice o una parola.
    Anche "firmware 28300": un tipo di documento con un codice va trattato come domanda."""
    parole = re.findall(r"[\w'-]+", testo.lower())
    if len(parole) >= 3 or any(w in PAROLE_VUOTE for w in parole):
        return True
    d = interpreta_domanda(testo)
    return bool(d["tipo"] and d["codici"])


def schemi_da_prodotti_yaml(radice: Path, radice_indice: Path | None = None) -> set[str]:
    """I PDF che lo scanner ha riconosciuto come schemi Altium sono schemi con certezza.
    Percorsi resi relativi a radice_indice (la cartella indicizzata), se diversa da quella di prodotti.yaml."""
    import yaml
    f = radice / "prodotti.yaml"
    if not f.exists():
        return set()
    conf = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    rel = {str(v[k]).replace("\\", "/") for v in conf.get("schede", []) for k in ("netlist", "disegno") if v.get(k)}
    if radice_indice is None or Path(radice_indice).resolve() == Path(radice).resolve():
        return rel
    out, base = set(), Path(radice_indice).resolve()
    for r in rel:
        try:
            out.add((Path(radice) / r).resolve().relative_to(base).as_posix())
        except ValueError:
            pass
    return out


def leggi_elenco_cartelle(file: Path, radice: Path) -> list[str]:
    """Una sottocartella per riga (relativa alla radice o percorso completo); # per i commenti.
    Restituisce i percorsi validi (relativi alla radice, o completi se altrove); avvisa per quelli inesistenti."""
    out = []
    for riga in file.read_text(encoding="utf-8-sig").splitlines():
        riga = riga.split("#", 1)[0].strip().strip('"').rstrip("\\/")
        if not riga:
            continue
        c = Path(riga)
        c = c if c.is_absolute() else radice / c
        if not c.is_dir():
            log.warning("cartella non trovata, saltata: %s (cercata in %s)", riga, c)
            continue
        try:
            out.append(c.resolve().relative_to(radice.resolve()).as_posix())
        except ValueError:
            out.append(str(c.resolve()))      # cartella in un'altra posizione: percorso completo
    return out
