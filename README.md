# Papermind

Lokales Dokumentenarchiv mit Volltextsuche, OCR, Galerie, E-Mail-Import, Zugriffsrechten und lesender MCP-Schnittstelle.

- **Einsammeln:** Scannereingang, E-Mail-Postfächer, einzelne Dateien und ganze Ordner. Lose Blätter aus einem Endlos-Scan ordnet Papermind zu Dokumenten.
- **Einordnen:** Titel, Absender, Typ, Datum und Betrag erkennen, Dubletten und leere Seiten finden. Auf Wunsch hilft eine eigene oder eine Online-KI und schreibt Zusammenfassungen.
- **Schützen:** Tresor mit eigenem Passwort für Ausweise und Testament, Zugriff nur für ausgewählte Geräte, Sicherungen mit Post-Quanten-Verschlüsselung.
- **Anpassen:** Dashboard aus frei wählbaren Kacheln, Themes in dunkel und hell, Oberfläche in fünf Sprachen.

<p align="center">
  <img src="papermind-social.png" width="360" alt="Papermind – Dein Archiv. Deine Daten. Backups mit hybrider Post-Quanten-Verschlüsselung">
</p>

## Einblicke

https://github.com/user-attachments/assets/29edece4-cf77-4d60-9d6d-535e0024c7ef

**Erklärvideo** (108 Sekunden, mit Ton, [als Datei](bilder/erklaervideo.mp4)). Es zeigt Suche, eigene Ablageorte, E-Mail-Anhänge, lokale Agenten und die Post-Quanten-Verschlüsselung der Sicherungen. Die Stimme ist computererzeugt. Das Video zeigt noch das frühere Aussehen, die Bilder darunter Version 0.54.0.

Video und Bilder zeigen ein Beispielarchiv mit erfundenen Belegen.

![Dashboard mit der Leiste der Dokumenttypen und Kacheln für Aufgaben, Sicherheit, Sicherungen und Updates](bilder/uebersicht.png)

| Galerie | Suche und Dokumentansicht | Tresor |
| --- | --- | --- |
| ![Galerie mit Vorschaubildern und Tags](bilder/galerie.png) | ![Trefferliste mit geöffneter Beispielrechnung](bilder/dokument.png) | ![Geöffneter Tresor mit Beispielausweis, Impfpass und Testament](bilder/tresor.png) |

## Funktionen im Überblick

Papermind bewahrt das Original auf und arbeitet für OCR, Vorschau und Korrekturen mit separaten Dateien. So lässt sich ein Scan lesbarer machen, ohne die eingegangene Datei zu verändern.

