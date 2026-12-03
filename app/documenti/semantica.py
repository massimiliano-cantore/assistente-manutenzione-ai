"""Livello semantico dell'indice documenti: pezzi di testo con il loro vettore, nello stesso file SQLite.

La ricerca per parole esatte resta quella di FTS5 (indice.py); questo modulo aggiunge la ricerca per significato,
usata dalla ricerca ibrida (IndiceDocumenti.cerca_auto). I vettori si calcolano in locale (fastembed su CPU): i
documenti non escono dall'azienda. Si costruisce con scripts.indicizza_documenti dopo l'indice delle parole e, come
quello, rilegge solo i documenti nuovi o modificati.

Con qualche migliaio di documenti (decine di migliaia di pezzi) la ricerca si fa in memoria con numpy, senza un
server di database vettoriale: una moltiplicazione di matrici, pochi millisecondi.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import threading

import numpy as np

from app.rag.embedder import Embedder

log = logging.getLogger(__name__)
PEZZO = 700            # caratteri per pezzo
SOVRAPPOSIZIONE = 120
PEZZI_MAX = 40         # per documento: i primi ~28.000 caratteri (istruzioni e note stanno quasi sempre qui)
LOTTO = 64
SOGLIA_RELATIVA = 0.6  # si scartano i documenti molto meno vicini del migliore: la semantica trova sempre "qualcosa"


def pezzi_di(titolo: str, testo: str) -> list[str]:
    """Il titolo è sempre il primo pezzo (anche per scansioni e disegni senza testo); poi il testo a finestre."""
    t = re.sub(r"\s+", " ", testo or "").strip()
    out = [titolo.strip() or "(senza titolo)"]
    if len(t) < 30:
        return out
    passo = PEZZO - SOVRAPPOSIZIONE
    for i in range(0, len(t), passo):
        out.append(t[i:i + PEZZO])
        if len(out) > PEZZI_MAX or i + PEZZO >= len(t):
            break
    return out


class IndiceSemantico:
    def __init__(self, db: sqlite3.Connection, embedder: Embedder):
        self.db, self.embedder = db, embedder
        self._blocco = threading.Lock()
        self._matrice: np.ndarray | None = None
        self._chiavi: list[tuple[str, int]] = []
        crea_tabelle(db)

    # --- costruzione -----------------------------------------------------------------------------------------
    def aggiorna(self, avanzamento=None) -> dict:
        """Calcola i vettori dei documenti nuovi o modificati, toglie quelli spariti. Se cambia il modello di
        embedding si ricalcola tutto (vettori di modelli diversi non sono confrontabili)."""
        nome = self.embedder.nome
        prima = modello_usato(self.db)
        da_adattare = not nome.startswith("fastembed")   # TF-IDF: va adattato sul testo, quindi si rifà tutto
        if prima != nome or da_adattare:
            self.db.executescript("DELETE FROM pezzi; DELETE FROM pezzi_doc;")
        self.db.execute("INSERT OR REPLACE INTO impostazioni VALUES ('modello_semantico', ?)", (nome,))
        meta = {p: m for p, m in self.db.execute("SELECT percorso, mtime FROM meta")}
        fatti = {p: m for p, m in self.db.execute("SELECT percorso, mtime FROM pezzi_doc")}
        spariti = [p for p in fatti if p not in meta]
        for p in spariti:
            self.db.execute("DELETE FROM pezzi WHERE percorso=?", (p,))
            self.db.execute("DELETE FROM pezzi_doc WHERE percorso=?", (p,))
        nuovi = [p for p, m in meta.items() if fatti.get(p) != m]
        lavoro: list[tuple[str, int, str]] = []
        for p in nuovi:
            self.db.execute("DELETE FROM pezzi WHERE percorso=?", (p,))
            titolo, testo = self.db.execute(
                "SELECT m.titolo || ' ' || m.nome, t.testo FROM meta m JOIN testi t USING(percorso) "
                "WHERE m.percorso=?", (p,)).fetchone() or ("", "")
            lavoro += [(p, i, s) for i, s in enumerate(pezzi_di(titolo, testo))]
        if da_adattare and lavoro:
            self.embedder.adatta([s for _, _, s in lavoro])
        for a in range(0, len(lavoro), LOTTO):
            lotto = lavoro[a:a + LOTTO]
            vettori = self.embedder.documenti([s for _, _, s in lotto])
            for (p, i, s), v in zip(lotto, vettori, strict=True):
                self.db.execute("INSERT OR REPLACE INTO pezzi VALUES (?,?,?,?)",
                                (p, i, s, np.asarray(v, dtype=np.float32).tobytes()))
            if avanzamento and (a // LOTTO) % 20 == 0:
                avanzamento(min(a + LOTTO, len(lavoro)), len(lavoro))
        for p in nuovi:
            self.db.execute("INSERT OR REPLACE INTO pezzi_doc VALUES (?,?)", (p, meta[p]))
        self.db.commit()
        self._matrice = None
        return {"documenti": len(nuovi), "pezzi": len(lavoro), "rimossi": len(spariti)}

    # --- ricerca ---------------------------------------------------------------------------------------------
    def _carica(self) -> None:
        with self._blocco:
            if self._matrice is not None:
                return
            righe = self.db.execute("SELECT percorso, n, vettore FROM pezzi").fetchall()
            self._chiavi = [(p, n) for p, n, _ in righe]
            if not righe:
                self._matrice = np.zeros((0, 1), dtype=np.float32)
                return
            m = np.vstack([np.frombuffer(v, dtype=np.float32) for _, _, v in righe])
            self._matrice = m / (np.linalg.norm(m, axis=1, keepdims=True) + 1e-9)

    def disponibile(self) -> bool:
        return modello_usato(self.db) == self.embedder.nome and \
            self.db.execute("SELECT 1 FROM pezzi LIMIT 1").fetchone() is not None

    def cerca(self, testo: str, limite: int = 60, ammessi: set[str] | None = None) -> list[dict]:
        """Documenti più vicini per significato: per ogni documento il pezzo migliore (passaggio da mostrare)."""
        self._carica()
        if not len(self._chiavi):
            return []
        q = np.asarray(self.embedder.query(testo), dtype=np.float32)
        q /= np.linalg.norm(q) + 1e-9
        sim = self._matrice @ q
        migliori: dict[str, tuple[float, int]] = {}
        for idx in np.argsort(-sim)[: limite * 8]:
            p, n = self._chiavi[idx]
            if (ammessi is None or p in ammessi) and p not in migliori:
                migliori[p] = (float(sim[idx]), n)
            if len(migliori) >= limite:
                break
        if migliori:
            meglio = max(s for s, _ in migliori.values())
            migliori = {p: v for p, v in migliori.items() if v[0] >= meglio * SOGLIA_RELATIVA}
        out = []
        for p, (s, n) in migliori.items():
            r = self.db.execute("SELECT testo FROM pezzi WHERE percorso=? AND n=?", (p, n)).fetchone()
            out.append({"percorso": p, "similarita": round(s, 3),
                        "passaggio": (r[0] if r and n > 0 else "")[:320]})
        return out


def crea_tabelle(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS pezzi(percorso TEXT, n INTEGER, testo TEXT, vettore BLOB, PRIMARY KEY(percorso, n));
        CREATE TABLE IF NOT EXISTS pezzi_doc(percorso TEXT PRIMARY KEY, mtime REAL);
    """)


def modello_usato(db: sqlite3.Connection) -> str | None:
    r = db.execute("SELECT valore FROM impostazioni WHERE chiave='modello_semantico'").fetchone()
    return r[0] if r else None


def collega_da_config(indice, cfg) -> bool:
    """Attiva la ricerca per significato sull'indice documenti, se è stata costruita. Il modello di embedding si
    carica solo in quel caso (all'avvio senza livello semantico non si scarica nulla)."""
    if not modello_usato(indice.db):
        return False
    from app.rag.embedder import crea_embedder
    try:
        ok = indice.attiva_semantica(crea_embedder(cfg.embedder, cfg.modello_embedding))
    except Exception as e:  # noqa: BLE001 - la ricerca esatta continua a funzionare
        log.warning("ricerca per significato non attivata: %s", e)
        return False
    if not ok:
        log.warning("livello semantico costruito con %s, configurazione %s: ricostruiscilo con "
                    "scripts.indicizza_documenti", modello_usato(indice.db), cfg.modello_embedding)
    return ok
