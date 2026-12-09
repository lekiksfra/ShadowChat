
import tkinter as tk
from tkinter import simpledialog, messagebox
import socket
import threading
import json

HOST = "127.0.0.1"
PORT = 5050

root = tk.Tk()
root.withdraw()

username = simpledialog.askstring(
    "ShadowChat",
    "Choisis ton pseudonyme :",
    parent=root
)

if not username or not username.strip():
    username = "Invité"
else:
    username = username.strip()[:30]

try:
    client = socket.create_connection((HOST, PORT), timeout=5)
    client.settimeout(None)
except OSError:
    messagebox.showerror(
        "Erreur",
        "Impossible de joindre le serveur ShadowChat."
    )
    root.destroy()
    raise SystemExit

client.sendall(
    (json.dumps({"type": "join", "name": username}) + "\n").encode("utf-8")
)

root.title("ShadowChat")
root.geometry("950x650")
root.configure(bg="#111116")
root.minsize(700, 500)
root.deiconify()

BG = "#111116"
PANEL = "#191922"
PURPLE = "#8257E5"
WHITE = "#FFFFFF"
GREY = "#A0A0B0"

sidebar = tk.Frame(root, bg=PANEL, width=220)
sidebar.pack(side="left", fill="y")
sidebar.pack_propagate(False)

tk.Label(
    sidebar, text="SHADOWCHAT",
    bg=PANEL, fg=PURPLE,
    font=("Arial", 19, "bold")
).pack(pady=30)

tk.Label(
    sidebar, text="GROUPE",
    bg=PANEL, fg=GREY,
    font=("Arial", 10, "bold")
).pack(pady=10)

tk.Label(
    sidebar, text="  #  discussion",
    bg=PANEL, fg=WHITE,
    font=("Arial", 13)
).pack(pady=10, anchor="w")

main = tk.Frame(root, bg=BG)
main.pack(side="right", fill="both", expand=True)

header = tk.Frame(main, bg=PANEL, height=65)
header.pack(fill="x")
header.pack_propagate(False)

tk.Label(
    header, text="Discussion",
    bg=PANEL, fg=WHITE,
    font=("Arial", 17, "bold")
).pack(side="left", padx=25, pady=15)

messages = tk.Text(
    main, bg=BG, fg=WHITE,
    font=("Arial", 12), bd=0,
    padx=20, pady=20,
    state="disabled", wrap="word"
)
messages.pack(fill="both", expand=True)

messages.tag_config("name", foreground=PURPLE)
messages.tag_config("content", foreground=WHITE)
messages.tag_config("system", foreground=GREY)

bottom = tk.Frame(main, bg=PANEL, padx=15, pady=15)
bottom.pack(fill="x")

entry = tk.Entry(
    bottom, bg="#292936", fg=WHITE,
    insertbackground=WHITE,
    font=("Arial", 12), bd=0
)
entry.pack(side="left", fill="x", expand=True, ipady=12, padx=(0, 10))

send_lock = threading.Lock()

def display_message(name, message):
    messages.config(state="normal")
    messages.insert("end", name + "\n", "name")
    messages.insert("end", message + "\n\n", "content")
    messages.config(state="disabled")
    messages.see("end")

def receive_messages():
    try:
        stream = client.makefile("r", encoding="utf-8")

        for line in stream:
            data = json.loads(line)
            name = str(data.get("name", "Invité"))
            message = str(data.get("message", ""))

            root.after(0, display_message, name, message)

    except (OSError, ValueError):
        root.after(
            0,
            lambda: messages.insert(
                "end", "Connexion au serveur interrompue.\n", "system"
            )
        )

def send_message(event=None):
    message = entry.get().strip()

    if not message:
        return

    data = {
        "type": "message",
        "message": message
    }

    try:
        with send_lock:
            client.sendall(
                (json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8")
            )
        entry.delete(0, "end")
    except OSError:
        messagebox.showerror("Erreur", "Impossible d'envoyer le message.")

button = tk.Button(
    bottom, text="Envoyer",
    bg=PURPLE, fg=WHITE,
    activebackground="#6940C0",
    activeforeground=WHITE,
    font=("Arial", 11, "bold"),
    bd=0, padx=20, pady=10,
    command=send_message
)
button.pack(side="right")

entry.bind("<Return>", send_message)

def close_app():
    try:
        client.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass

    client.close()
    root.destroy()

root.protocol("WM_DELETE_WINDOW", close_app)

threading.Thread(
    target=receive_messages,
    daemon=True
).start()

root.mainloop()
