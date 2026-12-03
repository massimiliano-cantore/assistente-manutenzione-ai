"""BM25 in memoria per raccolte piccole (sezioni dei manuali, profili dei casi): la parte "parole esatte" della
ricerca ibrida della knowledge base. Per i documenti aziendali la stessa funzione la fa SQLite FTS5.

I codici restano interi ('SCA4660', '1407/1811' -> '1407', '1811'), minuscole e senza accenti.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

from app.ricerca.modo import PAROLE_VUOTE


def parole(testo: str) -> list[str]:
    t = unicodedata.normalize("NFKD", testo.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return [w for w in re.findall(r"[a-z0-9]+", t) if w not in PAROLE_VUOTE and (len(w) > 1 or w.isdigit())]


class BM25:
    def __init__(self, testi: list[str], k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.doc = [Counter(parole(t)) for t in testi]
        self.lung = [sum(c.values()) for c in self.doc]
        self.media = (sum(self.lung) / len(self.lung)) if self.lung else 0.0
        df = Counter(w for c in self.doc for w in c)
        n = len(self.doc)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

    def punteggi(self, domanda: str) -> list[float]:
        q = parole(domanda)
        out = []
        for c, lung in zip(self.doc, self.lung, strict=True):
            s = 0.0
            for w in q:
                f = c.get(w)
                if f:
                    norma = 1 - self.b + self.b * lung / (self.media or 1)
                    s += self.idf[w] * f * (self.k1 + 1) / (f + self.k1 * norma)
            out.append(s)
        return out

    def classifica(self, domanda: str, ammessi: set[int] | None = None) -> list[int]:
        """Indici dei documenti che contengono almeno una parola della domanda, dal più pertinente."""
        p = self.punteggi(domanda)
        return [i for i in sorted(range(len(p)), key=lambda i: -p[i]) if p[i] > 0 and (ammessi is None or i in ammessi)]
