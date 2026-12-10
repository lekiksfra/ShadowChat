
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
    """Envoie la liste des membres actuellement connectés."""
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

    if disconnected:
        updated_users = sorted(set(clients.values()), key=str.casefold)
        updated_payload = json.dumps({
            "type": "users",
            "users": updated_users
        })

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

    try:
        data = json.loads(BANS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_bans():
    temporary_file = BANS_FILE.with_suffix(".tmp")
    temporary_file.write_text(
        json.dumps(bans, ensure_ascii=False, indent=4),
        encoding="utf-8"
    )
    temporary_file.replace(BANS_FILE)


bans = load_bans()


def find_active_ban(username):
    now = time.time()

    for ban in bans:
        if ban.get("username", "").casefold() == username.casefold():
            expires = ban.get("expires")

            if expires is None or expires > now:
                return ban

    return None


def verify_admin(authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ").strip()
    expiry = admin_sessions.get(token)

    if not expiry or expiry < time.time():
        admin_sessions.pop(token, None)
        raise HTTPException(
            status_code=401,
            detail="Session administrateur expirée."
        )


class AdminLogin(BaseModel):
    code: str


class BanRequest(BaseModel):
    username: str
    reason: str
    duration: int = 0


class UnbanRequest(BaseModel):
    username: str


@app.get("/")
async def home():
    return FileResponse(BASE_DIR / "index.html")


@app.get("/shadow.png")
async def favicon():
    return FileResponse(BASE_DIR / "shadow.png")


@app.post("/admin/login")
async def admin_login(data: AdminLogin):
    if not ADMIN_CODE or not secrets.compare_digest(
        data.code, ADMIN_CODE
    ):
        raise HTTPException(
            status_code=401,
            detail="Code administrateur incorrect."
        )

    token = secrets.token_urlsafe(32)
    admin_sessions[token] = time.time() + 3600

    return {"success": True, "token": token}


@app.post("/admin/ban")
async def ban_user(
    data: BanRequest,
    authorization: str = Header(default="")
):
    verify_admin(authorization)

    username = data.username.strip()
    reason = data.reason.strip()

    if not username or not reason:
        raise HTTPException(
            status_code=400,
            detail="Pseudo et motif obligatoires."
        )

    if len(username) > 20 or len(reason) > 200:
        raise HTTPException(
            status_code=400,
            detail="Texte trop long."
        )

    if data.duration < 0:
        raise HTTPException(
            status_code=400,
            detail="Durée invalide."
        )

    expires = (
        time.time() + data.duration * 60
        if data.duration > 0 else None
    )

    bans[:] = [
        ban for ban in bans
        if ban.get("username", "").casefold() != username.casefold()
    ]

    bans.append({
        "username": username,
        "reason": reason,
        "expires": expires
    })

    save_bans()

    return {"success": True}


@app.post("/admin/unban")
async def unban_user(
    data: UnbanRequest,
    authorization: str = Header(default="")
):
    verify_admin(authorization)

    username = data.username.strip()

    if not username:
        raise HTTPException(
            status_code=400,
            detail="Pseudo obligatoire."
        )

    before = len(bans)

    bans[:] = [
        ban for ban in bans
        if ban.get("username", "").casefold() != username.casefold()
    ]

    save_bans()

    return {
        "success": True,
        "removed": before - len(bans)
    }


@app.get("/admin/bans")
async def list_bans(authorization: str = Header(default="")):
    verify_admin(authorization)

    now = time.time()
    active_bans = []

    for ban in bans:
        expires = ban.get("expires")

        if expires is None or expires > now:
            active_bans.append({
                "username": ban.get("username"),
                "reason": ban.get("reason"),
                "expires": expires
            })

    return {"bans": active_bans}


@app.websocket("/chat")
async def chat(websocket: WebSocket):
    await websocket.accept()
    registered = False

    try:
        auth = json.loads(await websocket.receive_text())

        if not isinstance(auth, dict):
            await websocket.close()
            return

        username = str(auth.get("username", "")).strip()
        code = str(auth.get("code", "")).strip()

        if not INVITE_CODE or not secrets.compare_digest(
            code, INVITE_CODE
        ):
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": "Code d'invitation incorrect."
            }))
            await websocket.close()
            return

        if not username or len(username) > 20:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": "Pseudo invalide."
            }))
            await websocket.close()
            return

        ban = find_active_ban(username)

        if ban:
            expires = ban.get("expires")

            duration_message = (
                "Bannissement permanent."
                if expires is None
                else "Fin du bannissement : "
                + time.strftime(
                    "%d/%m/%Y à %H:%M",
                    time.localtime(expires)
                )
            )

            await websocket.send_text(json.dumps({
                "type": "error",
                "message": "Tu es banni de ShadowChat.",
                "reason": ban.get("reason", "Aucun motif indiqué."),
                "duration": duration_message
            }))
            await websocket.close()
            return

        if not db_pool:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": "Le stockage des messages n'est pas configuré."
            }))
            await websocket.close()
            return

        # Enregistrement du membre connecté
        clients[websocket] = username
        registered = True

        # Récupération des 100 derniers messages
        async with db_pool.connection() as conn:
            cursor = await conn.execute("""
                SELECT username, message, created_at
                FROM messages
                ORDER BY id DESC
                LIMIT 100
            """)

            rows = await cursor.fetchall()

        history = [
            {
                "username": row[0],
                "message": row[1],
                "timestamp": row[2].isoformat()
            }
            for row in reversed(rows)
        ]

        await websocket.send_text(json.dumps({
            "type": "history",
            "messages": history
        }))

        await websocket.send_text(json.dumps({
            "type": "ready"
        }))

        # Mise à jour de la liste des membres
        await broadcast_users()

        while True:
            raw_message = await websocket.receive_text()

            try:
                data = json.loads(raw_message)
            except json.JSONDecodeError:
                continue

            if not isinstance(data, dict):
                continue

            message_text = str(data.get("message", "")).strip()

            if not message_text:
                continue

            if len(message_text) > MAX_MESSAGE_LENGTH:
                await websocket.send_text(json.dumps({
                    "type": "message_error",
                    "message": "Un message ne peut pas dépasser 500 caractères."
                }))
                continue

            async with db_pool.connection() as conn:
                cursor = await conn.execute("""
                    INSERT INTO messages (username, message)
                    VALUES (%s, %s)
                    RETURNING created_at
                """, (username, message_text))

                created_at = (await cursor.fetchone())[0]
                await conn.commit()

            outgoing = json.dumps({
                "username": username,
                "message": message_text,
                "timestamp": created_at.isoformat()
            })

            disconnected = set()

            for client in list(clients.keys()):
                try:
                    await client.send_text(outgoing)
                except Exception:
                    disconnected.add(client)

            for client in disconnected:
                clients.pop(client, None)

            if disconnected:
                await broadcast_users()

    except (WebSocketDisconnect, json.JSONDecodeError):
        pass

    except Exception as error:
        print("Erreur chat :", error)

    finally:
        if registered:
            clients.pop(websocket, None)
            await broadcast_users()
