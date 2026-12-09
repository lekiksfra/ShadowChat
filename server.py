
import socketserver
import json
import threading

class ChatServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, handler):
        super().__init__(address, handler)
        self.clients = set()
        self.lock = threading.Lock()

    def broadcast(self, data):
        message = (json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8")

        with self.lock:
            for client in list(self.clients):
                try:
                    client.sendall(message)
                except OSError:
                    self.clients.discard(client)


class ClientHandler(socketserver.StreamRequestHandler):
    def handle(self):
        name = "Invité"

        with self.server.lock:
            self.server.clients.add(self.request)

        try:
            for line in self.rfile:
                try:
                    data = json.loads(line.decode("utf-8"))

                    if data.get("type") == "join":
                        name = str(data.get("name", "Invité"))[:30]

                    elif data.get("type") == "message":
                        message = str(data.get("message", ""))[:1000].strip()

                        if message:
                            self.server.broadcast({
                                "name": name,
                                "message": message
                            })

                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue

        finally:
            with self.server.lock:
                self.server.clients.discard(self.request)


if __name__ == "__main__":
    print("Démarrage du serveur ShadowChat...")

    with ChatServer(("0.0.0.0", 5050), ClientHandler) as server:
        print("ShadowChat est en ligne sur le port 5050 !")
        server.serve_forever()

