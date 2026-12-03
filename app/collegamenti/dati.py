"""Raccolta dei dati di partenza per uno schema di collegamento: morsetti e connettori dei prodotti l'azienda
(dagli schemi), passaggi dei documenti che citano i prodotti (istruzioni, schemi di collegamento esistenti)."""
from __future__ import annotations

import re

CONNETTORE = re.compile(r"^(J|CN|CON|X|M|MS|TB|K|P|MOR|CONN)\d", re.I)


def connettori_scheda(scheda) -> list[dict]:
    """Connettori e morsettiere di una scheda con, per ogni pin, il nome del segnale (net)."""
    pin_net: dict[str, str] = {}
    for net, pins in scheda.nets.items():
        for p in pins:
            pin_net[p] = net
    out = []
    for c in scheda.componenti.values():
        if not CONNETTORE.match(c.designator) and "connett" not in c.descrizione.lower() \
                and "morsett" not in c.descrizione.lower():
            continue
        pins = sorted(c.pin, key=lambda x: (len(x), x))
        out.append({"connettore": c.designator, "descrizione": c.descrizione or c.valore,
                    "pin": [{"pin": p, "segnale": pin_net.get(f"{c.designator}-{p}", "")} for p in pins][:40]})
    return out[:25]


def dati_prodotto(codice: str, storico=None, catalogo=None, indice=None) -> dict:
    """Quello che il sistema sa di un prodotto: schede e connettori (se è un prodotto l'azienda documentato) e
    passaggi dei documenti che lo citano. Se non trova niente probabilmente è di un altro produttore."""
    out: dict = {"codice": codice, "schede": [], "documenti": []}
    prodotti = []
    if storico is not None:
        try:
            prodotti = storico.prodotto_per(codice).get("prodotti", [])
        except Exception:  # noqa: BLE001
            prodotti = []
    if catalogo is not None:
        schede = []
        for p in prodotti:
            schede += p.get("schede", []) if isinstance(p, dict) else []
        if not schede:          # codice scheda diretto (es. OPR030) o nome prodotto nel catalogo
            schede = [s for s in catalogo.schede if codice.lower() in s.lower()]
            for p in catalogo.prodotti:
                if codice.lower() in p.nome.lower():
                    schede += p.schede
        for s in dict.fromkeys(schede):
            try:
                sc = catalogo.scheda(s)
            except KeyError:
                continue
            out["schede"].append({"scheda": sc.codice, "nome": sc.nome, "connettori": connettori_scheda(sc)})
        out["prodotto"] = [p.get("nome") if isinstance(p, dict) else str(p) for p in prodotti]
    if indice is not None:
        r = indice.cerca(codice, limite=40)
        docs = r.get("istruzioni", [])[:3] + r.get("schemi", [])[:3] + r.get("altri", [])[:2]
        for d in docs:
            t = indice.testo(d["percorso"], f"{codice} morsett collegament aliment")
            pezzi = t.get("passaggi") or ([t["testo"]] if t.get("testo") else [])
            if pezzi:
                out["documenti"].append({"titolo": d["titolo"], "percorso": d["percorso"],
                                         "passaggi": " … ".join(pezzi)[:2500]})
    out["documentato"] = bool(out["schede"] or out["documenti"])
    return out
