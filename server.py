import os
import json
import secrets
import time
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Header
from fastapi.responses import FileResponse
from pydantic import BaseModel
from psycopg_pool import AsyncConnectionPool


BASE_DIR = Path(__file__).parent
BANS_FILE = BASE_DIR / "bans.json"

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
INVITE_CODE = (os.getenv("INVITE_CODE") or "").strip()
ADMIN_CODE = (os.getenv("ADMIN_CODE") or "").strip()

MAX_MESSAGE_LENGTH = 500

# WebSocket -> pseudo
clients = {}
admin_sessions = {}
db_pool = None


async def broadcast_users():
    """Envoie la liste des pseudos actuellement connectés."""
    users = sorted(set(clients.values()), key=str.casefold)
    payload = json.dumps({"type": "users", "users": users})
    disconnected = set()

    for client in list(clients.keys()):
        try:
            await client.send_text(payload)
        except Exception:
            disconnected.add(client)

    for client in disconnected:
        clients.pop(client, None)

    # Si des connexions mortes ont été retirées, renvoie la liste corrigée.
    if disconnected:
        updated_users = sorted(set(clients.values()), key=str.casefold)
        updated_payload = json.dumps({"type": "users", "users": updated_users})
        for client in list(clients.keys()):
            try:
                await client.send_text(updated_payload)
            except Exception:
                clients.pop(client, None)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global db_pool

    if DATABASE_URL:
        db_pool = AsyncConnectionPool(
            conninfo=DATABASE_URL,
            open=False
        )
        await db_pool.open()
        await db_pool.wait()

        async with db_pool.connection() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id BIGSERIAL PRIMARY KEY,
                    username VARCHAR(20) NOT NULL,
                    message TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            await conn.commit()

        print("Base de données connectée.")
    else:
        print("ATTENTION : DATABASE_URL non configurée.")

    print("INVITE_CODE configuré :", bool(INVITE_CODE))
    print("ADMIN_CODE configuré :", bool(ADMIN_CODE))

    yield

    if db_pool:
        await db_pool.close()


app = FastAPI(lifespan=lifespan)


def load_bans():
    if not BANS_FILE.exists():
        return []