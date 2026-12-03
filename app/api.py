"""API dell'assistente (FastAPI). Avvio: uvicorn app.api:crea_app --factory --port 8000

POST /api/chat       un turno di conversazione
POST /api/conferma   approva o rifiuta l'azione proposta dall'agente
GET  /api/salute     stato e versione (modello, prompt, embedder)
GET  /metrics        metriche Prometheus
/                    interfaccia web (frontend TypeScript compilato), se presente
"""
from __future__ import annotations

import asyncio
import html
import logging
import mimetypes
import os
import re
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.componenti import Componenti, costruisci
from app.config import RADICE
from app.osservabilita import REGISTRO, configura_log

FRONTEND = RADICE / "frontend" / "dist"


class Domanda(BaseModel):
    messaggio: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = None


class Decisione(BaseModel):
    thread_id: str
    approvato: bool


def _dati() -> Path | None:
    return Path(os.environ["DATI_AZIENDA"]) if os.getenv("DATI_AZIENDA") else None


async def _pausa(app) -> None:
    if not getattr(app.state, "in_pausa", False) and getattr(app.state, "c", None) is not None:
        from app.aggiornamento import rilascia
        rilascia(app.state.c)
        app.state.in_pausa = True
        logging.getLogger(__name__).info("aggiornamento indici in corso: assistente in pausa")


async def _riprendi(app) -> None:
    from app.aggiornamento import in_corso
    if getattr(app.state, "in_pausa", False) and not in_corso(_dati()):
        try:
            app.state.c = await run_in_threadpool(costruisci)
        except sqlite3.OperationalError:
            return                                # ancora occupati: si riprova al prossimo controllo
        app.state.in_pausa = False
        logging.getLogger(__name__).info("indici aggiornati: assistente ricaricato")


async def _sorveglia_aggiornamento(app) -> None:
    """Ogni 5 secondi: se parte l'aggiornamento chiude subito gli indici, quando finisce ricarica tutto."""
    from app.aggiornamento import in_corso
    while True:
        await asyncio.sleep(5)
        try:
            if in_corso(_dati()):
                await _pausa(app)
            elif getattr(app.state, "in_pausa", False):
                await _riprendi(app)
        except Exception:  # noqa: BLE001 - il controllo non deve mai fermarsi
            logging.getLogger(__name__).exception("controllo aggiornamento")


