
import os
import json
from pathlib import Path
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

app = FastAPI()

clients = set()

INVITE_CODE = (os.getenv("INVITE_CODE") or "").strip()
ADMIN_CODE = (os.getenv("ADMIN_CODE") or "").strip()

print("INVITE_CODE configuré :", bool(INVITE_CODE))
print("ADMIN_CODE configuré :", bool(ADMIN_CODE))


@app.get("/")
async def home():
    return FileResponse(Path(__file__).parent / "index.html")


@app.get("/shadow.png")
async def favicon():
    return FileResponse(Path(__file__).parent / "shadow.png")


@app.websocket("/chat")
async def chat(websocket: WebSocket):
    await websocket.accept()

    try:
        auth = json.loads(await websocket.receive_text())

        if not INVITE_CODE or auth.get("code") != INVITE_CODE:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": "Code d'invitation incorrect."
            }))
            await websocket.close()
            return

        clients.add(websocket)
        await websocket.send_text(json.dumps({"type": "ready"}))

        while True:
            message = await websocket.receive_text()

            for client in clients.copy():
                try:
                    await client.send_text(message)
                except Exception:
                    clients.discard(client)

    except (WebSocketDisconnect, json.JSONDecodeError):
        clients.discard(websocket)

