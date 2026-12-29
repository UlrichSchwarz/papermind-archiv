# Papermind von einer älteren Version aktualisieren

Diese Anleitung gilt für Versionen **vor 0.17.0**. Der Umstieg ist einmalig etwas Handarbeit. Danach aktualisierst du im LXC mit dem Befehl `papermind-update` oder mit dem Knopf im Dashboard. Deine Version steht im Dashboard oben links unter dem Namen Papermind.

Dokumente, Einstellungen und Passwörter bleiben erhalten. Nach dem Update meldest du dich neu an.

**Wie hast du Papermind installiert?**

- In einem LXC mit `install.sh`: weiter mit [LXC](#lxc)
- Mit Docker Compose: weiter mit [Docker](#docker)

Hast du Papermind anders eingerichtet, passt diese Anleitung nicht.

## LXC

Du brauchst etwa 3 GB freien Speicher im LXC, bei einem großen Archiv mehr, und eine Internetverbindung.

### 1. Sichern

In der Proxmox-Oberfläche links den LXC anklicken, dann **Backup** und **Backup now**. Warte, bis im Fenster **TASK OK** steht.

Wer lieber tippt, gibt auf dem Proxmox-Host Folgendes ein. `100` durch die Nummer des LXC ersetzen, sie steht in der Ausgabe von `pct list`.

```sh
vzdump 100
```

### 2. Im LXC als root anmelden

Wähle **einen** der drei Wege:

- **Konsole in Proxmox:** Links den LXC anklicken, dann **Console**, und als `root` anmelden.
- **Vom Proxmox-Host:** Links den Host anklicken, dann **Shell**. Das geht ohne Passwort des LXC. `100` durch die Nummer des LXC ersetzen:

  ```sh
  pct enter 100
  ```

- **Von einem Rechner im lokalen Netz:** Terminal öffnen, unter Windows PowerShell. `LXC-IP` durch die Adresse des LXC ersetzen. SSH für root muss im LXC erlaubt sein:

  ```sh
  ssh root@LXC-IP
  ```

### 3. Aktualisieren

Den ganzen Block kopieren, einfügen und Enter drücken. Lässt sich in der Proxmox-Konsole nichts einfügen, nimm den Weg über den Proxmox-Host.

```sh
apt-get update &&
apt-get install -y git &&
rm -rf /root/papermind-neu &&
git clone --depth 1 https://github.com/UlrichSchwarz/papermind-archiv.git /root/papermind-neu &&
bash /root/papermind-neu/install.sh --update
```

Das dauert einige Minuten. Bei „Neue Version wird vorbereitet“ passiert länger nichts Sichtbares: Papermind lädt Programmpakete und baut die neue Version. Danach beginnt es keine neuen Dokumente mehr und wartet bis zu 15 Minuten, bis das laufende fertig ist. Die übrigen kommen nach dem Update dran. Lass das Fenster offen.

**Geschafft**, wenn eine Zeile wie diese erscheint:

```
Fertig. Papermind 0.17.0 läuft, vorher war es 0.16.7.
```

Die Versionsnummern können andere sein. Danach aufräumen:

```sh
rm -rf /root/papermind-neu
```

Ab jetzt genügt im LXC `papermind-update` oder der Knopf im Dashboard unter **Updates**.

**Andere Möglichkeit für Schritt 2 und 3:** Liegt der Ordner `Papermind` von der Installation noch auf deinem Rechner, geht es auch von dort. `LXC-IP` wieder ersetzen:

```sh
cd Papermind
git pull
bash install.sh --update root@LXC-IP
```

### Wenn etwas anhält

Startet die neue Version nicht, stellt das Update die vorherige samt Datenbank von selbst wieder her.

| Meldung | Was du tun kannst |
| --- | --- |
| „Es gibt nichts zu tun“ | Papermind ist schon auf diesem Stand. |
| „Hier ist kein Papermind installiert …“ | Du bist im falschen LXC oder noch auf dem Proxmox-Host, oder Papermind wurde anders eingerichtet. |
| „Debian 13 mit systemd erforderlich.“ | Du bist im falschen LXC oder noch auf dem Proxmox-Host. |
| „Papermind verarbeitet gerade Dokumente …“ oder „Das laufende Dokument … nicht rechtzeitig fertig“ | Warten, bis links „Papermind bereit“ steht, dann den Block aus Schritt 3 erneut einfügen. |
| „Zu wenig freier Speicherplatz …“ | In Proxmox unter **Resources** die Root Disk vergrößern, dann erneut versuchen. |
| „Die neue Version ließ sich nicht vorbereiten …“ | Es wurde nichts geändert. Den Grund zeigt `tail -n 30 /var/lib/papermind-update/protokoll`. Oft fehlt nur kurz die Internetverbindung. |
| „Die neue Version ist nicht sauber gestartet. Die vorherige läuft wieder.“ | Du kannst normal weiterarbeiten. Bitte [melde den Fehler](https://github.com/UlrichSchwarz/papermind-archiv/issues), aber ohne Namen und Inhalte deiner Dokumente. |
| „papermind-mail.service wurde von Hand angepasst und bleibt so“ | Bei einem Update von 0.16.5 oder älter ist das normal und harmlos. |
| Das Fenster wurde geschlossen oder die Verbindung brach ab | Das Update kann im Hintergrund weiterlaufen. Zehn Minuten warten, neu anmelden und den Block aus Schritt 3 erneut einfügen. „Es gibt nichts zu tun“ heißt dann, dass es fertig wurde. |
| Der Strom fiel aus | Neu anmelden und den Block aus Schritt 3 erneut einfügen. Ein halb fertiger Wechsel wird dabei zuerst zurückgesetzt. |
| „Es läuft schon eine Aktualisierung.“ | Einige Minuten warten, dann erneut versuchen. |

Hilft das nicht, stelle in Proxmox unter **Backup** die Sicherung aus Schritt 1 wieder her. Dokumente, die du danach importiert hast, fehlen dann.

## Docker

Alle Befehle gibst du auf dem Rechner ein, auf dem Docker läuft, im Ordner mit der Datei `compose.yaml`. Bei der Installation nach Anleitung heißt er `Papermind`. Von einem anderen Rechner aus zuerst mit `ssh` anmelden.

```sh
cd Papermind
```

### 1. Sichern

Papermind anhalten und das Archiv in eine Datei neben dem Ordner kopieren:

```sh
docker compose stop
(umask 077; docker compose run --rm -T papermind tar -C /data -cf - . > ../papermind-sicherung.tar)
tar -tf ../papermind-sicherung.tar ./archiv.sqlite
```

Mach nur weiter, wenn der letzte Befehl `./archiv.sqlite` ausgibt. Die Datei enthält alle Dokumente **unverschlüsselt**. Bewahre sie geschützt auf und lösche sie, wenn du sie nicht mehr brauchst.

### 2. Aktualisieren

```sh
git pull &&
docker compose build --pull &&
docker compose up -d
```

Der Bau dauert beim ersten Mal einige Minuten.

### 3. Prüfen

```sh
docker compose ps
```

**Geschafft**, wenn dort `Up` steht und die Anmeldeseite die neue Version zeigt.

### Wenn etwas anhält

| Was passiert | Was du tun kannst |
| --- | --- |
| `git pull` meldet lokale Änderungen („would be overwritten“) | Du hast Dateien im Ordner angepasst. `git stash` legt sie beiseite, danach Schritt 2 wiederholen. `git stash pop` holt sie zurück. |
| `git pull` meldet „You are not currently on a branch“ | Du hast früher eine bestimmte Version ausgewählt. Nimm in Schritt 2 statt `git pull` den Befehl `git pull --ff-only origin main`. |
| Der Bau bricht ab | Die bisherige Version ist noch da. `docker compose up -d --no-build` startet sie wieder. |
| Papermind startet nicht | `docker compose up` ohne `-d` zeigt den Grund. Mit Strg+C beenden. |
| Dokumente werden unter Ubuntu nicht verarbeitet | Das AppArmor-Profil laden, siehe [README](README.md#installation-mit-docker-compose). |

**Zurück zur vorherigen Version**, direkt nach dem Update:

```sh
docker compose down
git reset --hard ORIG_HEAD
docker compose build
docker compose up -d
```

Nur wenn auch das Archiv beschädigt ist, vor dem letzten Befehl die Sicherung einspielen. Das **ersetzt das ganze Archiv** durch den Stand aus Schritt 1:

```sh
tar -tf ../papermind-sicherung.tar ./archiv.sqlite &&
docker compose run --rm -T papermind sh -c 'find /data -mindepth 1 -delete && tar -C /data -xf -' < ../papermind-sicherung.tar
```

Verwende dabei nie `docker compose down -v`. Der Zusatz `-v` löscht das Archiv.

Einen Update-Knopf gibt es mit Docker nicht. Ab Version 0.21.0 zeigt das Dashboard unter **Updates**, wenn es eine neue Version gibt, samt den Befehlen zum Kopieren.