[Dokumente verwalten](#dokumente-verwalten) · [Lose Blätter zuordnen](#lose-blätter-zuordnen) · [Tresor](#tresor) · [KI](#ki-und-langzeitarchivierung) · [Lokale Agenten](#lokale-agenten-anbinden) · [Aussehen](#aussehen) · [Sprache](#sprache) · [Sicherheit](#sicherheit) · [Post-Quanten-Verschlüsselung](#post-quanten-verschlüsselung) · [Sicherungen](#sicherungen-und-wiederanlauf) · [Geräte freigeben](#geräte-im-eigenen-netzwerk-freigeben) · [Installation](#schnellstart-im-lxc) · [Docker](#installation-mit-docker-compose) · [Aktualisieren](Aktualisieren.md) · [Dashboard](#dashboard)

**Was ist nach der Installation verfügbar?** Der LXC-Installer richtet die Webanwendung, die lokale Datenbank, OCR und den IMAP-Abruf ein. Ein Postfach muss zuerst konfiguriert werden. Die folgenden Abschnitte kennzeichnen Funktionen, die separate Dienste, Programme oder Schlüssel brauchen. Ein fehlender Prüfbericht ist keine Bestätigung der Sicherheit.

## Dokumente verwalten

| Bereich | Was du tun kannst |
| --- | --- |
| Eingang | Dateien hochladen, Bearbeitungsstand verfolgen und Fehler erneut prüfen lassen. **Erkennung für alle wiederholen** liest den ganzen Eingang neu, eigene Eingaben bleiben erhalten. **Alle ohne Prüfung übernehmen** legt nach einer Rückfrage alles mit den erkannten Angaben ab, auf Wunsch nur Dokumente ohne Hinweis. Zurückgestelltes, Gesperrtes und Fehlerhaftes bleibt im Eingang. Bei offenen Fällen zeigt Papermind Ursache und nächsten Schritt. Oben steht, warum Dokumente hier liegen und wie viele aus welchem Grund. Arbeitet Papermind im Hintergrund, zeigen Eingang und Dashboard den Fortschritt, das aktuelle Dokument und den laufenden Schritt. |
| OCR und Seiten | Vorhandenen PDF-Text nutzen, Scans mit Tesseract durchsuchbar machen, die Ausrichtung korrigieren und leere Seiten aus der Arbeitskopie entfernen. Bei unklarer Leerseitenerkennung bleibt die Seite erhalten. Zeigt sie neben anderen Seiten mit Text nur Flecken, Falten oder Lochung, verlangt sie keine Prüfung. Handschrift, Stempel und Bilder ohne erkannten Text melden sich weiterhin, eine einzelne kleine Ziffer kann übersehen werden. Liegt eine Seite vermutlich gedreht, ohne dass Papermind sie sicher ausrichten kann, erscheint ein Hinweis. Eine Seite von Hand drehen und mit **Ausrichtung speichern** übernehmen, dann liegt sie in jeder Vorschau und in der Galerie richtig. Beim Ablegen wird die gezeigte Ausrichtung mitgespeichert. **Text neu lesen** erkennt danach den Text der gedrehten Seite. Das Original bleibt unverändert. |
| Suchläufe | Das ganze Archiv, nur den Eingang oder nur Abgelegtes nach Dubletten, fehlerhaften Dokumenten, verdrehten und leeren Seiten durchsuchen. Was gesucht wird, wählst du vorher aus. Ein Suchlauf ändert nichts. Funde korrigierst du danach einzeln oder gemeinsam, oder du blendest sie aus. Weggelassene leere Seiten fehlen nur in der Arbeitskopie und lassen sich zurückholen. |
| Einordnung | Titel, Absender, Dokumenttyp, Datum, Referenz, Betrag, Fälligkeit und Tags pflegen. Einen korrigierten Typ mit **Typ für alle ähnlichen Dokumente übernehmen** auf gleichartige Dokumente übertragen, vorher zeigt eine Liste zum Abwählen alle Treffer. Schreibweisen eines Absenders zusammenführen, Textregeln testen und erst danach aktivieren. |
| Suche | Volltext und Metadaten durchsuchen, nach Absender, Typ, Tags und Zeitraum filtern. Nach Dokument- oder Eingangsdatum in beiden Richtungen sortieren. Häufige Suchen wie „Letzte Woche“ speichern und Tags als Favoriten anheften. |
| Galerie | Vorschaubilder filtern, durch Dokumente und Seiten blättern, im Fenster vergrößern, einpassen und drehen. **Ausrichtung speichern** übernimmt eine gedrehte Seite für alle Vorschauen. Rechts daneben stehen Registerkarten für Metadaten, Zusammenfassung, erkannten Text und Verlauf. Titel bearbeiten oder mehreren Dokumenten gemeinsam Tags hinzufügen und entfernen. |
| Dubletten | Papermind vergleicht jedes neue Dokument mit dem ganzen Archiv und prüft den vorhandenen Bestand im Hintergrund. Es erkennt auch einen zweiten Scan desselben Blatts. Dafür vergleicht es zuerst Text, Daten und Zahlen und legt dann die Seitenbilder übereinander. Schon eine andere Ziffer schließt eine Dublette aus. Ein nachträglicher Stempel oder eine Notiz auf dem Text allerdings auch. Fotos und Blätter mit sehr wenig Text vergleicht es nicht. Beide Dokumente stehen nebeneinander, gelöscht wird nur nach Bestätigung in den Papierkorb. |
| Komplettscan | Vorhandene Dokumente noch einmal durchgehen, zum Beispiel mit einer neuen KI. Zusammenfassung, Metadaten und Texterkennung wählst du einzeln aus. Auf Wunsch erledigt das ein Hintergrunddienst mit einstellbarer Rechenzeit. Jedes Dokument bekommt einen Eintrag im Verlauf mit Datum, KI-Modell und dem, was neu gemacht wurde. [Mehr dazu](#komplettscan-und-hintergrunddienst) |
| Daten und Verlauf | Jedes Dokument zeigt unter **Daten und Verlauf** das Datum im Text, das Erstelldatum aus der Originaldatei, das Dateidatum vor dem Import, den Import mit seinem Weg und die letzte Änderung. Darunter steht, was mit dem Dokument passiert ist, mit altem und neuem Wert jeder Angabe. Das Erstelldatum liest Papermind auch aus vorhandenen Dokumenten nach. Das Dateidatum kennt es nur beim Import im Browser und aus dem eigenen Scannereingang, ab Version 0.43. Bei älteren Dokumenten ergänzt es ein erneuter Import derselben Datei. |
| Verlauf und Papierkorb | Frühere Verarbeitungsstände aufrufen und Dokumente wiederherstellen. Beim Verschieben in den Papierkorb werden Freigaben entzogen. Nach einer Wiederherstellung müssen sie neu vergeben werden. |
| Tresor | Ausweise, Testament und andere wichtige Unterlagen mit eigenem Passwort verschlüsselt ablegen, auch direkt als Foto. Vorhandene Dokumente und Fotos aus dem Archiv dorthin verschieben. [Mehr dazu](#tresor) |
| Migration und Export | Einen Paperless-Standardexport über die Kommandozeile prüfen und übernehmen. Dateien und Metadaten mit Prüfsummen exportieren und in ein neues Ziel zurückimportieren. Ein solcher Export ist unverschlüsselt und gehört auf einen geschützten Datenträger. Notizen, eigene Felder und Speicherpfade aus Paperless werden nicht übernommen. Der Prüflauf nennt ihre Anzahl und alle Dokumente, die ausgelassen werden. |

**Dateiformate.** PDF, JPEG, PNG, TIFF (auch mehrseitig), TXT und EML werden direkt verarbeitet. Sehr große Fotos werden nur für die Arbeitskopie verkleinert. HEIC und HEIF benötigen `heif-convert`. Für DOC, DOCX, XLS, XLSX, ODT und ODS benötigt die isolierte Linux-Vorschau zusätzlich LibreOffice. Passwortgeschützte Dateien können eine manuelle Prüfung erfordern.

### E-Mail und Scanner

Unter **Einstellungen → E-Mail-Konten → Importregeln** lassen sich je Postfach mehrere Regeln anlegen, bearbeiten und pausieren. Die Vorschau beschreibt die Wirkung vor dem Speichern. Der Verbindungstest öffnet den Posteingang nur lesend.

- Der eingerichtete IMAP-Dienst prüft aktive Konten alle fünf Minuten über TLS auf Port 993. Betreff, Zeitraum und Dateimuster bestimmen, welche Nachrichten oder Anhänge infrage kommen.
- Jede Regel kann die Nachricht als EML, passende Anhänge oder beides übernehmen und Dokumenttyp sowie Tags vorgeben. Eine weitergeleitete Nachricht zählt als EML-Anhang. Auch ihre eigenen Anhänge werden berücksichtigt, bei mehrfacher Weiterleitung nur die der ersten Ebene. Erst nach erfolgreicher Verarbeitung aller ausgewählten Dateien setzt Papermind die Markierung dieser Regel.
- „Als gelesen markieren“ berücksichtigt ungelesene Nachrichten. Ein IMAP-Kennzeichen kann auch bereits gelesene Nachrichten erfassen. Regeln laufen der Reihe nach. Eine frühere Markierung kann die Treffer späterer Regeln verändern.
- **Scannereingang.** Papermind holt neue PDF-Dateien von selbst aus einem Ordner ab und entfernt sie dort, sobald das Original im Archiv geprüft ist. Mehr dazu [im nächsten Abschnitt](#scannereingang).
- **Optionale Scannerverteilung.** Ein separater Dienst kann einen vorhandenen Scanordner abholen. Im Betrieb mit zweiter Originalablage wird die Quelldatei erst entfernt, wenn Archiv und Speicher den Empfang bestätigt haben. Diese doppelte Bestätigung setzt den Verteilerdienst voraus.

#### Scannereingang

Unter **Einstellungen → Scannereingang** gibt es zwei Möglichkeiten:

- **Standardordner:** Er ist nach der Installation aktiv. Im LXC und auf dem Raspberry Pi mit `install.sh` ist das `/var/lib/papermind-lxc/data/scannereingang`, mit Docker `/scans` im Container.
- **Eigener Ordner:** Pfad eingeben, **Pfad prüfen**, dann **Übernehmen**. Der Ordner muss existieren, für das Konto `papermind-app` beschreibbar sein und unter `/srv`, `/mnt` oder `/media` liegen. Mit Docker wird ein Ordner des Rechners stattdessen in `.env` eingetragen, siehe [Docker](#installation-mit-docker-compose).

Der Scanner erreicht den Ordner nur über eine Netzwerkfreigabe. Der Installer richtet keine ein. Die Seite **Anleitung: Scanner verbinden** in den Einstellungen zeigt die Befehle dafür.

- Übernommen werden nur PDF-Dateien direkt im Ordner, keine Unterordner und keine Bilder. Eine Datei muss zwei Minuten unverändert sein, damit kein halber Scan im Archiv landet.
- **Nur einen Ordner für neue Scans angeben.** Papermind entfernt dort jede PDF-Datei nach der Übernahme. Die Prüfung nennt vorher die Anzahl.
- Nicht lesbare Dateien bleiben liegen. Der Eingang nennt den Grund, und Papermind versucht es später erneut.
- Der eigene Pfad steht nicht in Sicherungen. Nach einer Wiederherstellung gilt zuerst wieder der Standardordner, damit eine Testkopie keine Scans abholt.

**Mit Scannerverteilung** bleibt der eingebaute Eingang aus. Sobald sich ein Verteiler einmal gemeldet hat, zeigt dieselbe Seite dessen aktiven Pfad. Freigabe auswählen und einen vorhandenen Unterordner angeben oder für den Hauptordner das Feld leer lassen. **Pfad prüfen** zählt PDFs ohne Import. Erst **Übernehmen** und die Bestätigung wechseln den Eingang. Dabei muss der alte Ordner frei von wartenden PDFs und offenen Löschvorgängen sein. Bei geänderter PDF-Anzahl im Ziel erneut prüfen. Der Scanner selbst muss auf denselben Pfad eingestellt werden. Zur Auswahl stehen nur Freigaben, die vorher angelegt, am Server des Verteilers eingebunden und in seiner Konfiguration eingetragen wurden. Wird der Verteiler dauerhaft entfernt, im Datenordner die Datei `scanner-control.json` löschen, dann übernimmt der eingebaute Eingang.

### Lose Blätter zuordnen

Nach einem Endlos-Scan liegen oft Blätter aus mehreren Briefen durcheinander, entweder in einer gemeinsamen PDF oder als einzelne Dateien. Papermind vergleicht die gescannten Blätter im Eingang und schlägt vor, welche zusammengehören.

- **Woran es das erkennt:** Seitenzahlen, Datum, Rechnungs-, Kunden- und Aktennummern, Absender, Wortwahl, fortlaufende Paragrafen und das Schriftbild. Unter jedem Vorschlag stehen die Gründe und wie sicher er ist. Fehlt laut Seitenzahl ein Blatt, wird es genannt. Der Vergleich läuft lokal und ohne KI-Dienst.
- **Prüfen und übernehmen:** Im **Eingang** auf **Blätter zuordnen** klicken. Neben jeder Nummer steht ein kurzer Text aus dem Inhalt, meist Absender und Betreff. Blätter lassen sich ordnen, drehen und verschieben, einzeln oder als ganzes Dokument auch durch Ziehen auf ein anderes. **Als ein Dokument speichern** übernimmt einen einzelnen Vorschlag, **Alle übernehmen** alles auf der Seite. Enthält ein Scan mehrere Dokumente, entstehen sie nach einer Rückfrage gemeinsam. Gedrehte Blätter bleiben auch im neuen Dokument gedreht. Danach läuft die Texterkennung für sie neu.
- **Falscher Vorschlag:** **Einzeln behalten** lässt die Dokumente, wie sie sind. Papermind merkt sich das und schlägt sie nicht wieder gemeinsam vor. Enthält der Vorschlag nur Blätter eines Scans, heißt der Knopf **Scan nicht aufteilen**. **Herausnehmen** entfernt ein einzelnes Blatt aus dem Vorschlag, es bleibt im Archiv.
- **Nichts geht verloren:** Die bisherigen Scans kommen unverändert in den Papierkorb. Freigaben gelten für die neuen Dokumente nicht weiter. Von Hand vergebene Tags werden übernommen. Leere und entfernte Blätter bleiben nur im bisherigen Scan.
- **Leere Blätter und Papierkorb:** Vermutlich leere Blätter stehen unten unter **Kommen in den Papierkorb** und gelangen in kein neues Dokument. Jedes andere Blatt lässt sich mit **Papierkorb** ebenfalls dorthin legen. Es verlässt damit das Archiv, sobald du übernimmst oder dort **Jetzt in den Papierkorb** wählst. Bis dahin holt **Zurückholen** es wieder. Schwache Notizen und Stempel gelten nicht als leer, durchscheinende Rückseiten manchmal auch nicht. Unter **Einstellungen → Leere Seiten** können Administratoren die Erkennung für den Scannereingang und für importierte Dateien einzeln abschalten. In bereits zugeordneten Dokumenten sucht Papermind nicht erneut nach leeren Blättern und lässt die Blätter zusammen.
- **Beidseitige Scans:** Mit **Beidseitig gescannt** bleiben Vorder- und Rückseite eines Blatts zusammen. Papermind schaltet das für einen Scan selbst ein, wenn nur Rückseiten leer waren.
- **Automatische Ablage:** Ein Scan, der erkennbar mehrere Dokumente enthält, wartet mit einem Hinweis im Eingang. Einzelne Blätter, die schon automatisch abgelegt wurden, lassen sich für die letzten 7 Tage einbeziehen.

Verglichen werden höchstens 200 Blätter auf einmal. Der Vorschlag kann falsch sein, vor allem bei Folgeseiten ohne Seitenzahl, Nummer oder Absender.

### Tresor

Links auf **Tresor** klicken, ein eigenes Passwort wählen und den Wiederherstellungsschlüssel ausdrucken oder abschreiben. Der Tresor gehört dem Administrator, andere Konten, Agenten, Suche und KI sehen ihn nicht.

- **Aufnehmen:** **Foto aufnehmen** öffnet auf dem Handy die Kamera. Vorder- und Rückseite kommen in einen Eintrag. **Dateien auswählen** nimmt jede Art von Datei an. Die Originale auf dem eigenen Gerät bleiben dort liegen.
- **Aus dem Archiv verschieben:** Im geöffneten Dokument auf **In den Tresor** klicken oder in der Galerie mehrere markieren. Papermind verschlüsselt Original und Seitenbilder, liest sie zur Kontrolle zurück und löscht das Dokument danach endgültig aus dem Archiv, mit Text, Zusammenfassung, früheren Werten und Freigaben. Dubletten und ursprüngliche Scans mit demselben Inhalt nennt es vorher. Der erkannte Text kommt nicht mit.
- **Tags:** Einträge in der Übersicht ankreuzen und darüber einen Tag anklicken oder neu anlegen, zum Beispiel für jede Person. Alle Tags stehen in der Seitenleiste und filtern per Klick. Sie gelten nur im Tresor und sind mitverschlüsselt.
- **Ansehen:** Fotos, Seitenbilder und die Seiten einer PDF erscheinen direkt im Eintrag, in der Übersicht steht ein Vorschaubild. Textdateien, Mails, DOCX, XLSX, ODT und ODS zeigt der Tresor vereinfacht als Text, weil nur der Browser sie lesen kann. DOC und XLS haben keine Vorschau. HEIC und TIFF zeigt nur Safari an. **PDF öffnen** nutzt einen eigenen Tab. Der bleibt auch nach dem Sperren offen, bis du ihn schließt.
- **Sperren:** Nach fünf Minuten ohne Eingabe oder mit **Sperren** vergisst der Browser den Schlüssel.
- **Passwort vergessen:** Mit dem Wiederherstellungsschlüssel setzt du ein neues. Fehlt beides, ist der Inhalt verloren. Den Tresor leert dann nur `python -m archiv vault-reset` auf dem Server.

**Verfahren.** Ein zufälliger 256-Bit-Schlüssel schützt die Einträge mit AES-256-GCM, jede Datei hat zusätzlich einen eigenen. Er liegt nur verschlüsselt auf dem Server, einmal über das Passwort (PBKDF2-SHA-256, 1.000.000 Runden) und einmal über den Wiederherstellungsschlüssel (160 Bit, HKDF). Verwendet werden nur Funktionen des Browsers.

**Grenzen.**

- Der Server sieht Anzahl, Größe und Zeitpunkt der Einträge, aber keine Titel oder Dateinamen. Im Ereignisprotokoll bleibt stehen, dass ein Dokument mit dieser Nummer verschoben wurde.
- Wer den Server oder dein Gerät übernimmt, kann die Seite verändern und das Passwort beim nächsten Öffnen abfangen. Dagegen hilft keine Verschlüsselung im Browser.
- Ältere Sicherungen, Snapshots, der letzte Stand vor einem Update und Zweitkopien enthalten ein verschobenes Dokument weiterhin lesbar. Auf dem Datenträger können gelöschte Dateien bis zum Überschreiben wiederherstellbar sein. Was eine Online-KI früher gelesen hat, holt der Tresor nicht zurück.
- Ein separater Prüfdienst kennt den Tresor nicht von selbst und meldet verschobene Dokumente als fehlend. Die Tabelle `erased` nennt ihm Nummer und Prüfsumme.
- Neue Archivsicherungen enthalten den Tresor verschlüsselt. Im unverschlüsselten **Export** fehlt er. Eine Sicherung mit Tresor lässt sich erst ab Version 0.48 wiederherstellen.

### Ganze Ordner importieren

**Importieren → Ordner auswählen** liest einen Ordner ein, auch einen verbundenen Netzwerkordner. **Unterordner mit durchsuchen** legt fest, ob auch die Ordner darin dazugehören. Papermind zeigt zuerst alle lesbaren Dateien. Erst **Importieren** überträgt die ausgewählten in den Eingang. Ein Balken zeigt den Fortschritt, **Anhalten** beendet die Übertragung. Die Dateien im Ordner bleiben unverändert.

- **Gleicher Dateiname:** Papermind markiert Dateien, deren Name schon im Archiv ist. Stimmt auch die Größe überein, ist die Datei abgewählt. **Vergleichen** zeigt Größe, Datum und die erste Seite aus dem Archiv und öffnet die neue Datei in einem eigenen Tab.
- **Gleicher Inhalt:** Eine genau gleiche Datei wird nie doppelt gespeichert, auch nicht unter anderem Namen. Liegt sie im Papierkorb, holt der Import sie zurück. Ähnliche Dokumente findet Papermind nach der Verarbeitung.
- **Browser:** Manche Browser auf dem Handy können keine Ordner auswählen. Dort fehlt der Knopf.

### Größte erlaubte Datei

Unter **Einstellungen → Dateigröße** legen Administratoren fest, wie groß eine Datei sein darf. Üblich sind 100 MB, möglich sind 50 bis 500 MB. Das Limit gilt für den Scannereingang, den Import im Browser und die Übernahme aus Paperless. Große Dateien belegen beim Verarbeiten ein Mehrfaches ihrer Größe auf dem Speicher. Je Datei bleiben höchstens 200 Seiten möglich, je E-Mail 40 MB. Ein separater Scannerverteiler muss das Limit über `scanner_bridge` abfragen, sonst gilt dort sein eigenes.

### Aussehen

Unter **Einstellungen → Aussehen** wählen Administratoren Theme, Akzentfarbe und Hintergrund. Zur Wahl stehen Glut, Ozean, Wald, Nordlicht, Graphit, das helle Theme Papier und Klassisch, das Aussehen bis Version 0.35. Dazu kommen Rosé, Pfirsich, Vanille, Minze, Himmel und Lavendel in Pastelltönen, jeweils dunkel und hell. Die Seite zeigt jede Auswahl sofort als Vorschau, sie gilt erst nach **Speichern**, dann für alle Seiten, Geräte und Benutzer, auch für die Anmeldeseite. Eigene Farben passt Papermind in der Helligkeit an, damit Texte lesbar bleiben. Der Hintergrund zeigt Farbverläufe in der Farbe des Themes, von **Leuchtend** über **Gedämpft** und **Dunkel** bis **Sehr dunkel**. **Einfarbig** schaltet ihn ab. Schrift und Bilder liegen in Papermind, es wird nichts aus dem Internet geladen. Die Schrift Geist steht unter der [SIL Open Font License](archiv/static/geist-LICENSE.txt).

### Sprache

Unter **Einstellungen → Sprache** wählen Administratoren Englisch, Deutsch, Französisch, Spanisch oder Italienisch. Die Auswahl gilt für alle Benutzer und für die Anmeldeseite. Eine neue Installation startet auf Englisch, eine bestehende bleibt beim Update auf Deutsch. Dokumente, Dokumenttypen und Tags ändern sich nicht. Die Erkennung und die mitgelieferten Dokumenttypen und Tags sind weiterhin auf deutsche Dokumente ausgelegt, auch der Einrichtungsassistent und die Befehle im Terminal sind deutsch.

Der deutsche Text im Programm ist zugleich der Schlüssel, `archiv/locales/<Code>.json` enthält die Übersetzungen. Für eine weitere Sprache kommt eine solche Datei dazu, dazu je ein Eintrag in `LANGUAGES` (`archiv/i18n.py`) und in `locale` (`archiv/static/i18n.js`). `tests/test_i18n.py` meldet jeden Text, der in einer Sprache fehlt.

### Eigener Name

Unter **Einstellungen → Name** können Administratoren den angezeigten Namen ändern, zum Beispiel um mehrere Installationen zu unterscheiden. Er erscheint oben links, im Browser-Tab und auf der Anmeldeseite, dort auch ohne Anmeldung. Ein leeres Feld stellt „Papermind“ wieder her. Der Name liegt im Archiv und bleibt bei Updates und in Sicherungen erhalten.

### Einstellungen und Ansichten sichern

Unter **Einstellungen → Sichern und Wiederherstellen** speichern Administratoren alle Einstellungen und Ansichten als benannten Stand, zum Beispiel vor einem Umbau. Enthalten sind Aussehen, Sprache, Kacheln und ihre Größe, Filter, Favoriten, Ablageregeln, Schreibweisen von Absendern, der Name, die KI-Verbindung ohne Schlüssel, der Hintergrunddienst und die Auswahl der Suchläufe. Ein Stand lässt sich als Datei speichern und auf einem anderen Papermind einspielen. Vor jedem Wiederherstellen sichert Papermind den bisherigen Stand von selbst.

Nicht enthalten sind Passwörter, Schlüssel, Benutzer, Agenten, E-Mail-Konten, Freigaben, der Scannerordner und Dokumente. Dafür brauchst du eine [Sicherung des Archivs](#sicherungen-und-wiederanlauf). Weicht die Adresse der KI von der jetzigen ab, bleibt die KI nach dem Wiederherstellen ausgeschaltet, bis du sie selbst einschaltest.

### KI und Langzeitarchivierung

Papermind kann eine KI nach Titel, Typ, Zusammenfassung, Tags, Absender, Datum, Referenz, Betrag und Fälligkeit fragen. Absender und die übrigen Angaben übernimmt es nur in leere Felder und nur, wenn sie im erkannten Text stehen. Beim Prüfen holt **Leere Felder von der KI ausfüllen lassen** einen Vorschlag für ein einzelnes Dokument. Geeignet ist jedes Programm mit OpenAI-Schnittstelle, zum Beispiel Ollama, LM Studio oder llama.cpp. An der KI selbst musst du nichts anpassen, Papermind schickt alle Anweisungen mit.

1. Öffne **Einstellungen → KI** und trage die Adresse ein, zum Beispiel `http://192.168.1.20:11434`. Läuft die KI auf einem anderen Rechner, muss sie dort Verbindungen aus dem Netzwerk annehmen. In Docker steht `localhost` für den Container, nimm deshalb die Netzwerkadresse des Rechners.
2. Klicke auf **Verbindung prüfen** und wähle eines der gefundenen Modelle.
3. Setze den Haken bei **Neue Dokumente von dieser KI einordnen lassen** und klicke auf **Speichern**.

Papermind fragt die KI dann nacheinander nach jedem unbearbeiteten Dokument im Eingang, zu dem es noch keinen KI-Vorschlag gibt. Fehlt der Absender, holst du mit **KI noch einmal fragen** auch für ältere Vorschläge die fehlenden Angaben nach. Es schickt dafür den erkannten Text, bei mehr als 6600 Zeichen einen Auszug. Bei **KI im eigenen Netzwerk** sind nur Adressen im eigenen Netzwerk erlaubt. Ohne `https` läuft der Text dort unverschlüsselt. Einen Schlüssel brauchst du nur, wenn deine KI einen verlangt. Er wird in der Datenbank des Archivs gespeichert und nicht wieder angezeigt. Ein bereits getrennt eingerichteter KI-Dienst arbeitet unverändert weiter. Schalte die Verbindung hier nur ein, wenn sie ihn ersetzen soll.

**Eigenes Zertifikat:** Beginnt die Adresse mit `https://` und stammt das Zertifikat aus deinem eigenen Netzwerk, klappe **Eigenes Zertifikat** auf. Wähle dort die Datei deiner Zertifizierungsstelle oder füge den Text ein, der mit `-----BEGIN CERTIFICATE-----` beginnt. Es gilt nur für die Verbindung zur KI. Der Server selbst bleibt unverändert. Trage nie einen privaten Schlüssel ein, Papermind lehnt ihn ab. Das Feld gibt es nur bei **KI im eigenen Netzwerk**.

#### Dokumente zusammenfassen

Öffne links **Zusammenfassungen** und suche ein Dokument aus, oder klicke in der Suche bei einem Dokument auf **Zusammenfassen**. Deine KI schreibt Titel, Datum, Absender, die wichtigsten Punkte, Beträge, Fristen und Aufgaben auf. Das läuft im Hintergrund und hat Vorrang vor neuen Dokumenten im Eingang. Die Zusammenfassung bleibt gespeichert, du kannst sie neu schreiben lassen, löschen oder als MD-Datei speichern. Angaben und Ablage des Dokuments ändert sie nicht.

Dokumente mit mehr als 6600 Zeichen liest die KI vollständig in mehreren Abschnitten und fasst ihre Notizen danach zusammen. Das braucht entsprechend länger, bei einer Online-KI auch mehr Tokens. Die eingestellte Wartezeit gilt je Abschnitt. Findet Papermind ein Datum oder einen Betrag aus der Zusammenfassung nicht im erkannten Text, steht darüber ein Hinweis. Andere Fehler der KI fallen so nicht auf. Prüfe Wichtiges deshalb am Original.

**Eigene Vorlage:** Unter **Vorlage anpassen** steht der Text, mit dem Papermind der KI die Zusammenfassung beschreibt. Er ist in Markdown geschrieben und bis zu 4000 Zeichen lang. Ändere dort Gliederung, Länge oder Sprache, zum Beispiel „Schreibe nur drei Stichpunkte“. Du kannst ihn als MD-Datei speichern, in einem anderen Programm bearbeiten und wieder öffnen. Die Vorlage ist auch in den [gesicherten Einstellungen](#einstellungen-und-ansichten-sichern) enthalten.

#### Komplettscan und Hintergrunddienst

Öffne links **Komplettscan** und wähle aus, was Papermind neu machen soll: **Zusammenfassungen**, **Metadaten** oder **Texterkennung (OCR)**. Voreingestellt sind nur Dokumente, bei denen etwas fehlt. Das sind Dokumente ohne aktuelle Zusammenfassung, Dokumente, die das eingetragene Modell noch nicht gelesen hat, und Dokumente mit Lesefehlern. Du kannst auch alle nehmen. Der Scan läuft im Hintergrund, neue Dokumente haben Vorrang. Du kannst ihn anhalten, fortsetzen und beenden. Wechselst du währenddessen die KI, hält er an.

- **Deine Angaben bleiben:** Bei Dokumenten, die du selbst bearbeitet oder bestätigt hast, füllt die KI nur leere Felder aus. Titel und Tags ändert sie dort nicht. Ein Feld, das du geleert hast, bleibt leer, sofern der Verlauf das festgehalten hat (ab Version 0.43). Hat Papermind ein Dokument allein abgelegt, übernimmt es bessere Angaben nur, wenn der Text sie belegt.
- **Ablage:** Was abgelegt ist, bleibt abgelegt. Unbearbeitete Dokumente im Eingang prüft Papermind nach den üblichen Regeln und legt sie danach möglicherweise ab.
- **Freigaben:** Bekäme ein Agent durch neue Angaben Zugriff auf ein Dokument, ändert Papermind nichts.
- **Texterkennung:** Sie legt je Dokument eine weitere Fassung an und braucht dafür Speicherplatz. Klappt sie nicht, bleibt der bisherige Text.
- **Verlauf:** Jedes Dokument bekommt einen Eintrag mit Datum, KI-Modell und dem, was neu gemacht wurde.

Unter **Einstellungen → Hintergrunddienst** erledigt Papermind dieselben Aufgaben laufend von selbst, immer nur dort, wo etwas fehlt. Der Regler legt die Rechenzeit fest: Bei 50 % pausiert der Dienst nach jedem Dokument so lange, wie er daran gearbeitet hat. Während er ein Dokument bearbeitet, nutzen Texterkennung und KI die volle Leistung. Der Dienst ist zuerst ausgeschaltet. Eine Online-KI verwendet er erst nach deiner Zustimmung. Auf dem Dashboard zeigt die Kachel **Hintergrunddienst**, was er gerade macht und was er zuletzt erledigt hat. **Lauf** zählt die Dokumente, bei denen zu Beginn des Laufs etwas fehlte, **Gesamt** alle Dokumente, bei denen nichts mehr zu tun ist. Was erledigt ist, merkt sich der Dienst auch über einen Neustart hinweg.

#### Online-KI, zum Beispiel Hetzner

Hast du keine eigene KI, kannst du einen Online-Anbieter mit OpenAI-Schnittstelle verwenden. **Dabei verlassen die erkannten Texte deiner Dokumente das eigene Netzwerk.** Papermind schickt sie erst, wenn du dem ausdrücklich zugestimmt hast, und nur verschlüsselt. Originale und Bilder werden nicht verschickt. Für eine andere Adresse musst du neu zustimmen.

1. Lege in der [Hetzner Console](https://console.hetzner.com/projects) in deinem Projekt unter **Inference** einen Schlüssel an und setze eine monatliche Ausgabengrenze. [Anleitung von Hetzner](https://docs.hetzner.com/ai/inference-api/getting-started/creating-an-inference-token/)
2. Wähle in Papermind unter **Einstellungen → KI** den Eintrag **Online: Hetzner** und füge den Schlüssel ein.
3. Klicke auf **Verbindung prüfen** und wähle ein Modell für Text. Modelle für Embeddings wie `bge-m3` eignen sich nicht.
4. Lies den Hinweis, setze beide Haken und klicke auf **Speichern**.

Für andere Anbieter wähle **Online: anderer Anbieter** und trage die Adresse aus deren Anleitung ein. Kosten und Datenschutz regelt der jeweilige Anbieter. Hetzner beschreibt beides in seiner [Dokumentation](https://docs.hetzner.com/ai/inference-api/data-protection/). Bei welchem Anbieter ein Vorschlag entstanden ist, steht im Ereignisprotokoll des Dokuments. Zum Abschalten entferne den Haken bei **Neue Dokumente von dieser KI einordnen lassen**.

**Tokenverbrauch:** Die Dashboard-Kachel **Anfragen gesendet** zeigt die verwendeten Modelle, den letzten Zugriff und wie viele Tokens die KI heute und in den letzten 30 Tagen gebraucht hat. Gezählt wird, was die KI mit jeder Antwort selbst meldet, Papermind schätzt nichts. Abgebrochene Anfragen fehlen, für die Kosten zählt die Abrechnung des Anbieters. Ein getrennt eingerichteter KI-Dienst wird nicht erfasst.

Unter der Verbindung stellst du die Wartezeit für eine Anfrage ein. Der Regler erlaubt 1 bis 18 Minuten, voreingestellt sind 8 Minuten. Bei langsamer KI oder großen Dokumenten empfiehlt sich ein höherer Wert.

Wähle die Modellgröße und eine Beispielgröße und klicke auf **Richtwert übernehmen**, um einen festen Wert vorzuschlagen. Im Automatikmodus entscheidet die tatsächliche Seitenzahl der erkannten Fassung. Die Beispielgröße zeigt dann nur eine Vorschau. Klicke auf **Speichern**, um die Auswahl ab der nächsten Anfrage zu verwenden.

| Modellgröße | 1–5 Seiten | 6–20 Seiten | 21–50 Seiten | 51–200 Seiten |
|---|---:|---:|---:|---:|
| Bis 4B | 3 Min. | 5 Min. | 7 Min. | 9 Min. |
| Über 4B bis 8B | 5 Min. | 8 Min. | 10 Min. | 12 Min. |
| Über 8B bis 14B | 7 Min. | 10 Min. | 13 Min. | 16 Min. |
| Über 14B | 9 Min. | 12 Min. | 15 Min. | 18 Min. |

Die Werte sind grobe Schätzungen für die gesamte Anfrage inklusive Modellstart und Wiederholungen. Der Dienst arbeitet bei langen Dokumenten mit einem Textauszug. Eigene Fristen des KI-Servers können früher greifen. Die Modellgröße dient der Schätzung und wechselt das installierte Modell nicht.

Für die **Texterkennung** berechnet Papermind die Frist separat. Pro OCR-Durchgang sind es 4 Minuten für die erste Seite und 20 Sekunden für jede weitere zu erkennende Seite. Für eine einzelne Seite gilt innerhalb von Tesseract weiterhin eine Grenze von 60 Sekunden. Bei einem Abbruch bleibt das Original erhalten.

Fotobeschreibungen gehören nicht dazu, sie brauchen einen **separaten lokalen KI-Dienst**. Die automatische Ablage gleicht Vorschläge mit dem erkannten Text ab. [Wann eine Prüfung nötig ist](#automatische-ablage). Eine zusätzliche lokale Bildprüfung kann unklare Leerseiten beurteilen.

Für die **PDF/A-Archivierung** erzeugt und prüft ein separater Dienst bei Bedarf zusätzliche Archivkopien für Scans und E-Mail-Importe. Das Dashboard zeigt den Prüfstand. PDF/A dient der langfristigen Lesbarkeit. Ob eine Datei seit der Archivierung verändert wurde, prüft Papermind gesondert.

### Lokale Agenten anbinden

Ein angebundener Agent stellt selbst Anfragen an Papermind: Er sucht Dokumente, ruft ihre Angaben ab und liest mit deiner Erlaubnis ihren Text. Bei der [KI](#ki-und-langzeitarchivierung) ist es umgekehrt, dort fragt Papermind. Wie viele Tokens ein Agent verbraucht, erfährt Papermind nicht. Auch sein Modell nennt er nicht. Die Dashboard-Kachel **Anfragen erhalten** zeigt deshalb die Zahl seiner Anfragen und den letzten Zugriff.

Die Grafik unter **Einstellungen → Agenten** zeigt den letzten erfolgreichen MCP-Kontakt und die Anzahl der erfolgreichen Anfragen der letzten 24 Stunden pro Zugang. Die Anzeige aktualisiert sich alle vier Sekunden, solange die Seite sichtbar ist. Grün kennzeichnet eine gerade laufende Anfrage, Türkis einen erfolgreichen Kontakt in den letzten fünf Minuten. Bei längeren Pausen markiert eine gestrichelte violette Linie den zuletzt aktiven Zugang. Kurze Anfragen können zwischen zwei Aktualisierungen enden. Der Kontaktverlauf beginnt nach einem Schlüsselwechsel neu.

Administratoren können unter **Einstellungen → Agenten → Agent anbinden** einen lokalen Assistenten einrichten. Er muss MCP über Streamable HTTP unterstützen und alle Daten im lokalen Netz verarbeiten.

1. Namen und Leserechte wählen. **Nur verbinden** startet ohne Dokumentzugriff. Alternativ alle aktuellen und künftigen bestätigten Ablagen mit Metadaten oder mit Volltext ausdrücklich freigeben. Eingang und Papierkorb bleiben gesperrt.
2. **Schlüsseldatei speichern** und auf dem Rechner des Agenten geschützt ablegen. Die Datei ist nur einmal verfügbar. Niemals den Schlüssel in den Chat einfügen.
3. **Prompt kopieren** und im lokalen Agenten einfügen. Der Prompt enthält die Serveradresse und den Dateinamen. Kann der Agent seine Einstellungen bearbeiten, richtet er die Verbindung ein und ruft `check_connection` auf. Dieser Test liest keine Dokumente. Die Bestätigung erscheint in Papermind.

Für eine manuelle Einrichtung die angezeigte interne Serveradresse mit dem Pfad `/mcp/agent` und dem Schlüssel als Bearer-Token verwenden. Der lokale Proxy muss POST auf diesem Pfad vom Gerät des Agenten zulassen. Der bisherige Adapter über `python -m archiv.mcp` mit `ARCHIV_URL` und `ARCHIV_CLIENT_KEY` bleibt verfügbar.

Bei bestehenden Zugängen unter **Verwalten** den Prompt erneut anzeigen. Papermind speichert nur den Prüfwert des Schlüssels. Bei Verlust unter **Verwalten → Schlüssel und Zugang** einen neuen Schlüssel erstellen. Der alte Schlüssel verliert dabei sofort seine Gültigkeit.

Unter **Verwalten** gilt immer genau eine Auswahl.

| Auswahl | Zugriff |
|---|---|
| Einzelfreigaben | Pro Dokument unter **Freigaben** oder **Details und Freigaben** einstellbar. |
| Nach Kriterien | Einer der ausgewählten Dokumenttypen und alle weiteren gesetzten Kriterien müssen passen. Das Dokumentdatum zählt einschließlich beider Grenzen. Bei aktiver Datumsgrenze bleiben undatierte Dokumente gesperrt. Absender und Tag müssen genau übereinstimmen. |
| Alle abgelegten Dokumente | Alle bestätigten und fertig verarbeiteten Dokumente außerhalb des Papierkorbs. |

Kriterien und Gesamtauswahl gelten auch für neue oder wiederhergestellte Dokumente. Frühere Einzelfreigaben ruhen in diesen beiden Modi und gelten wieder beim Wechsel zurück. Bei **Nur Metadaten** sind Volltextsuche und Seitenabruf gesperrt. **Vorschau prüfen** zeigt die Anzahl der erreichbaren Dokumente und Volltextfreigaben. Erst **Zugriff speichern** aktiviert die Änderung. Auch eine Pause wird so gespeichert. Beim Entfernen eines Agenten erlöschen Schlüssel und Freigaben.

## Sicherheit

### Zugriff auf das Archiv

| Schutz | Umsetzung |
| --- | --- |
| Anmeldung | Benutzernamen und mit Argon2 gehashte Passwörter, Begrenzung fehlgeschlagener Anmeldungen und zeitlich begrenzte Sitzungen. Änderungen über die Weboberfläche erfordern einen CSRF-Schutzwert. |
| Benutzerrechte | Administratoren verwalten Konten, Rollen und Sperren. Leser sehen freigegebene Dokumente. Bearbeiter dürfen Titel und Tags nur mit entsprechender Freigabe am jeweiligen Dokument ändern. Tags, die den Zugriff eines Agenten regeln, vergibt nur der Administrator. |
| MCP | Die lesende Schnittstelle unterstützt Suche, Dokumentangaben und Seitenabruf. Jeder Agent erhält eigene Zugangsdaten. Die Rechte lassen sich einzeln oder nach Kriterien vergeben und entziehen. Den Datenweg des angeschlossenen Agenten vor der Freigabe prüfen. |
| Postfächer | Die IMAP-Konfiguration wird verschlüsselt gespeichert. Der Dienst erhält den Schlüssel separat. Gespeicherte Passwörter werden beim Bearbeiten nicht an den Browser zurückgegeben. |
| Betrieb | Ohne weitere Auswahl ist die Webanwendung nur über die lokale Loopback-Adresse und damit über einen SSH-Tunnel erreichbar. Im LXC und auf dem Raspberry Pi lassen sich einzelne Geräte oder das eigene Netzwerk freigeben, [siehe unten](#geräte-im-eigenen-netzwerk-freigeben). Linux kann die Verarbeitung importierter Dateien über Bubblewrap isolieren. |

### Geräte im eigenen Netzwerk freigeben

Der Einrichtungsassistent fragt, wer Papermind öffnen darf. Später änderst du das unter **Einstellungen → Zugriff**.

| Auswahl | Wer hineinkommt |
| --- | --- |
| Nur über den SSH-Tunnel | Kein Gerät im Netzwerk. Das gilt, solange du nichts anderes wählst, auch nach einem Update. |
| Nur bestimmte Geräte | Nur die eingetragenen IPv4-Adressen. Bereiche wie `10.0.0.0/28` sind auch möglich. |
| Alle Geräte im eigenen Netzwerk | Alle Adressen aus dem Netz, in dem der Server steht. |

- **Adresse:** Freigegebene Geräte öffnen `https://ADRESSE-DES-SERVERS:8743`. Die Anmeldung bleibt nötig. Der SSH-Tunnel funktioniert immer weiter, auch wenn du dich in der Liste vertippst.
- **Abgewiesene Geräte** sehen eine Erklärung mit ihrer Adresse. In den Einstellungen stehen die letzten zehn bis zum nächsten Neustart und lassen sich mit einem Klick in die Liste übernehmen.
- **Feste Adressen:** Reserviere die Adressen im Router. Vergibt er sie neu, ist das Gerät ausgesperrt und ein anderes an seiner Stelle zugelassen.
- **Zertifikat:** Papermind erstellt es selbst, deshalb warnt der Browser beim ersten Öffnen. In den Einstellungen lässt es sich laden und auf den eigenen Geräten installieren. Es ist auf private Adressen beschränkt und gilt für keine Seite im Internet.
- **Agenten** auf freigegebenen Geräten erreichen die MCP-Schnittstelle unter derselben Adresse, weiterhin nur mit eigenem Schlüssel.

Eine IP-Adresse ist kein Ausweis. Wer im selben Netz ist, kann sie vortäuschen, kommt dann aber nur bis zur Anmeldung. Gib Port 8743 im Router nicht für das Internet frei. Die Auswahl steht nicht in Sicherungen, damit sich eine Testkopie nicht von selbst öffnet. Mit Docker und auf dem Mac gibt es sie nicht. Läuft vor Papermind ein eigener Webserver, gelten für ihn weiter seine eigenen Regeln.

### Sicherheitsbericht für Betreiber

Im Administratorkonto unter **Dashboard → Sicherheit → Sicherheitsbericht & Checkliste** öffnen. Jede Zeile erklärt den Befund und bei offenen Punkten die nächste Maßnahme. „Erneut prüfen“ liest den aktuellen Zustand und die vorhandenen lokalen Nachweise. Es startet keine externen Abfragen, Vollprüfungen, Sicherungen oder Installationen. „Drucken / PDF“ enthält auch eingeklappte und ausgefilterte Punkte. Bei einer Weitergabe die Kopf- und Fußzeilen des Browsers mit der lokalen Adresse ausschalten.

Papermind unterscheidet Handlungsbedarf, zu prüfende Punkte, fehlende Nachweise und bestätigte Prüfungen. Die Prüfung umfasst Dienstkonto, Prozessschutz, Datenordner, Cookie-Konfiguration, OCR-Werkzeug, archivweite MCP-Regeln, Integrität, Sicherung, Schlüsselprüfung, Wiederanlauf und Versionsvergleich. Fehlende externe Berichte bleiben sichtbar. Ein installiertes Werkzeug allein belegt keine funktionierende Isolation.

Firewall, SSH, Netzwerkziele, Systemupdates, Zertifikate, Containerrechte, Konten, Notfallzugang und Alarmierung prüft der Betreiber. Ein Häkchen speichert nur den Zeitpunkt im lokalen Datenverzeichnis und verfällt nach 30 Tagen. Auch nach einem Umzug mit kopiertem Datenverzeichnis die Punkte erneut kontrollieren. Zu jedem dieser Punkte steht ein Prompt zum Kopieren bereit. Er beauftragt den Agenten, der den Server betreut, mit genau dieser Prüfung: zuerst nur lesend, mit Nachweisen und mit Korrekturen erst nach Freigabe. Papermind sendet den Prompt nirgendwohin. Die Liste ändert keine Host-Einstellungen. Sie ergänzt die [OWASP-Empfehlungen für Container](https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html) und [Sitzungsschutz](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).

### Automatische Nachprüfung der Systemupdates

Im **Sicherheitsbericht → Automatische Nachprüfung der Systemupdates** wählen Administratoren Installation, Uhrzeit und Zeitzone. Die Funktion ist anfangs ausgeschaltet. Der manuelle Haken bleibt unabhängig. Papermind wertet **vorhandene lokale Prüfergebnisse** aus. Die Aktualisierung von Paketlisten, die Prüfung des tatsächlich laufenden Images, Sicherungen, Installationen und Neustarts bleiben Aufgabe der jeweiligen Systemverwaltung.

| Profil | Benötigte Nachweise | Bereitstellung |
| --- | --- | --- |
| Raspberry Pi | `host.json` | Lokaler Updateprüfdienst des Pi |
| LXC | `host.json` und `guest.json` | Host und Gast getrennt prüfen und die Ergebnisse im Gast bereitstellen |
| Docker | `host.json` und `container.json` | Host und laufendes Image außerhalb der App prüfen und das Berichtsverzeichnis nur lesend einbinden |

**1. Quelle einrichten.** Ein vertrauenswürdiger Prüfdienst schreibt die Berichte in ein eigenes lokales Verzeichnis. Papermind liest standardmäßig `/var/lib/pm-review`. Für LXC oder Raspberry Pi kann der Betreiber im systemd-Drop-in unter `[Service]` mit `Environment=PAPERMIND_REVIEW_DIR=/absoluter/pfad` ein anderes Verzeichnis wählen. Die Änderung der Dienstumgebung wird nach Neuladen des Dienstmanagers und Neustart von Papermind wirksam. Für das Standarddienstkonto eignet sich ein Verzeichnis mit Eigentümer des Prüfdienstes, Gruppe `papermind-app` und Modus `2750`. Die Gruppe wird an neue Berichte vererbt. Nur der Prüfdienst darf die Dateien ändern. Keinen Scanner-, Archiv- oder Schlüsselordner verwenden.

Für Docker den absoluten Host-Pfad in der lokalen `.env` als `PAPERMIND_REVIEW_DIR` setzen. Der Containerbenutzer benötigt Leserechte an den Berichten und Zugriff auf das Verzeichnis. Mit [compose.review.yaml](compose.review.yaml) wird ausschließlich dieser Ordner lesend eingebunden. Beide Compose-Dateien auch bei späteren Starts angeben.

```sh
docker compose -f compose.yaml -f compose.review.yaml config --quiet
docker compose -f compose.yaml -f compose.review.yaml up -d
```

**2. Ergebnisse veröffentlichen.** Das optionale Hilfsprogramm [update_evidence.py](scripts/update_evidence.py) braucht nur Python 3. Es schreibt eine Datei atomar mit Modus `0640`. Der jeweilige Prüfjob ruft es direkt nach seiner eigenen Auswertung auf. Die Variablen im Beispiel stammen aus dem Prüfjob. Nur bei bestätigtem Erfolg und vollständiger Zählung `checked` verwenden. Bei einem Fehler den Fehlerstatus schreiben, damit ein alter Erfolg nicht stehen bleibt.

```sh
python3 scripts/update_evidence.py "$BERICHTSORDNER" "$ZIEL" checked --security "$SICHERHEIT" --other "$WEITERE"
# Alternativer Aufruf im Fehlerzweig
python3 scripts/update_evidence.py "$BERICHTSORDNER" "$ZIEL" failed
```

Als Ziel gelten `host`, `guest` oder `container`. Weitere Ergebnisse sind `busy`, `blocked` und `incomplete`. Für offene Neustarts und zurückgehaltene Pakete gibt es `--reboot`, `--restart` und `--held`. Mit `--installed` die Zahl installierter Pakete übergeben. Weder Protokolle noch Paketnamen, Zugangsdaten oder Freitext übermitteln.

Bestehende Dienste können stattdessen eine gemeinsame `status.json` mit dem Unix-Zeitpunkt `at` und genau den zum Profil gehörenden Zielobjekten bereitstellen. Sie hat Vorrang vor den Einzeldateien. Jedes Zielobjekt hat die Felder `at` (Unix-Sekunden des Prüflaufs), `state` (`ok`, `review`, `action` oder `unknown`), `codes` (Liste der [unterstützten Gründe](archiv/update_review.py)), `security`, `other` und `installed` (ganze Zahlen von 0 bis 99999). Nur `ok` hat keine Gründe und erfordert null offene Updates und einen gültigen Zeitpunkt. Nur reguläre JSON-Dateien bis 8192 Byte ohne Schreibrecht für alle verwenden. Die Berichte sind lokale Angaben des Betreibers. Papermind kann ihre Herkunft nicht unabhängig bestätigen.

**3. Zeitplan prüfen.** Eine Uhrzeit nach Abschluss aller Prüfläufe wählen. Die Zeitzone gilt für alle Quellen. Beim Speichern, beim Start und täglich zur eingestellten Ortszeit wird der Stand ausgewertet. Ab diesem Zeitpunkt braucht jedes System einen Nachweis vom aktuellen Kalendertag. Nachweise über 26 Stunden gelten immer als veraltet. Verspätete Ergebnisse werden binnen einer Minute berücksichtigt. Zum Anzeigen die Seite neu laden. Bei einem fehlenden oder ungültigen Bericht die Quelle, Dateirechte und Zeitzone kontrollieren. Ohne vollständigen Nachweis wird der Punkt nicht bestätigt.

**Deaktivieren.** Im gleichen Formular **Aus** wählen und speichern. Der bisherige manuelle Prüfpunkt bleibt verfügbar. Externe Prüfdienste und Zeitpläne werden durch die Einstellung nicht verändert.

### Integrität und Signaturen

Mit den **separaten Prüf-, Signatur- und Speicherdiensten** lässt sich der Weg vom Original bis zum Prüfbericht nachvollziehen.

1. **Prüfsummen bilden.** Papermind berechnet SHA-256-Prüfsummen für die Dateien. Ein Manifest führt Originale und zugehörige Dateiversionen einschließlich vorhandener PDF/A-Kopien zusammen.
2. **Verlauf schützen.** Die Ereignisse werden in ihrer Reihenfolge kryptografisch verkettet. Der Prüfdienst vergleicht den bisherigen Teil der Kette mit dem schon signierten Stand. So fallen nachträgliche Änderungen, Löschungen und Umordnungen im versiegelten Verlauf auf.
3. **Doppelt signieren.** Ein getrennter Dienst signiert denselben Manifestinhalt mit **Ed25519 und ML-DSA-65**. Beide Signaturen müssen gültig sein. Die Anwendung prüft sie mit öffentlichen Schlüsseln. Die Signaturen liegen getrennt von den Dokumenten und verändern die Originaldateien nicht.
4. **Originale getrennt schützen.** Ein unabhängiger Speicherdienst prüft und sperrt die Originalkopien, hält ZFS-Snapshots gegen reguläres Löschen fest und bestätigt den geschützten Stand mit eigenen Signaturen. Administrativer Zugriff auf den Speicher muss weiterhin abgesichert werden.
5. **Regelmäßig nachprüfen.** Die nächtliche Vollprüfung und laufende Statusprüfungen liefern Berichte an das Sicherheitsdashboard. Bei Abweichungen erfolgen lokale Warnungen. Für ein einzelnes Dokument lassen sich die Dateien erneut gegen den signierten Stand prüfen.

**Prüfstatus lesen.** „Ausstehend“ kann bedeuten, dass neue Dateien noch nicht im bestätigten Stand enthalten sind. Bei einem veralteten Bericht zuerst den Prüfdienst kontrollieren. Bei einem Alarm die betroffene Datei und die unabhängige Kopie sichern und vergleichen, bevor ein neuer Referenzstand übernommen wird.

Die Signaturen belegen den Abgleich mit dem versiegelten Stand. Sie bestätigen weder die inhaltliche Richtigkeit des eingegangenen Dokuments noch die Identität des ursprünglichen Ausstellers. Auch fehlerfreie OCR oder KI-Zuordnungen lassen sich daraus nicht ableiten.

## Post-Quanten-Verschlüsselung

Papermind verwendet zwei hybride Verfahren für unterschiedliche Aufgaben.

| Aufgabe | Verfahren | Was wird geschützt? |
| --- | --- | --- |
| Sicherungen vertraulich halten | **age mit X25519 und ML-KEM-768** | Beide Verfahren schützen gemeinsam den Schlüssel, mit dem die Sicherungsdaten verschlüsselt sind. Zum Erstellen genügt der öffentliche Empfängerschlüssel. Zum Wiederherstellen wird die passende private Identität benötigt. |
| Veränderungen erkennen | **Ed25519 und ML-DSA-65** | Die klassische und die Post-Quanten-Signatur schützen den Prüfstand. Zur Kontrolle sind nur die öffentlichen Prüfschlüssel erforderlich. |

Der Befehl `python -m archiv backup` verlangt für neue Sicherungen einen hybriden age-Empfänger mit dem Präfix `age1pq1`. Für die Kommandozeile werden age und age-keygen mit PQ-Unterstützung benötigt. Ältere X25519-Sicherungen bleiben mit dem passenden alten Schlüssel lesbar. Sie erhalten durch ein Softwareupdate keinen nachträglichen Post-Quanten-Schutz.

**Schutzgrenze.** Die Backup-Verschlüsselung gilt für die erzeugte Sicherungsdatei. Das laufende Archiv, temporäre Klartextdateien, exportierte Dokumente und der Speicher der Originale benötigen eigene Zugriffsrechte und gegebenenfalls Datenträgerverschlüsselung. Das Notfallpaket ist separat mit einem Passwort geschützt. Wer Paket und Passwort besitzt, kann die enthaltenen Schlüssel verwenden.

## Sicherungen und Wiederanlauf

| Bestandteil | Zweck |
| --- | --- |
| Archivbackup | Enthält einen konsistenten SQLite-Stand und die zugehörigen Archivdateien. Der separate Sicherungsdienst kann regelmäßig verschlüsselte Kopien auf einem anderen Speicher anlegen. |
| Sicherung der Signaturschlüssel | Private Signaturschlüssel werden separat mit einem eigenen hybriden age-Empfänger verschlüsselt. Diese Sicherung zusätzlich zum Archivbackup aufbewahren. |
| Notfallpaket | Bündelt die verfügbaren Entschlüsselungs- und öffentlichen Prüfschlüssel für einen Gerätewechsel. Paket, Passwort und aktuelle Sicherung getrennt und unabhängig vom bisherigen Rechner verwahren. |
| Wiederanlaufprobe | Der optionale Dienst prüft die jüngste Sicherungsdatei gegen ihre Prüfsumme. Für die vollständige Testwiederherstellung erzeugt er eine zusätzliche Sicherung mit einem einmaligen Empfänger und nutzt einen isolierten Testcontainer ohne Netzwerk. Der dauerhafte private Schlüssel wird dafür nicht benötigt. |
| Updates | Im LXC sichert das Update vor der Installation Programm und Datenbank, prüft den Start und geht bei Fehlern auf den vorherigen Stand zurück. Das Dashboard zeigt Version und Updateverlauf und bietet neue Versionen zur Installation an. [So geht es](#aktualisieren-und-entfernen) |

**Für den Ernstfall** die Wiederherstellung mit dem eigenen Notfallpaket auf einem getrennten System ausprobieren. Die automatische Probe testet den Wiederanlauf mit einem Einmalschlüssel. Ob das eigene Passwort und der dauerhaft verwahrte Schlüssel verfügbar sind, zeigt erst die persönliche Probe. Zusätzlich die Konfiguration externer Dienste und die Postfachzugänge gesondert sichern.

[Wiederherstellung im Browser](#erste-anmeldung-und-import) · [Wiederherstellung auf der Kommandozeile](#wiederherstellung-ohne-grafische-oberfläche)

## Schnellstart im LXC

Für einen **neuen Debian-13-LXC** mit systemd, lokalem SSH-Zugang als root und Internet für die Installation. Auf dem eigenen Rechner mit Git ausführen. MEIN-LXC durch den eigenen lokalen SSH-Alias mit Root-Anmeldung ersetzen.

```sh
git clone --depth 1 https://github.com/UlrichSchwarz/papermind-archiv.git Papermind
cd Papermind
bash install.sh MEIN-LXC
```

**Unprivilegierter LXC:** Nesting muss eingeschaltet sein, unter Proxmox in den Optionen des Containers bei den Features. Sonst startet der Dienst nicht und die Installation endet mit „Dienststart prüfen“.

Der Befehl überträgt den versionierten Code per SSH. Ein GitHub-Konto ist nicht nötig. Am Ende zweimal ein Einrichtungspasswort mit mindestens zwölf Zeichen eingeben. Im Anschluss den angezeigten SSH-Tunnel öffnen und offen lassen.

```sh
ssh -N -L 127.0.0.1:8741:127.0.0.1:8741 MEIN-LXC
```

Im Browser **http://127.0.0.1:8741** öffnen und das Einrichtungspasswort eingeben. Danach auswählen, [welche Geräte Papermind öffnen dürfen](#geräte-im-eigenen-netzwerk-freigeben). Ohne Auswahl lauscht der Dienst ausschließlich auf Loopback. Im Router keine Portfreigabe einrichten. Für ein bereits lokal ausgechecktes Release direkt im LXC als root `bash install.sh` ausführen. Ohne den Zusatz `--update` verweigert der Installer ein Überschreiben des Dienstes oder Datenordners. Das Basissystem und die SSH-Anmeldung müssen vorab bereitstehen.

### Erste Anmeldung und Import

- **Leeres Archiv** übernimmt das Einrichtungspasswort für das Konto archiv.
- **Sicherung wiederherstellen** lädt eine vollständige Papermind-Datensicherung im age-Format. Die zugehörige .sha256-Datei möglichst mit auswählen. Dazu entweder das Notfallpaket mit Passwort, eine private age-Schlüsseldatei oder den privaten age-Schlüssel als Text verwenden. Neue hybride und ältere X25519-Sicherungen sind unterstützt.
- Nur einen vertrauenswürdigen Server und Browser verwenden. Entschlüsselung und optionale äußere Prüfsumme laufen im Browser. Die Anwendung sendet keine privaten Schlüssel an den Server. Die entschlüsselten Daten werden in Abschnitten über den SSH-Tunnel übertragen. Für die temporäre Kopie und das Archiv auf dem LXC mindestens die doppelte Sicherungsgröße plus 1 GiB auf einem geschützten Datenträger bereitstellen.
- Während der Übertragung kann abgebrochen werden. Nach einem Verbindungsabbruch erneut anmelden und den Import neu starten. Datenbank, Fremdschlüssel, Originale und Dateiprüfsummen werden vor Aktivierung geprüft. Nur vertrauenswürdige eigene Sicherungen importieren. Nach dem Import gelten die bisherigen Zugangsdaten, Rechte und Freigaben aus der Sicherung.
- **Eigene Dateien importieren.** Mit dem Haken bei **Quelle ist bekannt. Jetzt verarbeiten.** beginnt die Texterkennung sofort. Ohne Haken wartet die Datei im Eingang, bis du sie öffnest und **Vertrauen und erkennen** wählst. Bis dahin findet die Suche ihren Text nicht.
- Die Einrichtung schließt nach Erfolg dauerhaft. Der Dienst startet automatisch neu. Mit dem bisherigen Archivpasswort anmelden. Die Übernahme umfasst den vollständigen Bestand und führt keine Archive zusammen.

Dienst mit `systemctl status papermind.service` prüfen. Programm unter /opt/papermind-lxc, Daten unter /var/lib/papermind-lxc/data. Externe Dienste wie Scannerverteilung, Signierung, Sicherung und KI separat einrichten. Der Installer ändert keine anderen Server. Für abgeschottete Installationen die geprüften Browserpakete mit `python3 portable/modules.py` vorbereiten, portable/packages mit übertragen und mit vorbereitetem uv-Cache, UV, UV_CACHE_DIR und installierten Systempaketen im LXC `bash install.sh --offline` ausführen.

### Aktualisieren und Entfernen

**Aktualisieren** geht ab Version 0.17.0 ohne Neuinstallation, entweder im Dashboard oder mit einem Befehl.

- **Im Dashboard:** Der Bereich **Updates** zeigt, wenn es eine neue Version gibt. Als Administrator auf **Version … installieren** klicken und bestätigen. Die Vorbereitung dauert einige Minuten, danach ist Papermind kurz nicht erreichbar und verlangt eine neue Anmeldung.
- **Im Terminal des LXC:** Als root `papermind-update` eingeben. `papermind-update pruefen` sucht nur nach einer neuen Version.
- **Einmalig von einer Version vor 0.17.0 aus:** Die [Anleitung zum Aktualisieren](Aktualisieren.md) führt Schritt für Schritt durch Sicherung, Update und Prüfung. Sie beschreibt den Weg über die Proxmox-Konsole, vom Proxmox-Host, von einem Rechner im lokalen Netz und mit Docker.

**Was dabei geschieht.** Die neue Version entsteht zuerst in einem eigenen Ordner, während die bisherige weiterläuft. Danach wartet das Update, bis kein Dokument mehr verarbeitet wird, hält Papermind an und sichert Programm, Datenbank und Dienstdateien. Startet die neue Version nicht sauber, kommen die vorherige Version und ihre Datenbank automatisch zurück. Das gilt auch nach einem Stromausfall mitten im Wechsel. Von Hand geänderte Dienstdateien bleiben unverändert und werden gemeldet.

**Grenzen der Sicherung.** Die Originale verändert ein Update nicht, sie werden deshalb nicht kopiert. Der letzte Stand liegt nur für root lesbar unter /opt/papermind-lxc.vorher und /var/lib/papermind-update/vorher, bis zum nächsten Update. Er liegt im selben LXC und ersetzt keine Sicherung auf einem anderen Gerät. Die Kopie der Datenbank ist unverschlüsselt. Nötig sind etwa 2 bis 3 GB freier Speicher.

**Woher die Version stammt.** Installiert wird nur eine Version aus diesem Repository, die im Hauptzweig steht, ein Versions-Tag trägt und deren Tests auf GitHub bestanden sind. Die Webanwendung kann nur den Wunsch hinterlegen. Auswahl, Abruf und Installation übernimmt ein getrennter Dienst. Eine zusätzliche Signatur gibt es nicht, das Vertrauen beruht auf dem GitHub-Konto dieses Projekts.

**Tägliche Suche.** Einmal am Tag fragt der LXC bei GitHub nach einer neuen Version. Dabei werden keine Angaben aus dem Archiv übertragen, GitHub sieht die IP-Adresse des Anschlusses. Abschalten mit `systemctl disable --now papermind-update.timer`. Bei einer Installation mit `--offline` ist die Suche aus. Dort neue Versionen mit `bash install.sh --update --offline` einspielen.

- **Entfernen:** Den LXC löschen. Damit verschwinden auch das Archiv und alle Originale darin. Vorher benötigte Dokumente exportieren und den Export prüfen.

## Dashboard

Mit **Anpassen** richtest du das Dashboard ein: Kacheln ziehen, mit **−** entfernen, mit **Kachel hinzufügen** zurückholen und unten in der Kachel die Größe wählen. Größere Kacheln zeigen mehr, wie Widgets auf dem iPhone. Dieselbe Auswahl steht unter **Einstellungen → Dashboard**. Die Anordnung wird im Archiv gespeichert und gilt auf allen Geräten.

Die Kachel **Aufgaben** sammelt, was auf dich wartet: Dokumente zur Prüfung, Blätter zum Zuordnen, Fehler, Updates und Hinweise zur Sicherung. Aufgeklappt führt ein Klick auf eine Aufgabe direkt dorthin. Die Berichte darunter zeigen das Wichtigste, alles Genaue steht unter **Details**. Das kleine **i** an jeder Kachel erklärt sie in einfachen Worten. Unter **Sicherheit** führen Links zu Anleitungen für die automatische Prüfung, das Notfallpaket und PDF/A.

Die Leiste **Dokumenttypen** zeigt, woraus das Archiv besteht: die fünf häufigsten Typen nach Anteil, alle seltenen zusammen unter **Weitere**. Ein Klick auf ein Feld öffnet die Dokumente. Sie lässt sich wie jede Kachel verschieben oder entfernen.

Die Übersicht zeigt Archivbestand, Verarbeitung, Systemlast, Speicher und ein nach Kategorien filterbares Ereignisprotokoll. Die Bereiche Sicherheit, Sicherungen und Updates öffnen die jeweiligen Prüfberichte, sofern die zugehörigen Dienste eingerichtet sind.

- Unter **Arbeitslisten** führen Verarbeitungsfehler, zurückgestellte Belege und fehlende Dokumenttypen zu einer gefilterten Suche. **Ohne Tags** öffnet die Galerie für die gemeinsame Bearbeitung. Ein Dokument kann in mehreren Arbeitslisten liegen.
- **Eingänge** zählt die aktiven Dokumente nach ihrem Importdatum in Berliner Ortszeit. Der Vergleich umfasst die unmittelbar vorherigen 7 oder 30 Kalendertage. Die Gesamtzahl öffnet den ganzen Zeitraum, ein Balken den jeweiligen Tag. Bei schmalen Bildschirmen gibt es für 30 Tage zusätzlich eine Tagesauswahl.
- **Pause** hält die automatische Aktualisierung von Statistik und Protokoll an. Sicherheits- und Sicherungsberichte bleiben aktiv. **Aktualisieren** ruft die Daten bei Bedarf einmal ab. Geöffnete Berichte lassen sich mit Escape schließen.
- Die Bestandszahlen lassen Einträge im Papierkorb aus. Das Ereignisprotokoll bleibt als Verlauf erhalten.

### Bestätigung der Schlüsselkopien nach einem Neustart

Das Dashboard zeigt die letzte erfolgreiche Prüfung der Schlüsselkopien auch dann an, wenn ein späterer Versuch fehlschlägt. Fehlt die Bestätigung, ist sie älter als 36 Stunden oder meldet der Prüfdienst einen Fehler, erscheint eine Warnung. Ein fehlender oder veralteter Betriebsbericht bleibt als solcher erkennbar.

**Für Betreiber eines separaten Prüfdienstes** steht [scripts/keycheck_status.py](scripts/keycheck_status.py) bereit. Der Dienst muss die Kopien selbst prüfen. Das Hilfsprogramm speichert ausschließlich den Zeitpunkt der letzten Bestätigung und einen Fehlerstatus. Es braucht Python 3 und ein dauerhaftes, nur für den Dienst zugängliches Verzeichnis. Die folgende Einrichtung ist optional.

1. Das Skript als root nach `/usr/local/lib/keycheck_status.py` kopieren. Für einen systemd-Dienst mit `Type=oneshot` und allen Prüfschritten in `ExecStart` dieses Drop-in verwenden.

   ```ini
   [Service]
   StateDirectory=papermind-keycheck
   StateDirectoryMode=0700
   ExecStartPost=/usr/bin/python3 -IB /usr/local/lib/keycheck_status.py verified /var/lib/papermind-keycheck/status.json
   ExecStopPost=/usr/bin/python3 -IB /usr/local/lib/keycheck_status.py stopped /var/lib/papermind-keycheck/status.json
   ```

2. Nach `systemctl daemon-reload` den Prüfdienst einmal ausführen. Erst wenn alle Prüfschritte erfolgreich waren, setzt `verified` den Zeitpunkt. Bei einem Fehler setzt `stopped` anhand von `SERVICE_RESULT` die Warnung und behält den letzten Erfolg bei.
3. Der externe Dienst, der den Betriebsbericht für Papermind erzeugt, liest bei jeder Aktualisierung mit den nötigen Leserechten die beiden Statusfelder aus.

   ```sh
   python3 -IB /usr/local/lib/keycheck_status.py report /var/lib/papermind-keycheck/status.json
   ```

   Aus der JSON-Ausgabe `keycheck` (Unix-Sekunden, falls vorhanden) und `keys_error` in den aktuellen Bericht für `/run/papermind-status/operations.json` übernehmen. Einen aktuellen Dienstfehler mit `keys_error` per logischem ODER verknüpfen. Die übrigen Felder des Berichts bleiben erhalten. Bei einem Lesefehler mit Fehlerstatus berichten. Beim Erstellen des Berichts niemals die aktuelle Uhrzeit als Ersatz für eine fehlende Bestätigung einsetzen.

## Automatische Ablage

Jedes neue Dokument kommt zuerst in den Eingang. Ohne weitere Einrichtung bleibt es dort, bis du es bestätigst. Von selbst legt Papermind auf zwei Wegen ab: über eigene **Ablageregeln** mit **Ohne Rückfrage ablegen**, wenn Absender, Typ und Datum erkannt sind und keine Warnung vorliegt, und über Vorschläge einer KI.

Papermind gleicht jeden Vorschlag der KI mit dem erkannten Volltext ab. Nur unberührte Eingänge mit passendem Typ und ausreichend Textbelegen werden automatisch abgelegt. Im Titel zählen dafür auch Kürzel und Rechnungsnummern, die im Text stehen. Der Typ „Brief“ gilt als belegt, wenn Anrede und Grußformel vorhanden sind und am Anfang kein anderer Typ steht. Wartende Dokumente bewertet Papermind nach jeder erneuten Erkennung und nach Verbesserungen dieser Regeln noch einmal, solange du sie nicht selbst bearbeitet hast. Belegt der Text eindeutig einen anderen Typ, etwa durch die Überschrift „Lieferschein“ oder „Befund“ oder bei einer Lohnabrechnung, berichtigt es dabei den Vorschlag der KI. Nennt die KI zum Beispiel einen Bescheid, obwohl das Wort im ganzen Text fehlt, wird daraus bei Anrede und Grußformel ein Brief. Ein zusammengesetztes Wort wie „Mietvertrag“ belegt den Typ „Vertrag“, solange der Text nicht nur auf ein anderes Schreiben verweist und keinen weiteren Typ nennt. Stammt ein unpassender Vorschlag von einer anderen als der jetzt eingestellten KI, holst du im Eingang mit **KI noch einmal fragen** einen neuen. Das ersetzt Titel, Typ, Zusammenfassung und Tags der bisherigen KI, aber nichts, was du selbst bearbeitet hast. Bei einer Online-KI gehen die Texte dafür erneut an den Anbieter. Unter **Einstellungen → KI** erlaubst du auf Wunsch, auch Dokumente abzulegen, bei denen nur der Typ nicht im Text steht. Sie bekommen das Tag „Typ ungeprüft“, das beim Ändern des Typs verschwindet. Nennt die Überschrift einen anderen Typ, bleibt das Dokument im Eingang. Papermind legt auch dann schon ab, wenn andere Dokumente noch auf die Texterkennung warten. Was übrig bleibt, zeigt der Eingang nach Grund, zum Beispiel „Seite vermutlich gedreht“ oder „Widersprüchliche Angaben“. Ein Dokument mit mehreren Gründen zählt bei jedem. Ein Klick auf den Grund zeigt nur diese Dokumente und bietet die passende Korrektur an. Nach dem Drehen oder Weglassen von Seiten liest Papermind den Text neu, fragt die KI im eigenen Netzwerk erneut und legt klare Fälle selbst ab. Diese Prüfung läuft in Papermind und hängt nicht davon ab, welches Modell die Vorschläge macht. Warnungen, Dublettenverdacht, unvollständiger Text und widersprüchliche Angaben bleiben zur Prüfung. Die Regeln ersetzen keine fachliche Prüfung. Entscheidungen sind im Ereignisprotokoll sichtbar. Bei einer Neuinstallation ist die [KI](#ki-und-langzeitarchivierung) ausgeschaltet.

## Weitere Installationsarten

Repository auf einem vertrauenswürdigen Rechner abrufen.
Nur den Anwendungscode übertragen. Alle Datenordner außerhalb des Projekts auf einem verschlüsselten Laufwerk anlegen.

```sh
git clone --depth 1 https://github.com/UlrichSchwarz/papermind-archiv.git Papermind
cd Papermind
```

Python 3.12 oder 3.13 und uv verwenden.
Unter Debian 13 als Administrator die Abhängigkeiten installieren. Danach als eigener Benutzer ohne Administratorrechte weiterarbeiten.

```sh
apt-get install python3 python3-tk tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng bubblewrap ghostscript poppler-utils
```

Unter Linux `bash portable/install-linux.sh` ausführen. Für ein abgeschottetes Ziel zuvor den uv-Cache mit gleicher Plattform, Python-Version und uv-Version vorbereiten und `--offline` ergänzen. UV und UV_CACHE_DIR können auf lokale Installationsmedien verweisen. Verwendet wird `/usr/bin/python3`. Ist diese Version zu alt, mit `PYTHON=/pfad/zu/python3.12` eine andere angeben.
Unter macOS Homebrew, uv, Tesseract, Ghostscript und Python mit Tk bereitstellen und `bash scripts/setup-mac.sh` ausführen.
Für Schlüsselprüfung und hybride Entschlüsselung werden age und age-keygen mit PQ-Unterstützung (Option -pq) im Suchpfad benötigt.

```sh
.venv/bin/python papermind.py
```

Der Einrichtungsassistent öffnet ein neues oder vorhandenes Archiv, verbindet mit einem vorhandenen HTTPS-Server oder prüft und verwendet ein Notfallpaket. Ein lokaler Server lauscht auf dem Loopback-Interface an Port 8741. Der Assistent startet ihn separat. Der Benutzername für die Anmeldung ist `archiv`. Zum kontrollierten Beenden im Terminal den Befehl serve nutzen und mit Strg+C beenden.

## Wiederherstellung ohne grafische Oberfläche

Ein Paket kann archive.agekey für Datensicherungen, signing.agekey für die separat verschlüsselten Signaturschlüssel, legacy.agekey für ältere Sicherungen sowie integrity.pub, ml65.pub, nas.pub und nas-ml65.pub enthalten. Export übernimmt nur vorhandene Dateien mit genau diesen Namen. Die Anzahl kontrollieren. Für die Vollausstattung sind es sieben. Bei Schlüsselwechsel ein neues Paket mit neuem Namen erstellen und alte Pakete für ältere Sicherungen behalten.

```sh
.venv/bin/python papermind.py export /schluessel /offline/paket.age
.venv/bin/python papermind.py check /offline/paket.age
.venv/bin/python papermind.py restore /offline/paket.age /backup/kopie.age /daten/neu
.venv/bin/python papermind.py serve /daten/neu
```

Bei vorhandenem Paket mit check beginnen. Passwörter nur in der lokalen Eingabeaufforderung eingeben. Paketpasswort und Anmeldepasswort getrennt im unabhängigen Passwortmanager aufbewahren. Paket und aktuelle Sicherung samt kopie.age.sha256 auf unabhängigen Medien sichern. Die Signaturschlüsselsicherung zusätzlich aufbewahren. Die Datensicherung allein enthält diese Schlüssel nicht.

Mindestens doppelte Sicherungsgröße plus Reserve einplanen. Ziel darf noch nicht existieren. Entschlüsselung, SQLite, Fremdschlüssel, Originalbestand und Dateiprüfsummen werden geprüft. Vor produktivem Wechsel zusätzlich unabhängige Signaturen prüfen. Für einen getrennten Server das wiederhergestellte Verzeichnis bei gestopptem Dienst über eine lokale geschützte Verbindung übertragen und dort mit `python -m archiv verify` bei gesetztem ARCHIV_HOME nachprüfen. Der Modus receive nimmt ausschließlich einen bereits authentifizierten lokalen TAR-Datenstrom in ein leeres Ziel entgegen. Keine Schlüssel auf den Webserver kopieren. Der Sonderbefehl unpack schreibt entschlüsselte Schlüssel ausschließlich in einen neuen Ordner auf einem separaten, verschlüsselten Offline-Medium.

Für ein leeres Archiv den Befehl new mit neuem Zielverzeichnis nutzen. Bei Gerätewechsel mit weiterlaufendem Server genügt die Anmeldung im Browser. Für einen kompletten Umzug auch bisheriges Archivpasswort bereithalten und Dienste separat einrichten. Erst nach bestandener Wiederanlaufprobe die bisherige Abholung deaktivieren und die neue starten.

## Raspberry Pi

Nötig ist ein 64-Bit-System. Wie Papermind aktualisiert wird, hängt von der Installation ab:

- **Mit `install.sh`** auf Raspberry Pi OS (64 Bit) auf Basis von Debian 13: Update-Knopf und `papermind-update` wie im [LXC](#aktualisieren-und-entfernen).
- **Mit Docker Compose:** Das Dashboard zeigt neue Versionen und die [Befehle zum Installieren](#installation-mit-docker-compose).

Auf einem echten Raspberry Pi ist Papermind bisher nicht getestet.

## Installation mit Docker Compose

Für Linux-Rechner mit Docker Engine und Docker Compose. Das Image enthält Texterkennung, HEIC-Umwandlung, LibreOffice und age mit PQ-Unterstützung. Nur aus einem frischen, geprüften Checkout bauen.

```sh
git clone --depth 1 https://github.com/UlrichSchwarz/papermind-archiv.git Papermind
cd Papermind
docker compose build
docker compose run --rm papermind .venv/bin/python -m archiv password
docker compose up -d
```

Der Befehl `password` fragt zweimal nach dem Archivpasswort. Danach **http://127.0.0.1:8741** öffnen und als `archiv` anmelden. Der Port ist nur auf der Loopback-Adresse des Rechners erreichbar und darf nicht auf andere Adressen gelegt werden, die Verbindung ist unverschlüsselt. Von einem anderen Rechner aus einen SSH-Tunnel wie beim [LXC](#schnellstart-im-lxc) öffnen.

**Isolierung.** Papermind verarbeitet jede Datei in einer eigenen Bubblewrap-Umgebung ohne Netzwerk. Die Standardprofile von Docker verhindern das. `compose.yaml` erlaubt deshalb die nötigen Systemaufrufe über `portable/seccomp.json`, das Standardprofil von Docker mit fünf Ergänzungen, und schaltet die Maskierung von `/proc` ab. Der Dienst läuft in einem eigenen Netz, ohne Root-Rechte, ohne Capabilities, mit schreibgeschütztem Dateisystem und begrenztem Speicher. Beschreibbar sind nur der Datenträger `archive`, der Scannereingang und `/tmp`. Keine privilegierten Container einsetzen.

**AppArmor-Profil laden.** Auf Rechnern mit AppArmor 4, etwa Debian 13 oder Ubuntu 24.04, ersetzt `portable/apparmor-papermind` das Standardprofil von Docker. Ohne das Profil läuft der Container ohne AppArmor-Schutz. Unter Ubuntu ab 24.04 ist es Pflicht, sonst schlägt die Verarbeitung jedes Dokuments fehl. Vor dem Start einmalig im Checkout ausführen, nach einer Änderung am Profil erneut:

```sh
sudo cp portable/apparmor-papermind /etc/apparmor.d/papermind
sudo apparmor_parser -r /etc/apparmor.d/papermind
echo "PAPERMIND_APPARMOR=papermind" > .env
```

- **Scannereingang:** Ohne weitere Angabe liegt er in einem eigenen Docker-Datenträger, den ein Scanner nicht erreicht. Für einen Ordner des Rechners, hier `/srv/scans`, einmalig im Ordner mit `compose.yaml` ausführen. Er muss der Benutzerkennung 1000 gehören. Ihn danach im Netzwerk freigeben, die Befehle stehen in Papermind unter **Einstellungen → Scannereingang → Anleitung**.

  ```sh
  sudo install -d -o 1000 -g 1000 -m 2770 /srv/scans
  echo "PAPERMIND_SCANORDNER=/srv/scans" >> .env
  docker compose up -d
  ```

- **Sichern:** Das Zielverzeichnis muss für die Benutzerkennung 1000 beschreibbar sein. Den Empfänger `age1pq1…` erzeugt `python -m archiv keygen` auf einem vertrauenswürdigen Rechner. Der private Schlüssel gehört nicht auf den Server. Neben der Sicherung entsteht die Prüfdatei `kopie.age.sha256`. Beide zusammen aufbewahren.

  ```sh
  docker compose run --rm -v /pfad/sicherung:/sicherung papermind .venv/bin/python -m archiv backup /sicherung/kopie.age age1pq1…
  ```

- **Aktualisieren:** Das Dashboard zeigt unter **Updates**, ob es eine neue Version gibt, und dazu die Befehle zum Sichern und Installieren. Einen Knopf zum Installieren gibt es mit Docker nicht, weil der Container dafür Zugriff auf den ganzen Rechner bräuchte. [Schritt für Schritt mit Sicherung und Rückweg](Aktualisieren.md#docker). Das Image regelmäßig neu bauen, auch ohne neue Version, damit Sicherheitsupdates des Basissystems ankommen. Das Archiv liegt im Datenträger `archive` und bleibt erhalten.
- **Suche nach neuen Versionen:** Ist das Dashboard geöffnet, fragt Papermind höchstens einmal am Tag bei GitHub nach, nach einem Neustart oder Fehler auch früher. Dabei werden keine Angaben aus dem Archiv übertragen, GitHub sieht die IP-Adresse des Anschlusses. Abschalten mit der Zeile `PAPERMIND_UPDATE_CHECK=aus` in der Datei `.env` und `docker compose up -d`. **Jetzt suchen** funktioniert dann weiterhin.
- **Fehler suchen:** Ausgaben werden nicht gespeichert, weil sie Dateinamen enthalten können. `docker compose up` ohne `-d` zeigt sie im Terminal.
- **Entfernen:** `docker compose down` behält das Archiv. `docker compose down -v` löscht es samt allen Originalen.

Mailabruf, Scannerverteilung, Signierung, regelmäßige Sicherung und Fotobeschreibungen durch KI laufen wie beim LXC separat und sind nicht enthalten.

## Umfang

Dieses Repository enthält den Anwendungscode mit synthetischen Tests. Die lokalen Dienste für Verteilung, PDF/A-Erzeugung, Signierung, Sicherung und Fotobeschreibungen durch KI laufen separat. Lokale Konfiguration, Schlüssel und Archivbestand sind ausgeschlossen. Die optionale KI-Leerseitenprüfung bleibt ohne eingerichteten lokalen SSH-Zugang deaktiviert.

## Tests

`uv run pytest` führt die mitgelieferten Tests aus. Der Versionsstand wird durch das Release-Tag gekennzeichnet und in der Anwendung angezeigt.

## Lizenz

Copyright © 2026 UlrichSchwarz

Papermind steht unter der [GNU Affero General Public License, Version 3](LICENSE) (AGPL-3.0-only). Wer eine veränderte Fassung über ein Netzwerk anbietet, muss deren Nutzern auch den Quellcode anbieten. Das Programm wird ohne jede Gewährleistung bereitgestellt.

`portable/seccomp.json` beruht auf dem Standardprofil des Projekts Moby (Apache-2.0). Die verwendeten Bibliotheken haben eigene Lizenzen. Die Vorschaubilder im Tresor zeichnet [PDF.js](https://github.com/mozilla/pdf.js) 6.5.438 (Apache-2.0, `archiv/static/pdfjs`). PyMuPDF steht unter AGPL-3.0 oder einer kommerziellen Lizenz von Artifex.
