"""Il sistema impara da solo che cos'è ogni tipo di file dell'azienda.

Ogni azienda nomina i file a modo suo: da l'azienda "Sch_00777E02_..." è lo schema elettrico, ma il piano di
montaggio può chiamarsi "Ass_", "Mon_", "Top_"... Invece di scrivere a mano le sigle, durante l'aggiornamento
degli indici si raggruppano i file per "firma" (la sigla iniziale del nome + l'estensione, es. "ass*.pdf") e si
fa classificare ogni gruppo a un modello piccolo, guardando alcuni nomi di esempio e l'inizio del loro testo.
Si classifica una volta sola per firma (poche centinaia di gruppi: pochi centesimi), poi solo le firme nuove.

Il risultato sta nella tabella tipi_appresi dell'indice e la ricerca lo usa per decidere se un documento è un
circuito elettrico, un piano di montaggio, un'istruzione...
"""
from __future__ import annotations

import json
import re
from collections import defaultdict

TIPI = ("circuiti", "montaggio", "collegamenti", "istruzioni", "firmware", "distinta", "collaudo", "foto",
        "certificati", "commerciale", "altro")
MINIMO_FILE = 3

PROMPT = """Classifica gruppi di file tecnici di un'azienda di elettronica e serrature. Ogni gruppo ha la stessa
sigla iniziale nel nome. Per ogni gruppo scegli il tipo tra:
circuiti (schema elettrico della scheda, es. Altium SCH), montaggio (piano di montaggio / disposizione componenti
/ serigrafia / assembly), collegamenti (schema di collegamento tra prodotti, cablaggio), istruzioni (manuali e
istruzioni per il cliente), firmware, distinta (BOM, elenco componenti), collaudo (procedure e test di collaudo),
foto, certificati (dichiarazioni CE, certificazioni), commerciale (listini, cataloghi, offerte), altro.
Se il gruppo è misto o non si capisce, usa "altro".

{gruppi}

Rispondi SOLO con JSON: {{"<firma>": "<tipo>", ...}}"""


def firma(nome: str) -> str | None:
    """Sigla iniziale del nome + estensione: 'Sch_00777E02_71010B.PDF' -> 'sch*.pdf'."""
    m = re.match(r"([a-zA-Z]{2,8})[ _\-.]", nome)
    est = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
    return f"{m.group(1).lower()}*.{est}" if m else None


class TipiAppresi:
    def __init__(self, db):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS tipi_appresi(firma TEXT PRIMARY KEY, tipo TEXT, esempi TEXT)")
        self.mappa = dict(db.execute("SELECT firma, tipo FROM tipi_appresi"))

    def tipo(self, nome_file: str) -> str | None:
        f = firma(nome_file)
        t = self.mappa.get(f) if f else None
        return None if t in (None, "altro") else t

    def impara(self, llm, avanzamento=print, per_chiamata: int = 25) -> int:
        gruppi = defaultdict(list)
        for _perc, nome, estratto in self.db.execute("SELECT percorso, nome, estratto FROM meta"):
            f = firma(nome)
            if f and f not in self.mappa:
                gruppi[f].append((nome, (estratto or "")[:200]))
        nuovi = {f: v for f, v in gruppi.items() if len(v) >= MINIMO_FILE}
        if not nuovi:
            return 0
        firme = sorted(nuovi, key=lambda f: -len(nuovi[f]))
        imparati = 0
        for i in range(0, len(firme), per_chiamata):
            blocco = firme[i:i + per_chiamata]
            testo = "\n\n".join(
                f"GRUPPO {f} ({len(nuovi[f])} file). Esempi:\n" + "\n".join(
                    f"- {n} | {' '.join(e.split())[:160]}" for n, e in nuovi[f][:5]) for f in blocco)
            r = llm.invoke(PROMPT.format(gruppi=testo))
            contenuto = r.content if isinstance(r.content, str) else "".join(
                b.get("text", "") for b in r.content if isinstance(b, dict))
            m = re.search(r"\{.*\}", contenuto, re.S)
            risposta = json.loads(m.group(0), strict=False) if m else {}
            for f in blocco:
                t = str(risposta.get(f, "altro")).lower()
                t = t if t in TIPI else "altro"
                esempi = json.dumps([n for n, _ in nuovi[f][:3]], ensure_ascii=False)
                self.db.execute("INSERT OR REPLACE INTO tipi_appresi VALUES (?, ?, ?)", (f, t, esempi))
                self.mappa[f] = t
                imparati += 1
            self.db.commit()
            avanzamento(f"  ... {imparati}/{len(firme)} tipi di file imparati")
        return imparati

    def elenco(self) -> list[tuple[str, str, str]]:
        return list(self.db.execute("SELECT firma, tipo, esempi FROM tipi_appresi ORDER BY tipo, firma"))
