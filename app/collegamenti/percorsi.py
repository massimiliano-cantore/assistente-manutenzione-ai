"""Percorsi ortogonali dei fili sul foglio (A* su griglia), come negli schemi disegnati a mano:
- non attraversano i disegni dei prodotti;
- un filo non corre mai sopra un altro (incrociarsi ad angolo retto si può, sovrapporsi no);
- i fili dello stesso collegamento elettrico (stesso "nodo", es. tutti gli 0 V) si uniscono al tratto già
  disegnato con un pallino di giunzione, invece di tornare ognuno fino al morsetto;
- poche curve."""
from __future__ import annotations

import heapq

SOVRAPPOSIZIONE = 400      # correre sopra un filo di un altro nodo: quasi vietato
INCROCIO = 6               # incrociarne uno ad angolo retto: si può, ma meglio di no
CURVA = 4


class Griglia:
    def __init__(self, larghezza: float, altezza: float, passo: float = 6.0):
        self.passo = passo
        self.nx, self.ny = int(larghezza // passo) + 1, int(altezza // passo) + 1
        self.ostacoli: set[tuple[int, int]] = set()
        self.uso: dict[tuple[int, int], dict[str, set]] = {}      # cella -> {"H": {nodi}, "V": {nodi}}

    def cella(self, x: float, y: float) -> tuple[int, int]:
        i = min(max(int(round(x / self.passo)), 0), self.nx - 1)
        return i, min(max(int(round(y / self.passo)), 0), self.ny - 1)

    def punto(self, c: tuple[int, int]) -> tuple[float, float]:
        return c[0] * self.passo, c[1] * self.passo

    def blocca(self, x0: float, y0: float, x1: float, y1: float, margine: int = 1) -> None:
        a, b = self.cella(x0, y0), self.cella(x1, y1)
        for i in range(a[0] - margine, b[0] + margine + 1):
            for j in range(a[1] - margine, b[1] + margine + 1):
                self.ostacoli.add((i, j))

    def celle_nodo(self, nodo) -> set[tuple[int, int]]:
        return {c for c, u in self.uso.items() if nodo in u.get("H", set()) | u.get("V", set())}

    def _costo_cella(self, c, verso: str, nodo) -> int:
        u = self.uso.get(c)
        if not u:
            return 0
        stesso = u.get(verso, set())
        altro = u.get("V" if verso == "H" else "H", set())
        costo = 0
        if stesso - {nodo}:
            costo += SOVRAPPOSIZIONE
        if altro - {nodo}:
            costo += INCROCIO
        return costo

    def percorso(self, da: tuple[float, float], arrivi: set[tuple[int, int]], nodo=None) -> list[tuple[float, float]]:
        """Percorso dal punto 'da' alla più vicina delle celle 'arrivi'; registra le celle usate per il nodo."""
        s = self.cella(*da)
        inizio = (s, (0, 0))
        aperti = [(0, 0, inizio)]
        costo = {inizio: 0}
        padre: dict = {}
        arrivo = None

        def h(c):
            return min(abs(c[0] - t[0]) + abs(c[1] - t[1]) for t in arrivi)
        while aperti:
            _, g, stato = heapq.heappop(aperti)
            if g > costo.get(stato, 1e18):
                continue
            c, direz = stato
            if c in arrivi:
                arrivo = stato
                break
            for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (c[0] + d[0], c[1] + d[1])
                if not (0 <= n[0] < self.nx and 0 <= n[1] < self.ny) or (n in self.ostacoli and n not in arrivi):
                    continue
                verso = "H" if d[0] else "V"
                g2 = g + 1 + (CURVA if direz != (0, 0) and d != direz else 0) + self._costo_cella(n, verso, nodo)
                nuovo = (n, d)
                if g2 < costo.get(nuovo, 1e18):
                    costo[nuovo] = g2
                    padre[nuovo] = stato
                    heapq.heappush(aperti, (g2 + h(n), g2, nuovo))
        if arrivo is None:
            t = next(iter(arrivi))
            return [da, (self.punto(t)[0], da[1]), self.punto(t)]
        celle, stato = [], arrivo
        while True:
            celle.append(stato[0])
            if stato == inizio:
                break
            stato = padre[stato]
        celle.reverse()
        for a, b in zip(celle, celle[1:], strict=False):
            verso = "H" if a[1] == b[1] else "V"
            for c in (a, b):
                self.uso.setdefault(c, {"H": set(), "V": set()})[verso].add(nodo)
        pts = [self.punto(c) for c in celle]
        punti = [da, (pts[0][0], da[1])] + pts
        semplici = [punti[0]]
        for q in punti[1:]:
            if abs(q[0] - semplici[-1][0]) > .01 or abs(q[1] - semplici[-1][1]) > .01:
                semplici.append(q)
        angoli = [semplici[0]]
        for i in range(1, len(semplici) - 1):
            r, p, q = angoli[-1], semplici[i], semplici[i + 1]
            if not ((abs(r[0] - p[0]) < .01 and abs(p[0] - q[0]) < .01) or
                    (abs(r[1] - p[1]) < .01 and abs(p[1] - q[1]) < .01)):
                angoli.append(p)
        angoli.append(semplici[-1])
        return angoli
