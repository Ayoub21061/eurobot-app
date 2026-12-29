"""Serveur web : pousse l'état des robots aux écrans et reçoit les actions."""
import asyncio
import contextlib
from pathlib import Path

from fastapi import Body, FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from .robots import Gestionnaire

WEB = Path(__file__).parent / "web"
PERIODE = 0.15   # s entre deux mises à jour de l'écran


def creer_app(g: Gestionnaire) -> FastAPI:
    app = FastAPI(title="Eurobot - contrôle des PAMI")

    @app.get("/")
    async def page():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/etat")
    async def etat():
        return g.vue()

    @app.put("/api/sequences/{rid}")
    async def sequences(rid: int, corps: dict = Body(...)):
        try:
            g.enregistrer_sequences(rid, corps.get("sequences"), corps.get("tous") is True)
        except ValueError as e:
            return JSONResponse({"erreur": str(e)}, status_code=422)
        except OSError as e:
            return JSONResponse({"erreur": f"Écriture impossible sur le Pi : {e}"}, status_code=500)
        return {"ok": True}

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        pilotes = set()   # robots que cet écran est en train de déplacer

        async def pousser():
            while True:
                await socket.send_json(g.vue())
                await asyncio.sleep(PERIODE)

        envoi = asyncio.create_task(pousser())
        try:
            while True:
                m = await socket.receive_json()
                if not isinstance(m, dict):
                    continue
                action, rid = m.get("action"), m.get("id")
                if rid is not None and not isinstance(rid, int):
                    continue
                if action == "equipe":
                    g.choisir_equipe(m.get("valeur"), rid)
                elif action == "lancer":
                    g.lancer(rid)
                elif action == "arreter":
                    g.arreter(rid)
                elif action == "deplacer" and rid is not None:
                    g.deplacer(rid, m.get("valeur"))
                    (pilotes.discard if m.get("valeur") == "STOP" else pilotes.add)(rid)
                elif action == "oublier" and rid is not None:
                    g.oublier(rid)
        except (WebSocketDisconnect, ValueError, RuntimeError):
            pass
        finally:
            envoi.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await envoi
            for rid in pilotes:       # écran fermé en plein déplacement
                g.deplacer(rid, "STOP")

    return app
