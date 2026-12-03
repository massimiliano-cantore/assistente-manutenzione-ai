"""Valutazione del recupero: hit@k e MRR sulle domande di valutazioni/domande_rag.yaml, confrontando la ricerca
solo per vettori (quella di prima) con la ricerca ibrida a scelta automatica, in totale e per tipo di domanda.

Non usa l'LLM: è deterministica, veloce e gratuita, quindi gira a ogni push nella CI.
Uso: python -m valutazioni.valuta_rag            (embedder dalla configurazione)
     EMBEDDER=tfidf python -m valutazioni.valuta_rag
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

from app.config import carica_config
from app.dati import ArchivioResi
from app.rag.indice import KnowledgeBase
from valutazioni.comune import salva_report, verifica_soglia


def valuta(kb: KnowledgeBase, domande: list[dict], k: int, modo: str | None) -> dict:
    """hit@k e MRR, in totale e per tipo di domanda (descrizione, codice, misto)."""
    per_tipo: dict[str, list] = {}
    dettaglio = []
    for d in domande:
        r = kb.cerca_manuali(d["domanda"], k=k, modo=modo)
        trovati = [x["id"] for x in r]
        pos = trovati.index(d["attesa"]) + 1 if d["attesa"] in trovati else None
        per_tipo.setdefault(d.get("tipo", "descrizione"), []).append(pos)
        dettaglio.append({**d, "trovati": trovati, "posizione": pos, "modo_scelto": r[0]["modo"] if r else None})

    def misura(pos: list) -> dict:
        return {"domande": len(pos), "hit": round(sum(p is not None for p in pos) / len(pos), 3),
                "mrr": round(sum(1 / p for p in pos if p) / len(pos), 3)}
    tutte = [p for v in per_tipo.values() for p in v]
    return {"totale": misura(tutte), **{t: misura(v) for t, v in per_tipo.items()}, "dettaglio": dettaglio}


def main() -> None:
    cfg = carica_config()
    kb = KnowledgeBase(cfg, ArchivioResi(cfg.db_resi))
    domande = yaml.safe_load((Path(__file__).parent / "domande_rag.yaml").read_text(encoding="utf-8"))
    k = cfg.top_k
    prima = valuta(kb, domande, k, "vettoriale")   # solo vettori (ricerca precedente)
    ora = valuta(kb, domande, k, None)             # ibrida con scelta automatica del modo
    for d in ora["dettaglio"]:
        print(f"{'OK' if d['posizione'] else 'NO'} [{d['posizione'] or '-'}] ({d['modo_scelto']}) {d['domanda']}")
    righe = [("totale", "tutte le domande")] + [(t, t) for t in ("descrizione", "codice", "misto") if t in ora]
    print(f"\n{'domande':<18}{'n':>4}   {'solo vettori':>20}   {'ibrida automatica':>20}")
    tabella = []
    for chiave, nome in righe:
        a, b = prima[chiave], ora[chiave]
        print(f"{nome:<18}{a['domande']:>4}   hit@{k} {a['hit']:.2f} MRR {a['mrr']:.2f}   "
              f"hit@{k} {b['hit']:.2f} MRR {b['mrr']:.2f}")
        tabella.append({"domande": nome, "n": a["domande"], "vettori": a, "ibrida": b})
    riepilogo = os.getenv("GITHUB_STEP_SUMMARY")
    if riepilogo:
        with open(riepilogo, "a", encoding="utf-8") as f:
            f.write(f"\n**Recupero ({kb.embedder.nome}): solo vettori contro ibrida automatica**\n\n"
                    f"| Domande | n | hit@{k} vettori | MRR vettori | hit@{k} ibrida | MRR ibrida |\n"
                    "|---|---|---|---|---|---|\n")
            for r in tabella:
                f.write(f"| {r['domande']} | {r['n']} | {r['vettori']['hit']:.2f} | {r['vettori']['mrr']:.2f} | "
                        f"{r['ibrida']['hit']:.2f} | {r['ibrida']['mrr']:.2f} |\n")
            f.write("\n| Valutazione | Valore | Soglia | Esito |\n|---|---|---|---|\n")
    firma = {**cfg.firma(), "embedder_effettivo": kb.embedder.nome}
    p = salva_report(f"rag_{kb.embedder.nome.split(':')[0]}", firma,
                     {"confronto": tabella, f"hit@{k}": ora["totale"]["hit"], "mrr": ora["totale"]["mrr"]},
                     ora["dettaglio"])
    print(f"\nreport: {p}")
    verifica_soglia(f"RAG hit@{k} ibrida ({kb.embedder.nome})", ora["totale"]["hit"], cfg.soglia_rag)


if __name__ == "__main__":
    main()
