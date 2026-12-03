"""Cause di guasto segnalate dai tecnici durante le conversazioni.

Ogni volta che un tecnico dice di aver trovato la causa di un problema, si aggiunge una riga a
<DatiAzienda>/conoscenza/cause_tecnici.jsonl. Le segnalazioni con la stessa causa sullo stesso prodotto si
contano insieme ("citazioni"): una causa sbagliata viene citata poche volte e finisce in fondo, una vera sale.
Sotto una soglia di citazioni la causa viene proposta lo stesso ma come "non ancora certa". La soglia non è
fissa: è la mediana di quante volte si ripetono le cause già note (componenti sostituiti e cause annotate
nelle schede di riparazione, più le cause dei tecnici citate almeno due volte), con un minimo di 3.
"""
from __future__ import annotations

import json
import math
import re
import statistics
from datetime import datetime
from pathlib import Path

VUOTE = {"il", "lo", "la", "i", "gli", "le", "un", "una", "uno", "di", "del", "della", "dei", "delle", "da", "in",
         "con", "su", "per", "tra", "e", "o", "a", "al", "alla", "che", "non", "era", "è", "ha", "sul", "sulla",
         "nel", "nella", "causa", "problema", "guasto"}


def parole(t: str) -> set[str]:
    """Parole significative, accorciate a 6 lettere per unire singolare/plurale (condensatore/condensatori)."""
    return {w[:6] for w in re.findall(r"[a-zà-ù0-9]+", str(t).lower()) if w not in VUOTE and len(w) > 1}


def simili(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def norma_prodotto(p: str) -> str:
    return " ".join(str(p).upper().replace(".", " ").split())


class CauseTecnici:
    def __init__(self, cartella: Path, storico=None):
        self.file = Path(cartella) / "conoscenza" / "cause_tecnici.jsonl"
        self.storico = storico
        self.voci: list[dict] = []
        if self.file.exists():
            for riga in self.file.read_text(encoding="utf-8").splitlines():
                try:
                    self.voci.append(json.loads(riga))
                except json.JSONDecodeError:
                    continue

    def registra(self, prodotto: str, sintomo: str, causa: str, soluzione: str = "", tecnico: str = "") -> dict:
        v = {"data": datetime.now().strftime("%Y-%m-%d %H:%M"), "prodotto": norma_prodotto(prodotto),
             "sintomo": sintomo.strip(), "causa": causa.strip(), "soluzione": soluzione.strip(),
             "tecnico": tecnico.strip()}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with self.file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
        self.voci.append(v)
        g = next(g for g in self.gruppi() if v in g["voci"])
        return {"salvata": True, "citazioni_di_questa_causa": g["citazioni"], "soglia": self.soglia(),
                "certa": g["citazioni"] >= self.soglia()}

    def gruppi(self) -> list[dict]:
        """Segnalazioni raggruppate per prodotto e causa simile (stesse parole per almeno metà)."""
        gruppi: list[dict] = []
        for v in self.voci:
            pc = parole(v["causa"])
            for g in gruppi:
                if g["prodotto"] == v["prodotto"] and simili(g["parole"], pc) >= 0.5:
                    g["voci"].append(v)
                    break
            else:
                gruppi.append({"prodotto": v["prodotto"], "parole": pc, "voci": [v]})
        for g in gruppi:
            g["citazioni"] = len(g["voci"])
        return gruppi

    def soglia(self) -> int:
        conteggi = [g["citazioni"] for g in self.gruppi() if g["citazioni"] >= 2]
        if self.storico is not None:
            prodotti = {r.prodotto or r.articolo for r in self.storico.riparazioni if r.prodotto or r.articolo}
            for p in prodotti:
                s = self.storico.statistiche(prodotto=p) if p else {}
                conteggi += [n for _, n in s.get("componenti_piu_sostituiti", []) + s.get("cause_annotate", [])
                             if n >= 2]
        return max(3, math.ceil(statistics.median(conteggi))) if conteggi else 3

    def cerca(self, prodotto: str = "", sintomo: str = "", massimo: int = 8) -> dict:
        prod, ps, soglia = norma_prodotto(prodotto), parole(sintomo), self.soglia()
        risultati = []
        for g in self.gruppi():
            if prod and prod not in g["prodotto"] and g["prodotto"] not in prod:
                continue
            somiglianza = max((simili(ps, parole(v["sintomo"])) for v in g["voci"]), default=0) if ps else 1
            if ps and somiglianza == 0:
                continue
            ultima = max(g["voci"], key=lambda v: v["data"])
            risultati.append({
                "prodotto": g["prodotto"], "causa": ultima["causa"],
                "soluzione": next((v["soluzione"] for v in reversed(g["voci"]) if v["soluzione"]), ""),
                "sintomi": sorted({v["sintomo"] for v in g["voci"]})[:4],
                "citazioni": g["citazioni"], "certa": g["citazioni"] >= soglia,
                "tecnici": sorted({v["tecnico"] for v in g["voci"] if v["tecnico"]}),
                "ultima_volta": ultima["data"],
                "_punteggio": somiglianza * math.log(1 + g["citazioni"])})
        risultati.sort(key=lambda r: -r["_punteggio"])
        for r in risultati:
            r.pop("_punteggio")
        return {"soglia_citazioni_per_essere_certa": soglia, "cause": risultati[:massimo]}
