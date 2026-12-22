"""Desktop setup, deliberately independent of the web server."""

import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit


def start():
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk

    import papermind as app

    window = tk.Tk()
    window.title("Papermind · Einrichtung")
    frame = ttk.Frame(window, padding=24)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Papermind", font=("", 24, "bold")).pack(anchor="w")
    status = tk.StringVar(value="Schlüssel und Passwörter bleiben auf diesem Gerät.")

    class Cancel(Exception):
        pass

    def selected(value):
        if not value:
            raise Cancel
        return value

    def directory(label):
        return Path(selected(filedialog.askdirectory(title=label, mustexist=True)))

    def file(label):
        return Path(selected(filedialog.askopenfilename(title=label)))

    def password(label, confirm=False):
        result = selected(simpledialog.askstring("Papermind", label, show="*"))
        if confirm:
            app.require(
                result == selected(simpledialog.askstring("Papermind", "Wiederholen", show="*"))
            )
        return result

    def run(action):
        status.set("Bitte warten …")
        window.update_idletasks()
        try:
            if action == "connect":
                url = selected(
                    simpledialog.askstring(
                        "Archiv öffnen", "Vertrauenswürdige HTTPS-Adresse des eigenen Archivs"
                    )
                )
                u = urlsplit(url)
                app.require(
                    u.scheme == "https" and u.hostname and not u.username and not u.password
                )
                app.require(webbrowser.open(url))
            elif action == "export":
                folder = directory("Ordner mit den Wiederherstellungsschlüsseln")
                dest = Path(
                    selected(
                        filedialog.asksaveasfilename(
                            defaultextension=".age", title="Neues Notfallpaket"
                        )
                    )
                )
                count = app.export_keys(
                    folder, dest, password("Neues Paketpasswort · mindestens 20 Zeichen", True)
                )
                messagebox.showinfo(
                    "Paket geprüft",
                    f"{count} Schlüsseldateien enthalten. Vollständigkeit mit der Anleitung vergleichen.",
                )
            elif action in ("new", "start"):
                path = directory(
                    "Datenordner" if action == "start" else "Übergeordneten Ordner auswählen"
                )
                if action == "new":
                    path /= "Papermind-Archiv"
                    app.create(path, password("Neues Archivpasswort · mindestens 12 Zeichen", True))
                app.require((path / "archiv.sqlite").is_file())
                subprocess.Popen(
                    [sys.executable, "-m", "archiv", "serve", "--open"],
                    cwd=Path(app.__file__).parent,
                    env={
                        **os.environ,
                        "ARCHIV_HOME": str(path),
                        "ARCHIV_URL": "http://127.0.0.1:8741",
                    },
                )
            else:
                package = file("Notfallpaket")
                keys = app.read_package(package, password("Paketpasswort"))
                if action == "check":
                    messagebox.showinfo(
                        "Paket geprüft",
                        f"{len(keys) - 1} Schlüsseldateien. Ein erfolgreicher Lesetest ersetzt keine Wiederanlaufprobe.",
                    )
                else:
                    archive = file("Verschlüsselte Datensicherung mit benachbarter .sha256-Datei")
                    target = directory("Ziel auf verschlüsseltem Laufwerk") / "Papermind-Archiv"
                    count = app.restore(keys, archive, target)
                    messagebox.showinfo(
                        "Wiederherstellung geprüft",
                        f"{count} Dokumente im Ordner Papermind-Archiv. Vor dem Serverwechsel Signaturen und Dienste prüfen.",
                    )
            status.set("Vorgang abgeschlossen.")
        except Cancel:
            status.set("Abgebrochen.")
        except Exception:  # noqa: BLE001
            status.set("Fehler. Eingabe, Werkzeugversion, Speicher und Ziel prüfen.")

    for label, action in [
        ("Neues Archiv einrichten", "new"),
        ("Lokales Archiv starten", "start"),
        ("Mit bestehendem Server verbinden", "connect"),
        ("Notfallpaket erstellen", "export"),
        ("Notfallpaket prüfen", "check"),
        ("Sicherung wiederherstellen · Serverumzug", "restore"),
    ]:
        ttk.Button(frame, text=label, command=lambda a=action: run(a)).pack(fill="x", pady=4)
    ttk.Label(frame, textvariable=status, wraplength=400).pack(pady=8)
    ttk.Button(frame, text="Schließen", command=window.destroy).pack(anchor="e")
    window.mainloop()
