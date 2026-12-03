"""Strumento dell'agente: crea lo schema di collegamento tra due prodotti (bozza da verificare)."""
from __future__ import annotations

from pathlib import Path

from langchain_core.tools import tool

from app.collegamenti.dati import dati_prodotto
from app.collegamenti.genera import genera


def crea_strumenti_collegamenti(cfg, cartella_dati: Path, storico=None, catalogo=None, indice=None,
                                llm_fabbrica=None) -> list:
    cartella = Path(cartella_dati) / "collegamenti" / "bozze"
    disegni = Path(cartella_dati) / "collegamenti" / "disegni"

    def immagine_per(codice: str, nome: str) -> Path | None:
        """Disegno del prodotto: prima quello messo a mano in collegamenti/disegni/<codice>.png (es. ritagliato
        da uno schema di connessione esistente), poi la vista 3D dal PDM (indice meccanico)."""
        import re
        cod = [codice] + re.findall(r"\b\d{5,7}[A-Z]?\b", nome)
        for c in [x for x in cod if x]:
            for est in (".png", ".jpg", ".jpeg"):
                f = disegni / f"{c}{est}"
                if f.exists():
                    return f
        if (Path(cartella_dati) / "meccanica" / "indice.json").exists():
            from app.meccanica.indice import IndiceMeccanico
            im = IndiceMeccanico(Path(cartella_dati))
            for c in [x for x in cod if x]:
                for k in im.trova(c)[:3]:
                    img = im.articoli.get(k, {}).get("immagini", {}).get("3d")
                    if img and (im.cartella / "img" / img).exists():
                        return im.cartella / "img" / img
        return None

    @tool
    def crea_schema_collegamento(prodotto_a: str, prodotto_b: str, richieste: str = "", nuovo: bool = False) -> dict:
        """Crea lo schema di collegamento (PDF) tra due prodotti, indicati con codice articolo o nome (es.
        'consolle 76612', '38002.1', o un prodotto di un altro produttore con marca e modello). Usa i dati
        degli schemi e dei documenti aziendali e, per i prodotti esterni, cerca il manuale su internet.
        Aggiunge da solo i componenti necessari (relè, alimentatore, diodi...). 'richieste': vincoli del
        tecnico (es. 'alimentazione 24 Vac', 'apertura con pulsante'). Il risultato è una BOZZA da verificare.
        Se per gli stessi prodotti esiste già uno schema APPROVATO lo restituisce invece di crearne uno nuovo;
        nuovo=True solo se il tecnico chiede esplicitamente uno schema nuovo o richieste diverse."""
        from app.collegamenti.approva import trova_approvato
        if not nuovo and not richieste:
            gia = trova_approvato(cartella.parent, prodotto_a, prodotto_b)
            if gia:
                gia["avviso"] = "Schema già APPROVATO: per uno nuovo chiedi esplicitamente di rigenerarlo"
                return gia
        da = dati_prodotto(prodotto_a, storico, catalogo, indice)
        db = dati_prodotto(prodotto_b, storico, catalogo, indice)
        llm = (llm_fabbrica or _llm_predefinito)(cfg)
        from app.collegamenti.libreria import Libreria
        libreria = Libreria(Path(cartella_dati) / "collegamenti" / "libreria")
        from app.collegamenti.genera import llm_senza_ricerca
        semplice = llm_senza_ricerca(cfg) if llm_fabbrica is None else llm
        r = genera(prodotto_a, prodotto_b, richieste, da, db, llm, cartella, immagine_per, disegni, libreria,
                   semplice if libreria.voci else None, semplice)
        r.pop("pdf")
        r["link"] = f"/collegamenti/{r['nome']}"
        r["odg"] = f"/api/collegamenti/{r['nome']}.odg"
        r["dati_aziendali"] = {"A": da["documentato"], "B": db["documentato"]}
        r["avviso"] = ("BOZZA generata automaticamente: da far verificare a un tecnico. Dalla pagina del link si "
                       "scarica il .odg modificabile e si approva lo schema")
        return r

    return [crea_schema_collegamento]


def _llm_predefinito(cfg):
    from app.collegamenti.genera import llm_con_ricerca
    return llm_con_ricerca(cfg)
