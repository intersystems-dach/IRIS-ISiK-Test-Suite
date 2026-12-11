# 1. Übersicht: Prüfgegenstand, Prüfwerkzeug, Prüfumgebung

## Zweck dieser Umgebung

Diese Umgebung dient der Durchführung der offiziellen ISiK-Konformitätstests der
Gematik gegen ein FHIR-Repository von InterSystems IRIS for Health, für die Stufen
**ISiK Stufe 3** und **ISiK Stufe 5**.

Sie erzeugt als Ergebnis je Stufe die Datei `test-report.zip` — das Artefakt, auf
dem das *Bestätigungsverfahren* beruht und das bei TITUS eingereicht wird — sowie
einen vollständigen Nachweisdatensatz, der belegt, unter welchen Bedingungen dieser
Bericht entstanden ist.

**Es ist zu erwarten, dass Prüfschritte fehlschlagen.** IRIS for Health ist
nachweislich noch nicht vollständig ISiK-konform. Die Umgebung ist entsprechend
darauf ausgelegt, Fehlschläge belastbar zu dokumentieren und sauber zuzuordnen, und
nicht darauf, ein bestandenes Ergebnis zu erzeugen.

## Prüfgegenstand (System under Test)

| Merkmal | Wert |
|---|---|
| Produkt | InterSystems IRIS for Health |
| Version | 2026.2 |
| Bezugsquelle | `containers.intersystems.com/intersystems/irishealth:2026.2` (offizielles, lizenzpflichtiges Container-Image) |
| HTTP-Frontend | InterSystems Web Gateway 2026.2, `containers.intersystems.com/intersystems/webgateway` (offizielles Image, Apache-Variante) — **Teil des Prüfgegenstands**, siehe unten |
| Speicherstrategie | `HS.FHIRServer.Storage.JsonAdvSQL.InteractionsStrategy` (Resource Repository) |
| Endpunkt ISiK Stufe 3 | `/isik3/fhir/r4`, Namespace `ISIK3` |
| Endpunkt ISiK Stufe 5 | `/isik5/fhir/r4`, Namespace `ISIK5` |
| Authentifizierung | HTTP Basic; für das Modul `Connect` der Stufe 5 zusätzlich OAuth 2.0 Bearer Token über TLS, siehe unten |

**Beide Images werden unverändert verwendet.** Es existiert kein `Dockerfile`, kein
abgeleitetes Image und keine gepatchte Klasse. Die FHIR-Installation erfolgt beim
Containerstart ausschließlich über dokumentierte IRIS-Programmierschnittstellen.
Damit ist der Prüfgegenstand ein unveränderter Produktstand, den jede Leserin und
jeder Leser eines Ergebnisses über dieselben Registry-Digests beziehen kann.

### Der Prüfgegenstand besteht aus zwei Containern

Diese Angabe ist für die Beurteilung eines Ergebnisses wesentlich und wird deshalb
hier ausdrücklich festgehalten: **die offiziellen IRIS-for-Health-Images enthalten
keinen Webserver.** Nicht einen unkonfigurierten, sondern gar keinen — im Image ist
keine `httpd`-, `apache2`- oder `nginx`-Binärdatei vorhanden, es lauscht kein Prozess
auf Port 52773, `iris.cpf` führt `WebServer=0`, und die bildeigene `parameters.isc`
vermerkt `csp_gateway.configure_apache: N`.

Der HTTP-Zugang zum Prüfgegenstand wird daher durch das ebenfalls offizielle Image
des InterSystems Web Gateway bereitgestellt. Das ist die von InterSystems
unterstützte Betriebsform für HTTP und entspricht der Topologie, die auch ein
produktives ISiK-Deployment verwenden würde. Der Prüfgegenstand bleibt damit ein
Produktstand wie ausgeliefert und nicht eine Behelfskonstruktion.

Folgerungen für die Nachweisführung:

* Der Prüfgegenstand ist durch **zwei** Image-Digests bestimmt. Beide werden
  aufgezeichnet und in jeden Nachweisdatensatz kopiert (siehe nächster Abschnitt);
  der Digest von IRIS allein beschreibt den geprüften Stand nicht vollständig.
* Die Version des Web Gateway wird bewusst an die IRIS-Version gebunden. Unterstützt
  wären auch andere Kombinationen; die Bindung schließt die Rückfrage aus, ob ein
  Versionsunterschied zwischen Gateway und Kernel ein Prüfergebnis erklärt.
* Jede Anfrage des Prüfwerkzeugs durchläuft das Gateway. Es ist damit Bestandteil
  des Prüfgegenstands und nicht Bestandteil der Prüfumgebung.