def crea_app(componenti: Componenti | None = None, frontend: Path | None = FRONTEND) -> FastAPI:
    @asynccontextmanager
    async def ciclo_vita(app: FastAPI):
        configura_log()
        from app.aggiornamento import in_corso
        if componenti is None and in_corso(_dati()):
            # aperto durante l'aggiornamento degli indici: non si toccano i file ora, si carica tutto alla fine
            app.state.c, app.state.in_pausa = None, True
            logging.getLogger(__name__).info("aggiornamento indici in corso: avvio rimandato alla fine")
        else:
            try:
                app.state.c = componenti or await run_in_threadpool(costruisci)
                app.state.in_pausa = False
            except sqlite3.OperationalError:     # indici bloccati da un aggiornamento lanciato a mano
                logging.getLogger(__name__).exception("indici occupati: riprovo tra poco")
                app.state.c, app.state.in_pausa = None, True
        controllo = asyncio.create_task(_sorveglia_aggiornamento(app))
        yield
        controllo.cancel()

    app = FastAPI(title="Assistente tecnico KYROS", version="1.0", lifespan=ciclo_vita)

    @app.middleware("http")
    async def occupato(request, call_next):
        """Mentre aggiorna_indici.bat lavora: messaggio "sistema occupato" invece di errori."""
        from app.aggiornamento import PAGINA, in_corso
        msg = in_corso(_dati())
        if msg and not request.url.path.startswith("/assets"):
            await _pausa(app)
            if request.url.path.startswith("/api/"):
                return JSONResponse({"detail": msg, "occupato": True}, status_code=503)
            return HTMLResponse(PAGINA.format(msg=msg), status_code=503)
        if getattr(app.state, "in_pausa", False):
            await _riprendi(app)
            if app.state.in_pausa and not request.url.path.startswith("/assets"):
                msg = "Gli indici sono in aggiornamento. Attendi che abbia terminato e riprova tra qualche minuto."
                if request.url.path.startswith("/api/"):
                    return JSONResponse({"detail": msg, "occupato": True}, status_code=503)
                return HTMLResponse(PAGINA.format(msg=msg), status_code=503)
        return await call_next(request)
    if os.getenv("DATI_AZIENDA"):   # colleghi dalla rete: solo ricerca documenti, con password e registro accessi
        from app.documenti.accesso import AccessoDocumenti
        app.add_middleware(AccessoDocumenti, cartella=Path(os.environ["DATI_AZIENDA"]))
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"],
                       allow_headers=["*"])

    @app.post("/api/chat")
    async def chat(d: Domanda):
        r = await run_in_threadpool(app.state.c.assistente.chiedi, d.messaggio, d.thread_id)
        return r.to_dict()

    @app.post("/api/conferma")
    async def conferma(d: Decisione):
        r = await run_in_threadpool(app.state.c.assistente.conferma, d.thread_id, d.approvato)
        return r.to_dict()

    @app.get("/api/salute")
    def salute():
        c: Componenti = app.state.c
        return {"stato": "ok", **c.cfg.firma(), "sezioni_manuali": len(c.kb.sezioni),
                "profili_casi": len(c.kb.profili), "schede": len(c.catalogo.schede) if c.catalogo else 0,
                "riparazioni_storico": len(c.extra["storico"].riparazioni) if "storico" in c.extra else 0}

    @app.get("/api/immagini/{nome}")
    def immagine(nome: str):
        """Disegni con i componenti evidenziati dall'agente."""
        if not re.fullmatch(r"[a-f0-9]{12}\.png", nome):
            raise HTTPException(404)
        f = app.state.c.cfg.cartella_immagini / nome
        if not f.exists():
            raise HTTPException(404)
        return FileResponse(f, media_type="image/png")

    # --- ricerca nei documenti dei prodotti (solo versione azienda) ---------------------------------------
    def _indice():
        c: Componenti = app.state.c
        if not c.cfg.dati_azienda:
            raise HTTPException(404, "ricerca documenti disponibile solo con la documentazione aziendale")
        if "indice_documenti" not in c.extra:
            from app.documenti.indice import IndiceDocumenti
            f = c.cfg.dati_azienda / "indice_documenti.db"
            if not f.exists():
                raise HTTPException(503, "indice dei documenti non ancora costruito: lancia "
                                         "'python -m scripts.indicizza_documenti' o prepara_azienda.bat")
            c.extra["indice_documenti"] = IndiceDocumenti(f)   # cartella registrata nell'indice
            from app.documenti.semantica import collega_da_config
            collega_da_config(c.extra["indice_documenti"], c.cfg)
        return c.extra["indice_documenti"]

    @app.get("/documenti")
    def pagina_documenti():
        return FileResponse(Path(__file__).parent / "documenti" / "pagina.html", media_type="text/html")

    @app.get("/api/documenti/cerca")
    def cerca_documenti(q: str, modo: str | None = None):
        """Ricerca con il modo scelto in automatico; modo=esatta|semantica|ibrida per forzarlo (link "cerca invece")."""
        return _indice().cerca_auto(q[:300], modo if modo in ("esatta", "semantica", "ibrida") else None)

    @app.get("/api/documenti/apri")
    def apri_documento(p: str, request: Request):
        from app.documenti import converti as cv
        indice = _indice()
        radice = indice.radice
        f = indice.file_di(p)          # solo file dentro le cartelle indicizzate
        if f is None:
            raise HTTPException(404)
        cache = Path(app.state.c.cfg.dati_azienda or radice) / ".cache" / "documenti_aperti"
        est = f.suffix.lower()
        tipo = None
        if est in cv.FOGLI:
            f = cv.in_html_foglio(f, cache) or f
        elif est in cv.DA_CONVERTIRE:
            f = cv.in_pdf(f, cache) or f
        elif est in cv.IMMAGINI_DA_CONVERTIRE:
            f = cv.in_png(f, cache) or f
        elif est in cv.COME_TESTO:
            tipo = "text/plain; charset=utf-8"
        if f.suffix.lower() not in cv.NEL_BROWSER and not tipo:
            # formato che il browser non sa mostrare (Altium, CAD, ...): se il browser è sul PC del server
            # lo si apre con il programma installato, altrimenti si scarica
            nome = f.name.encode("ascii", "replace").decode()
            if request.client and request.client.host in ("127.0.0.1", "::1", "localhost") and cv.apri_sul_pc(f):
                return HTMLResponse(f"<p style='font-family:sans-serif'>Aperto <b>{html.escape(f.name)}</b> "
                                    "con il programma del PC. Puoi chiudere questa scheda.</p>"
                                    "<script>setTimeout(()=>window.close(),1500)</script>")
            return FileResponse(f, media_type="application/octet-stream",
                                headers={"Content-Disposition": f'attachment; filename="{nome}"'})
        tipo = tipo or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if tipo.startswith("text/") and "charset" not in tipo:
            tipo += "; charset=utf-8"
        nome = f.name.encode("ascii", "replace").decode()
        return FileResponse(f, media_type=tipo, headers={"Content-Disposition": f'inline; filename="{nome}"'})

    def _cartella_coll(sotto: str) -> Path:
        if not app.state.c.cfg.dati_azienda:
            raise HTTPException(404)
        return app.state.c.cfg.dati_azienda / "collegamenti" / sotto

    def _file_coll(nome: str) -> Path:
        if not re.fullmatch(r"[\w.-]+\.(pdf|odg)", nome):
            raise HTTPException(404)
        for sotto in ("approvati", "bozze"):
            f = _cartella_coll(sotto) / nome
            if f.is_file():
                return f
        raise HTTPException(404)

    @app.get("/api/collegamenti/{nome}")
    def schema_collegamento(nome: str):
        """Schemi di collegamento generati (PDF da vedere, ODG da modificare in LibreOffice Draw)."""
        f = _file_coll(nome)
        if f.suffix == ".odg":
            return FileResponse(f, media_type="application/vnd.oasis.opendocument.graphics",
                                headers={"Content-Disposition": f'attachment; filename="{nome}"'})
        return FileResponse(f, media_type="application/pdf",
                            headers={"Content-Disposition": f'inline; filename="{nome}"'})

    @app.get("/collegamenti/{nome}")
    def pagina_collegamento(nome: str):
        """Pagina dello schema: anteprima, download .odg e pulsante Approva."""
        from fastapi.responses import HTMLResponse

        from app.collegamenti.approva import pagina
        if not re.fullmatch(r"[\w.-]+", nome):
            raise HTTPException(404)
        return HTMLResponse(pagina(app.state.c.cfg.dati_azienda / "collegamenti", nome))

    @app.post("/api/collegamenti/{nome}/approva")
    def approva_collegamento(nome: str, dati: dict):
        from app.collegamenti.approva import approva
        if not re.fullmatch(r"[\w.-]+", nome):
            raise HTTPException(404)
        try:
            return approva(app.state.c.cfg.dati_azienda / "collegamenti", nome, str(dati.get("da", "")).strip())
        except (FileNotFoundError, ValueError) as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/metrics")
    def metriche():
        return Response(generate_latest(REGISTRO), media_type=CONTENT_TYPE_LATEST)

    if frontend and frontend.exists():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    else:   # interfaccia React non compilata (serve Node.js): pagina semplice incorporata
        @app.get("/")
        def pagina_base():
            return FileResponse(Path(__file__).parent / "pagina_base.html", media_type="text/html")
    return app
