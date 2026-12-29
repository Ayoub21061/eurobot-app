"""Lancement : python3 -m eurobot   puis ouvrir http://localhost:8000"""
import argparse
import asyncio
import sys

import uvicorn

from .robots import PORT_TELEM, Gestionnaire
from .serveur import creer_app


async def principal():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8000, help="port de l'interface web")
    p.add_argument("--telemetrie", type=int, default=PORT_TELEM, help="port UDP des robots")
    a = p.parse_args()
    g = Gestionnaire()
    try:
        await g.demarrer(port=a.telemetrie)
    except OSError as e:
        sys.exit(f"Port UDP {a.telemetrie} indisponible ({e}).\n"
                 "L'ancien dashboard tourne sans doute encore : pkill -f dashboard_pami.py")
    await uvicorn.Server(uvicorn.Config(creer_app(g), host="0.0.0.0", port=a.port,
                                        log_level="warning")).serve()


if __name__ == "__main__":
    try:
        asyncio.run(principal())
    except KeyboardInterrupt:
        pass