Die technischen Einzelheiten — insbesondere die vier Apache-Direktiven, die für die
Weiterleitung der FHIR-Pfade erforderlich sind — sind in
[docs/en/03-sut-iris.md](../en/03-sut-iris.md#the-http-surface-is-not-in-this-container)
dokumentiert.

### Warum zwei Endpunkte

ISiK Stufe 3 legt das Paket `de.basisprofil.r4` in Version **1.4.0** fest, ISiK
Stufe 5 in Version **1.5.4**. Ein FHIR-Endpunkt löst eine kanonische URL auf genau
eine Definition auf; ein einzelner Endpunkt kann daher nicht beide Stufen tragen.
Die beiden Stufen erhalten deshalb getrennte Namespaces und getrennte Endpunkte, in
die jeweils nur der eigene Paketsatz geladen wird.

Dies ist eine technisch erzwungene Konsequenz der Spezifikation, keine
Gestaltungsentscheidung dieses Projekts.

### Modul `Connect`: Bearer Token, TLS und Autorisierungsserver

Neun der zehn Module der Stufe 5 senden keine eigenen Zugangsdaten; die
Authentifizierung gegenüber dem Prüfgegenstand erfolgt für sie durch das
Prüfwerkzeug mittels HTTP Basic. Das zehnte Modul, `Connect`, authentifiziert
**je Anfrage aus der Testfalldatei selbst**, mit einem OAuth-2.0-Zugriffstoken, und
prüft, was der FHIR-Server mit dem vorgelegten Token tut. Dafür sind zwei Dinge
erforderlich, die kein anderes Modul benötigt.

**Erstens ein Autorisierungsserver — und dieser ist nicht Bestandteil des
Prüfgegenstands.** Die Testsuite stellt diese Voraussetzung selbst fest und zieht
die Grenze in einem Satz:

> the tests make the assumption that the System-Under-Test is up and running and
> that an Authorization Server is available. The tests do not evaluate the
> SMART-on-FHIR Authorization Flow, instead they require the Bearer Token used
> for sending authenticated requests to the System-Under-Test

— gematik/isik-testsuite, `README`, Abschnitt *Running Tests*.

Die ISiK-Spezifikation verlangt vom FHIR-Server, Token **zu konsumieren**, die an
anderer Stelle ausgegeben wurden; die Konformitätsaussage betrifft genau dieses
Konsumieren. Der Autorisierungsserver der Prüfumgebung ist daher Prüfmittel, so
wie der Container des Prüfwerkzeugs selbst: Keycloak 26.4.7, ein unabhängiges,
weit verbreitetes Open-Source-Produkt. Bewusst **kein** Produkt von InterSystems:
IRIS for Health kann selbst als Autorisierungsserver betrieben werden, doch ein
Prüfgegenstand, der die Token ausgibt, die er anschließend selbst validiert, würde
die Prüfung zirkulär machen. Ein Kundensystem bringt seinen eigenen
Identitätsanbieter mit.

**Zweitens TLS.** Der FHIR-Server weigert sich produktseitig, ein Bearer Token auf
einer Verbindung auszuwerten, die er nicht als gesichert ansieht
(`HS.FHIRServer.RestHandler`, `PrelimTokenCheck` über `%request.Secure`). Dieses
Verhalten ist korrekt — ein Bearer Token ist ein Inhabernachweis — und nicht
abschaltbar. Die Prüfumgebung stellt daher echtes TLS bereit und behauptet kein
Schema, das die Verbindung nicht hat: **in dieser Umgebung wird an keiner Stelle
ein `X-Forwarded-Proto` gesetzt.** Die Zertifikate werden von einer rundeneigenen
lokalen CA ausgegeben, da das isolierte Prüfnetz bewusst keinen öffentlich
auflösbaren Namen besitzt; Fingerabdrücke, Inhaber und Gültigkeit sämtlicher
Zertifikate werden in `provenance/tiger-TLS.txt` aufgezeichnet, private Schlüssel
nicht.

**Konfiguration des Prüfgegenstands.** Vier Schritte, sämtlich an Objekten, die
das Produkt für genau diesen Zweck bereitstellt, und sämtlich solche, die ein
Kunde bei der Anbindung seines FHIR-Servers an einen Identitätsanbieter ebenfalls
ausführt: eine ausgehende TLS-Konfiguration, eine durch Discovery ermittelte
Serverdefinition, eine Clientdefinition des Typs *Resource Server* und die
erwartete Token-Zielgruppe nebst den ausgewiesenen SMART-Fähigkeiten des
Endpunkts. **Es wird kein Code in den Prüfgegenstand geschrieben, kein
Erweiterungspunkt überschrieben und kein Verhalten des FHIR-Servers verändert.**
Tokenvalidierung, Scope-Auswertung und Filterung auf das Patientenkompartiment
leistet ausschließlich das Produkt, im Anfragepfad, im Lieferzustand — und genau
diese Eigenschaft macht die Messung zu einer Aussage über InterSystems IRIS for
Health und nicht über die Prüfumgebung.

**Authentifizierungsmodus des Endpunkts.** Eine Runde mit Autorisierungsserver
belässt den Endpunkt der Stufe 5 in dem Zustand, den das Installationsprogramm des
FHIR-Servers selbst herstellt (`AutheEnabled` 8288, keine Ressource an der
Webanwendung), statt ihn auf Passwortauthentifizierung einzuschränken. Dies ist
**keine Lockerung zugunsten eines Prüfergebnisses**, sondern der Zustand, den ein
Bearer Token voraussetzt: eine Anfrage, die ausschließlich ein Token trägt, legt
keine IRIS-Zugangsdaten vor und kann eine passwortgeschützte Anwendung nicht
passieren. Dass 8288 und eine leere Ressource die Wahl des Installationsprogramms
und nicht dieser Umgebung sind, wurde durch Messung festgestellt; unauthentifizierte
Zugriffe werden gleichwohl abgewiesen, bei zugeordnetem OAuth-Client durch den
FHIR-Server selbst mit 401. Die technische Darstellung einschließlich der Messung
steht in [../en/08-connect.md](../en/08-connect.md).

**Diese Konfiguration ist voreingestellt, soweit die Hardware sie trägt.**
Vorgabewert ist `CONNECT_ENABLE=auto`. Der Grund ist der Prüfumfang selbst: das
Modul ist eines der zehn, gegen die die Stufe 5 bestätigt wird, und ein Durchgang
ohne es deckt den offiziellen Umfang der Stufe nicht ab. Die Prüfung der
Voraussetzungen (`make preflight`) setzt für das Modul eine Untergrenze von **der
Speichergrenze des Durchgangs zuzüglich 2 GiB — also 42 GiB bei einer Testsuite der
Generation 3.x, der einzigen, die dieses Modul enthält — und 26 GiB freiem
Plattenplatz** durch:

| Wert | Host über der Untergrenze | Host unter der Untergrenze |
|---|---|---|
| `auto` (Vorgabe) | das Modul ist Teil des Durchgangs | das Modul wird **mit aufgezeichneter Begründung ausgelassen**, die übrigen neun Module laufen unverändert |
| `true` | das Modul ist Teil des Durchgangs | **Abbruch, bevor der erste Container startet** |
| `false` | das Modul wird als Entscheidung der bedienenden Person ausgelassen | ebenso |

Die durchgesetzte Untergrenze von 42 GiB ist **nicht** die Mindestausstattung, die
[../../INSTALL.md](../../INSTALL.md#2-hardware) für einen Durchgang mit dem Modul
angibt (48 GiB). Die beiden Zahlen beantworten verschiedene Fragen: 42 GiB ist der
Punkt, unterhalb dessen das Modul nachweislich nicht mehr bereitgestellt werden
kann, 48 GiB der Punkt, unterhalb dessen seine Ausführung unklug ist. Durchgesetzt
wird nur die erste.

Beide Werte folgen dem Haldenspeicher der gepinnten Testsuite, denn dieser ist der
bestimmende Posten: 32 GiB bei einer Testsuite der Generation 3.x, zuzüglich etwa
8 GiB für IRIS, das Web Gateway und den Host, zuzüglich 2 GiB für das Modul. Bei
einer Testsuite der Generation 2.x — die kein Modul `Connect` enthält — sind es
16 GiB Haldenspeicher und damit 24 GiB.

Die Hardware ist nicht der einzige Grund, aus dem das Modul außer Reichweite sein
kann: es existiert **nur in der Generation 3.x der Testsuite**. Ist eine Version der
Generation 2.x festgelegt, gilt dieselbe Regel — `true` bricht ab, `auto` lässt das
Modul mit dieser Begründung aus. Das ist dort **kein Mangel des Durchgangs**: eine
Suite der Generation 2.x enthält keinen `@Connect`-Prüffall, ihr offizieller Umfang
der Stufe 5 ist also auch ohne das Modul vollständig.

Welche der beiden Konfigurationen eine Runde verwendet hat, steht in deren eigenem
Nachweisdatensatz. Wurde das Modul unter `auto` ausgelassen, ist die Begründung in
`run/connect-unsupported.json` festgehalten — mit dem Feld `cause`, das `hardware`
von `suite` unterscheidet — und wird in `run.json` übernommen; ein verpflichtendes
Modul fehlt damit an keiner Stelle ohne Begründung. `make test-connect` wird stets
wie `true` behandelt — wer das Modul ausdrücklich anfordert, soll keinen
stillschweigend übersprungenen Lauf erhalten.

### Nachweis der Identität des Prüfgegenstands

Drei voneinander unabhängige Angaben werden aufgezeichnet und in jeden
Nachweisdatensatz kopiert:

| Angabe | Ort im Nachweisdatensatz |
|---|---|
| Image-Tag | `provenance/env.resolved.txt`, `<variant>/run.json` |
| Registry-Digest (`sha256:…`) | ebenda — maßgeblich, denn ein Tag kann verschoben werden, ein Digest nicht |
| Registry-Digest des Web Gateway | ebenda, als `WEBGATEWAY_IMAGE_DIGEST` — mit demselben Gewicht aufgezeichnet, da das Gateway Bestandteil des Prüfgegenstands ist |
| Build-Kennung der Instanz (`$ZV`) | `provenance/iris-provenance.json`, von der Instanz selbst geschrieben |

`iris-provenance.json` wird vom Prüfgegenstand selbst erzeugt und enthält
ausschließlich zurückgelesene Werte — Namespaces, Endpunkte, die tatsächlich
geladenen FHIR-Pakete und die wirksamen Konfigurationswerte. Der Unterschied
zwischen der geplanten und der geladenen Konfiguration ist der Unterschied zwischen
Absicht und Nachweis; nur letzteres ist Beweis.

## Prüfwerkzeug

| Merkmal | Wert |
|---|---|
| Werkzeug | Offizielle ISiK-Testsuite der Gematik |
| Version | **2.7.0** (aktuellster Release, veröffentlicht am 06.07.2026, am 07.08.2026 unverändert aktuell) |
| Bezugsquelle | `gematik1/isik-testsuite:2.7.0`, vorkonfiguriertes Container-Image |
| Rahmenwerk | Gematik Tiger 4.3.1, Cucumber, Serenity BDD 5.3.10, JUnit 6.1.1, Java 17 |
| Referenzvalidator | `tiger-testsuite-validator` 1.1.9, `tiger.fhir` 1.2.15 |

Die Version des Prüfwerkzeugs ist **festgelegt**. Das ist keine Vorsicht, sondern
eine Anforderung an die Nachvollziehbarkeit: ein Release der Testsuite ändert den
Bestand an Testfällen, die Versionen der FHIR-Pakete, gegen die der
Referenzvalidator prüft, *und* die Gestalt der Platzhalter, die die hier
bereitgestellten Testdaten bedienen müssen. Alles drei ist Teil des Ergebnisses,
und das Letztgenannte scheitert **nicht sichtbar**: die Testdaten werden weiterhin
geladen, ein Prüffall wertet dann aber gegen Daten aus, die nicht der Erwartung
seiner Feature-Datei entsprechen — und das erscheint als Mangel des
Prüfgegenstands. Genau diese Fehlzuordnung soll dieses Projekt ausschließen.

**Prüfgegenstand und Prüfwerkzeug werden deshalb getrennt festgelegt.** Der
Prüfgegenstand wird standardmäßig auf dem neuesten Build der Linie 2026 geprüft
(`MODE=latest`) — das ist die Aussage, die ein Bestätigungsverfahren gewöhnlich
verlangt, und der geprüfte Build bleibt über Registry-Digest und Build-Kennung
eindeutig belegt. Das Prüfwerkzeug bleibt davon unberührt und wird nur durch eine
zweite, ausdrückliche Einstellung freigegeben
(`TESTSUITE_VERSION_TRACK=latest`), die eine erneute Prüfung der Testdaten nach
sich zieht. In beiden Fällen wird zusätzlich zum Tag der Registry-Digest
aufgezeichnet, ebenso, auf welchem der beiden Wege die jeweilige Version zustande
kam (`IRIS_VERSION_SOURCE`, `TESTSUITE_VERSION_SOURCE`) und welcher Release der
Testsuite zum Zeitpunkt des Laufs der neueste war
(`TESTSUITE_LATEST_AVAILABLE`) — ein veralteter Stand ist damit eine
aufgezeichnete Tatsache und keine spätere Recherche.

**Das Prüfwerkzeug wird unverändert verwendet.** Insbesondere wird **keine
Feature-Datei geändert.** Eine geänderte Testfalldatei würde den Testlauf
entwerten. Die für diese Umgebung erforderlichen Anpassungen — die Adresse des
Prüfgegenstands, die Basic-Authentifizierung, das Weiterleiten des Pfadanteils —
liegen ausschließlich in der Tiger-Konfiguration und sind dort einzeln als
`[DEVIATION]` gekennzeichnet.

Die Versionsangaben oben sind aus dem eingereichten Artefakt selbst überprüfbar:
Maven legt die `pom.xml` in `test-report.zip` ab.

## Prüfumgebung

Drei Container in einem eigenen, isolierten Docker-Netz:

| Komponente | Adresse | Rolle |
|---|---|---|
| `isik-iris` | 172.31.0.10 | Prüfgegenstand (Kern; lauscht ausschließlich auf dem Superserver-Port 1972, spricht selbst kein HTTP) |
| `isik-webgateway` | 172.31.0.30 | Prüfgegenstand (HTTP-Zugang, Port 80) — an diese Adresse richtet das Prüfwerkzeug jede Anfrage |
| `isik-testsuite-stufeN` | 172.31.0.20 | Prüfwerkzeug (genau eine Stufe je Lauf) |
| Netz | 172.31.0.0/24, Gateway 172.31.0.1, Bridge `br-isik` | eigenes Subnetz, feste Adressen |

Die ersten beiden Container bilden gemeinsam den Prüfgegenstand; der Grund ist im
Abschnitt [Der Prüfgegenstand besteht aus zwei
Containern](#der-prüfgegenstand-besteht-aus-zwei-containern) dargelegt.

Ist das Modul `Connect` Teil des Durchgangs — der Regelfall, siehe oben —, tritt
ein vierter Container hinzu:

| Komponente | Adresse | Rolle |
|---|---|---|
| `isik-authserver` | 172.31.0.40, Name `isik-as` | Autorisierungsserver (Keycloak) — **Prüfmittel, nicht Prüfgegenstand** |

Hinzu tritt außerdem eine zweite, TLS-tragende Zugangsadresse desselben
Web-Gateway-Containers. Es entsteht **keine zweite Instanz des Prüfgegenstands**:
dieselbe Webanwendung, dieselben Daten, ein zweiter Zugangsweg.

Die Adressen sind statisch vergeben. Das ist kein Selbstzweck: dieselbe
Zeichenkette erscheint in der Tiger-Konfiguration, im Protokoll der Testdatenladung,
in den im Fehlerbericht zitierten HTTP-Anfragen und in einer etwaigen Firewall-Regel
des Hosts. Eine prüfende Person muss keinen Containernamen auflösen, der nicht mehr
existiert.

Internetzugang besteht ausschließlich über NAT durch das Host-Gateway und wird nur
für das Beziehen der drei Images benötigt. Die FHIR-Pakete werden im
Standardbetrieb aus dem Image der Testsuite selbst entnommen; ein Testlauf ist damit
ohne Internetzugang durchführbar.

**Die Abschottung selbst wird nicht von dieser Umgebung durchgesetzt.** Sie stellt
eine Bridge-Schnittstelle und ein CIDR zur Adressierung bereit; das Setzen von
Firewall-Regeln ist eine Entscheidung auf Host-Ebene.

## Prüfumfang

### Gegen welchen Akteur ein Ergebnis gelesen wird

ISiK formuliert seine Anforderungen gegenüber einer **Rolle** — einem
`CapabilityStatement`, das Interaktionen, Suchparameter und Profile benennt — und
bindet die Bestätigung an einen **Akteur**: ein `CapabilityStatement`, das selbst
keine Fähigkeit erklärt, sondern in `imports` eine Menge von Rollen aufführt, jede
mit `SHALL` oder `MAY` in der Erweiterung
`ExtensionISiKCapabilityStatementImportsExpectation`.

Gezählt auf `de.gematik.isik 5.1.3`: **32** solcher Dokumente — **10 Akteure**,
**22 Rollen**, **50 Importkanten**, davon **48 `SHALL`** und **2 `MAY`**. Beide
`MAY`-Kanten gehören zu `ISiKCapabilityStatementDokumentenServerAkteur` und
betreffen `MetadatenErzeugenRolle` und `MetadatenUpdateRolle`. Diese Zahlen sind
Eigenschaften der Paketversion, nicht dieser Umgebung; der Katalog eines
Durchgangs wird aus den Paketen abgeleitet, die dieser Durchgang geladen hat, und
`make roles` gibt ihn aus.

Weil sie Eigenschaften einer fremden Veröffentlichung sind, werden sie geprüft und
nicht vorausgesetzt: `make check` vergleicht den aufgebauten Katalog Zahl für Zahl
mit der hier genannten Aufnahme — Dokumente, Akteure, Rollen, Kanten, `SHALL`,
`MAY`, beide `MAY`-Kanten namentlich und je Akteur die Zahl seiner Importe. Eine
Abweichung wird als Aufforderung gemeldet, die Zahlen neu zu erheben, bevor ein
nach Akteuren getrenntes Dokument verwendet wird, und ausdrücklich nicht als
Mangel einer der beiden Seiten. Ohne diese Prüfung bliebe eine umbenannte Rolle
oder eine entfallene Erwartungsangabe unbemerkt: eine fehlende Angabe wird als
*unstated*, eine umbenannte Rolle als `dangling` verzeichnet — beides wird
berichtet, beides lässt für sich genommen nichts fehlschlagen.

**Für die Bewertung ist das wesentlich**, denn derselbe fehlgeschlagene Prüffall
ist für einen Akteur ein blockierender Mangel und für einen anderen ohne Belang:
wer eine Rolle mit `MAY` importiert, ist nicht verpflichtet, sie zu erbringen. Eine
Zahl von Lücken ohne den Akteur, für den sie gezählt wurde, ist daher keine
Aussage.

**Die Auswahl schränkt den ausgeführten Umfang nicht ein.** Ausgeführt wird genau
ein vollständiger Durchgang, die Zuordnung erfolgt danach. Die zehn Akteure
überschneiden sich stark — die Summe ihrer Importhüllen ergibt 546 Zuordnungen auf
die 188 vorhandenen Feature-Dateien —, eine getrennte Messung je Akteur wäre also
der fünffache Aufwand für denselben Nachweis. Die Auswahl entscheidet nicht, *was*
gemessen wird, sondern *was das Gemessene bedeutet*.

Die Zuordnung stammt von der Testsuite selbst: jede Feature-Datei trägt die Rolle,
die sie prüft, als Cucumber-Marke, und `gap-analysis/build_index.py` löst diese
Marke auf drei Wegen gegen die geladenen `CapabilityStatement`s auf — über den
letzten Abschnitt der kanonischen URL, über denselben ohne das Präfix
`ISiKCapabilityStatement` (so schreibt 3.0.9 ihre zwei Akteursmarken) und über den
`name` des Dokuments (so bezeichnet 2.7.0 die Terminologie-Rolle, unter dem oben
genannten Namen mit verdoppeltem Präfix). Eine Marke, die danach weiterhin auf
kein Dokument führt, wird als Hinweis im Index festgehalten und berichtet, nicht
stillschweigend verworfen: sie würde sonst eine Zuordnungsmenge leeren, und ein
auf eine leere Menge bezogener Bericht liest sich wie „keine Lücken“ und nicht
wie „nichts gemessen“.

| Festgelegt durch | Geltung | In `run.json` aufgezeichnet als |
|---|---|---|
| `ISIK_ROLES` in `.env` | jeder Durchgang | `ISIK_ROLES in <Pfad>` |
| `make … ROLES=…` | ein einzelner Aufruf | `command line (--roles)` |
| keines von beiden | alle Akteure der geladenen ISiK-Pakete | `unset - every Akteur the loaded ISiK packages define` |

Zulässig sind Akteursnamen, Rollennamen, kanonische URLs und `all`, durch Komma
getrennt; das Präfix `ISiKCapabilityStatement` ist entbehrlich, Groß- und
Kleinschreibung sowie Trennzeichen bleiben unbeachtet. Zulässig ist auch der
`name` des jeweiligen `CapabilityStatement` selbst, denn in 5.1.3 stimmt er
dreimal nicht mit dem letzten Abschnitt der kanonischen URL überein:
`ISiK-CapabilityStatementBasisServerAkteur` (zusätzlicher Bindestrich),
`ISiKCapabilityStatementVitalSignStandardSource Rolle` (eingefügtes Leerzeichen)
und `ISiKCapabilityISiKCapabilityStatementTerminologieRolle` (verdoppeltes
Präfix). Wer die Namen dem veröffentlichten Implementierungsleitfaden entnimmt,
gibt ein, was dort steht. Namen werden erst nach den kanonischen Bezeichnern und
nur dann berücksichtigt, wenn sie mit keinem von ihnen zusammenfallen; ein
Freitextname kann einen kanonischen Bezeichner somit nicht mehrdeutig machen. Der
Name mit dem Leerzeichen lässt sich nicht als ein Argument übergeben, weil die
Auswahl auch an Leerzeichen trennt — hier ist der kanonische Bezeichner
anzugeben, den `make roles` ausgibt.

`make roles` gibt den Katalog aus: zuerst die Akteure, dann die Rollen und
zuletzt — sofern die geladenen Pakete solche enthalten — die
`CapabilityStatement`s, die kein Akteur importiert. Diese sind wählbar und werden
getrennt von den Rollen gezählt; unter Testsuite 2.7.0 sind es die sieben
Moduldokumente der ISiK-Stufe 3, die nichts importiert, weil ISiK 3 kein
Akteur-/Rollenmodell kennt, und ein Umfang, der nur aus einem von ihnen besteht,
hält keine Bestätigung zurück. **Ein unbekannter Name bricht den Durchgang ab,
bevor der erste Container startet**, mit dem Katalog auf der Fehlerausgabe: ein
Tippfehler darf keinen dreistündigen Lauf kosten.

Die vollständige Auflösung wird in `run.json` unter `roleSelection` festgehalten —
die angegebene Zeichenkette, ihre Herkunft, je Akteur seine Importkanten, je Rolle
ihre Erwartung, der Katalog, gegen den aufgelöst wurde, und jede beim Auflösen
erhobene Warnung. Die Herkunft nimmt einen von vier Werten an (`default-all`,
`selected`, `declared`, `selected-and-contradicted`), und **jedes erzeugte Dokument
nennt ihn**.

#### Die Selbstauskunft des Prüfgegenstands wird mitgeprüft

Vor dem Start der Suite wird `/metadata` des Prüfgegenstands gelesen und das
Dokument als `sut-capabilitystatement.json` im Laufverzeichnis abgelegt — und zwar
nur, wenn es als `CapabilityStatement` auswertbar ist; eine unter diesem Namen
abgelegte HTML-Fehlerseite wäre ein Zitat auf ein Dokument, das nicht aussagt, was
der Bericht behauptet. Jede Akteursdefinition der ISiK verlangt von einem
umsetzenden System, dass sein eigenes `CapabilityStatement` `kind = instance`
trägt, Software und Version benennt und in `instantiates` die kanonische URL jeder
umgesetzten Rolle aufführt.

**Die offizielle Testsuite prüft dies nicht.** Sie fragt den Server nach den
Fähigkeiten, von denen ihr gesagt wurde, er habe sie, und nie danach, ob der Server
selbst sie behauptet. Ein System könnte damit jeden Prüffall eines Akteurs bestehen
und gleichwohl ein `CapabilityStatement` veröffentlichen, das keinen Akteur
ausweist — und genau darauf würde ein Client handeln, der Fähigkeiten über
Discovery ermittelt.

Die Prüfung ist deshalb eine eigene, und ihre Befunde werden als Befunde geführt:
in `analysis/results.md` Abschnitt 1 unter dem Code der jeweils verletzten
Anforderung (`kind-not-instance` und so fort) und in Abschnitt 4.1 jeder
`GAP-ANALYSIS*.md` unter eigenen Kennungen der Form `DECL-nnn`. Sie werden
**bewusst nicht** zu den Lücken gezählt: kein Szenario des offiziellen Berichts
sichert sie zu, und sie mitzuzählen bräche die Abrechnung, die belegt, dass jeder
fehlgeschlagene Fall erfasst ist.

Widerspricht die Selbstauskunft der Auswahl, so **setzt sie sie nicht außer
Kraft**: die Herkunft lautet dann `selected-and-contradicted`, beide Angaben werden
genannt, und maßgeblich bleibt die Auswahl. Andernfalls könnte sich ein System, das
eine Rolle in `instantiates` auslässt, genau denjenigen Prüfungen entziehen, die
den Mangel aufgedeckt hätten. Rollen, die der Prüfgegenstand über die Auswahl
hinaus deklariert, werden **ohne Bewertung** berichtet — ein System darf mehr
umsetzen als ein Durchgang messen konnte, und die einzige belastbare Aussage ist,
dass diese Behauptungen hier nicht geprüft wurden. Fehlt `/metadata`, gilt das
nicht als bestanden: die Dokumente halten fest, dass die Deklaration nicht geprüft
wurde.

### Testfallauswahl

| Stufe | Tag-Ausdruck |
|---|---|
| ISiK Stufe 3 | `@Stufe3 and (not @Optional)` |
| ISiK Stufe 5 | `@Stufe5 and (not @Optional)` |

Diese Ausdrücke sind die Voreinstellungen der Maven-Profile der Testsuite selbst
und **entsprechen dem offiziellen Zertifizierungsumfang**: alle verpflichtenden
Testfälle, keine optionalen.

Der zusätzliche Lauf eines Durchgangs mit dem Modul `Connect` verwendet
`@Stufe5 and @Connect and (not @Optional)`. Das ist **eine Teilmenge** des
offiziellen Umfangs der Stufe 5 und kein anderer Umfang: der Ausdruck wählt das
Modul mit dem Tag der Suite selbst aus und behält deren `(not @Optional)` bei, so
dass kein Fall läuft, der im vollständigen Lauf nicht ebenfalls gelaufen wäre. Der
vollständige Lauf findet unverändert statt; `scopePartition` in `run.json`
unterscheidet die beiden (siehe [03-ergebnisse.md](03-ergebnisse.md)).

Jeder andere Ausdruck kennzeichnet den Lauf automatisch als Diagnoselauf
(`conformanceScope: false` in `run.json`), und das erzeugte Ergebnisdokument stellt
ausdrücklich fest, dass der Bericht **kein Konformitätsergebnis** ist und nicht zum
*Bestätigungsverfahren* eingereicht werden darf.

### Umfang in Zahlen

Gezählt auf Testsuite **2.7.0**, der letzten Version, die beide Stufen enthält.
Jede Zahl ist eine Eigenschaft der Testsuite-Version; siehe
[03-ergebnisse.md](03-ergebnisse.md) für die Zählung auf 3.0.9.

| | Stufe 3 | Stufe 5 | Summe |
|---|---:|---:|---:|
| Feature-Dateien | 96 | 124 | 220 |
| davon im Prüfumfang | 74 | 111 | 185 |
| **Ausgeführte Testfälle** | **506** | **895** | **1401** |
| davon prüfend | 432 | 783 | **1215** |
| davon Vorbedingungsblöcke | 74 | 112 | **186** |

**Zwei Bezugsgrößen, die nicht austauschbar sind.** Die 186
`@vorbedingung`-Blöcke sind echte Szenarien und werden ausgeführt, halten aber
lediglich die benötigten Testdaten als Prosa fest und prüfen den Prüfgegenstand
nicht. Die 186 Blöcke sind 13 % der ausgeführten Fälle und bestehen ausnahmslos;
eine auf 1401 bezogene Erfolgsquote kann daher unabhängig vom Verhalten des
Prüfgegenstands nicht unter 13 % fallen und ist damit **zu günstig** — ein zu
günstiger Fehler ist derjenige, nach dem eine prüfende Stelle zuerst sucht.
**Maßgebliche Bezugsgröße für eine Konformitätsaussage ist 1215.**

Ein `Scenario Outline` zählt **je Zeile des `Examples`-Blocks als ein Testfall**.
Das entspricht der Zählweise von Cucumber und Serenity
(`TestOutcome.getTestCount()`) und ist der Grund, weshalb die Summen über der Anzahl
der Szenario-Schlüsselwörter liegen.

Diese Zahlen sind aus den Feature-Dateien des festgelegten Images selbst abgeleitet
(`provenance/requirements.json`) und im Ergebnisdokument gegen drei voneinander
unabhängige Zählungen abgeglichen.

### Geprüfte Module

| Modul | Stufe 3 (ausgeführt / prüfend) | Stufe 5 (ausgeführt / prüfend) |
|---|---:|---:|
| Basismodul | 181 / 157 | 293 / 257 |
| Dokumentenaustausch | 41 / 37 | 31 / 28 |
| Medikation | 165 / 139 | 323 / 278 |
| Terminplanung | 69 / 59 | 144 / 129 |
| Vitalparameter | 47 / 38 | 104 / 91 |
| Shared | 3 / 2 | — |

Alle fünf ISiK-Module werden in beiden Stufen vollständig geprüft.

Die Generation 3.x der Testsuite gliedert die Stufe 5 feiner und führt neben den
oben genannten weitere Module, darunter `Connect` mit **32 Prüffällen**. Diese 32
Fälle sind Teil des offiziellen Umfangs der Stufe 5 und werden in jedem Durchgang
ausgeführt — `@Connect` trägt kein `@Optional`. Im vollständigen Lauf legen sie
dabei kein Zugriffstoken vor; der zusätzliche Lauf des Moduls, der sie mit Token
misst, ist der Regelfall und entfällt nur auf einem Host unterhalb der
Untergrenze oder auf Anweisung der bedienenden Person. Welche Folge das jeweils
hat, steht in
[02-bestaetigungsverfahren.md](02-bestaetigungsverfahren.md) und
[03-ergebnisse.md](03-ergebnisse.md).

## Geladene FHIR-Pakete

**Die Auswahl der Pakete ist keine Entscheidung dieses Projekts.** Maßgeblich ist
die Konfiguration des Referenzvalidators im Image der Testsuite selbst
(`refv-plugins/*/config.yaml`). Aus ihr wird die Liste `name@version` abgeleitet und
in den Prüfgegenstand geladen.

Der Grund ist die Zuordenbarkeit von Fehlschlägen: würden Prüfgegenstand und
Validator unterschiedliche Paketversionen verwenden, meldete die Testsuite
Profilfehler, die auf einen Versionsunterschied und nicht auf eine Lücke im Produkt
zurückgehen — für ein Vorhaben, dessen Ergebnis eine Lückenanalyse ist, das
denkbar schlechteste Resultat.

Insgesamt sind 34 Pakete beteiligt. Die stufentragenden:

| Paket | Stufe |
|---|---|
| `de.gematik.isik-basismodul@3.1.1` | 3 |
| `de.gematik.isik-dokumentenaustausch@3.1.1` | 3 |
| `de.gematik.isik-medikation@3.1.1` | 3 |
| `de.gematik.isik-terminplanung@3.1.1` | 3 |
| `de.gematik.isik-vitalparameter@3.1.1` | 3 |
| `de.gematik.isik3-dokumentenaustausch-terminology@1.0.0` | 3 |
| `de.gematik.isik@5.1.2` | 5 |

Die übrigen bilden die Abhängigkeitshülle (`hl7.fhir.r4.core@4.0.1`,
`de.basisprofil.r4` in beiden Versionen, `hl7.terminology.r4`, `dvmd.kdl.r4*`,
`ihe.*`, `hl7.fhir.uv.*`, MII-Kerndatensatz). Vollständig aufgeführt mit SHA-256 je
Paketarchiv in `provenance/packages/MANIFEST.txt`, mit Zuordnung zum Endpunkt in
`provenance/package-plan.json`, und zurückgelesen aus der Instanz in
`provenance/iris-provenance.json`.

## Testdaten

**Die Testsuite legt keine Ressourcen an.** Jedes Szenario liest Ressourcen, die
unter genau den Kennungen bereits vorhanden sein müssen, die der eigene
Testdatenvertrag der Suite benennt (11 YAML-Dateien, 287 Schlüssel). Den *Inhalt*
dieser Ressourcen benennt die Suite ausschließlich als Prosa in den
`@vorbedingung`-Blöcken der Testfälle — 221 solcher Blöcke in 220 Feature-Dateien.

Die Erzeugung dieses Datenbestands ist damit Voraussetzung des gesamten Testlaufs,
und ihre Richtigkeit ist in einem Punkt entscheidend:

> Eine fehlende oder nicht konforme Testdatenressource erzeugt einen Fehlschlag,
> der **im offiziellen Bericht nicht von einer Konformitätslücke des
> Prüfgegenstands zu unterscheiden ist.**

Die Vermeidung dieser Fehlzuordnung ist der Grund für die Prüfungen, die dem
Testlauf vorgeschaltet sind: Abgleich gegen die aus den Feature-Dateien
extrahierten Zusicherungen, Prüfung der Referenzanforderungen der Suchszenarien,
Rücklesen jeder geschriebenen Ressource und `$validate` gegen den Validator des
Prüfgegenstands selbst. Deren Ergebnis liegt je Ressource in
`provenance/seed/<Stufe>.json` vor und wird **vor** dem Testlauf geschrieben — es ist
damit geeignet, einen Fehlschlag im Nachhinein diesem Projekt und nicht dem Produkt
zuzuordnen.

Der Testdatenvertrag der Suite selbst wird **byteweise** gegen die Dateien des
offiziellen Releases verglichen; jede Abweichung bricht den Lauf ab. Das Protokoll
liegt mit SHA-256 je Datei in `provenance/tiger-TESTDATA-PARITY.txt`.

Die Vergleichsgrundlage stammt **nicht** aus dem Image: das Image der Testsuite
enthält keinen Testdatenvertrag (`/app/testdata` existiert dort nicht; die Datei
wird zur Laufzeit vom Betreiber bereitgestellt, weshalb diese Umgebung sie selbst
einhängt). Die 11 Vertragsdateien werden daher aus dem Release-Tag des
Quellrepositoriums der Suite bezogen, festgelegt auf dieselbe Version wie das
Image. Die Herkunft ist im Kopf der Protokolldatei vermerkt.
Zulässig sind ausschließlich zwei zusätzliche Überlagerungsdateien, die
ausschließlich Schlüssel *ergänzen*, welche die Feature-Dateien der Suite
referenzieren, ihre eigenen Vertragsdateien aber nicht definieren
(siehe [02-bestaetigungsverfahren.md](02-bestaetigungsverfahren.md#festgestellte-mängel-des-prüfwerkzeugs)).

## Erzeugte Dokumente

| Dokument | Adressat | Status |
|---|---|---|
| `<variant>/official/test-report.zip` | Gematik / TITUS | **maßgeblich** — Artefakt des Bestätigungsverfahrens |
| `analysis/results.md` | prüfende Stelle | abgeleitet; jede Aussage zitiert die belegende Datei im offiziellen Bericht |
| `GAP-ANALYSIS.md` | Produktentwicklung InterSystems | abgeleitet und auslegend, englischsprachig; **keine regulatorische Dokumentation** |
| `GAP-ANALYSIS-<Akteur>.md` | Produktentwicklung InterSystems | dieselben Befunde, gewichtet gegen die Anforderungen **eines** Akteurs — je Akteur, gegen den der Durchgang gelesen wurde, ein Dokument neben dem zusammengefassten |
| `CASE-EVIDENCE.md` | Produktentwicklung InterSystems | abgeleitet, englischsprachig; Anhang der Lückenanalyse mit einer Klausel je fehlgeschlagenem Fall; **keine regulatorische Dokumentation** |

Die Trennung ist beabsichtigt: die Auslegung liegt in einer anders benannten Datei
im Wurzelverzeichnis des Nachweisdatensatzes und nicht unter `analysis/`, damit
Nachweis und Auslegung auf den ersten Blick unterscheidbar bleiben.

Die Dokumente je Akteur entstehen **aus derselben Messung** und enthalten dieselben
Einträge unter denselben Kennungen; gewichtet wird lediglich unterschiedlich. Ein
Dokument je Akteur wird erzeugt, sobald die Auswahl mehr als einen Akteur umfasst —
also auch im Vorgabefall, in dem alle Akteure angenommen werden. Umfasst sie genau
einen, bleibt es bei `GAP-ANALYSIS.md`, denn dieses ist dann bereits gegen genau
diesen Akteur geschrieben. Welche Dokumente ein Durchgang erzeugt hat, führt
`gap-analysis.json` unter `documents` auf; dieselbe Liste wird in
`analysis/MANIFEST.txt` mit Prüfsumme nachgewiesen.

Näheres zur Bewertung eines Ergebnisses in
[03-ergebnisse.md](03-ergebnisse.md), zum Ablauf in
[02-bestaetigungsverfahren.md](02-bestaetigungsverfahren.md).
