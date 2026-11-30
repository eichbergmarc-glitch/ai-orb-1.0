"""Tests fuer den Themen-Browser (27.11.2026) - ohne Netz."""

from __future__ import annotations

import html
import json

from backend.knowledge import themenbrowser as tb


def test_fragen_werden_erkannt():
    assert tb.anfrage_pruefen("Synapse, was weisst du über das Römische Reich?") == ("frage", "römische reich")
    assert tb.anfrage_pruefen("Erkläre mir Quantenverschränkung")[0] == "frage"
    assert tb.anfrage_pruefen("Warum ist der Himmel blau?")[0] == "frage"


def test_news_werden_erkannt():
    art, begriff = tb.anfrage_pruefen("Zeig mir die News zur Ukraine")
    assert art == "news" and "ukraine" in begriff
    assert tb.anfrage_pruefen("Was gibt es Neues?") == ("news", "Schweiz")


def test_befehle_und_plaudereien_nicht():
    for satz in (
        "Stopp", "wie geht es dir", "wer bist du", "was kannst du alles",
        "wie spät ist es", "Schreib das nächste Kapitel", "Wie wird das Wetter morgen?",
        "Wie kann ich das Hörbuch auf dem iPad öffnen", "Stell einen Timer auf fünf Minuten",
        "Was habe ich morgen vor?", "ok",
    ):
        assert tb.anfrage_pruefen(satz) is None, satz


def test_bing_bilder_lesen():
    m = html.escape(json.dumps({"murl": "https://a.ch/rom.jpg", "turl": "https://tse/th1",
                                "purl": "https://www.a.ch/rom", "t": "Kolosseum &amp; Forum"}))
    seite = f'<a class="iusc" style="x" m="{m}" href="#">x</a>'
    bilder = tb._bing_bilder_aus(seite)
    assert bilder[0]["bild"] == "https://a.ch/rom.jpg"
    assert bilder[0]["quelle"] == "a.ch"
    assert bilder[0]["vorschau"] == "https://tse/th1"


def test_news_rss_lesen():
    rss = """<rss><channel><item><title>Lawine im Wallis</title>
    <link>https://www.srf.ch/news/lawine</link><description>Text &lt;b&gt;fett&lt;/b&gt;</description>
    <pubDate>Fri, 27 Nov 2026 15:00:00 GMT</pubDate><News:Source>SRF</News:Source>
    <News:Image>https://www.bing.com/th?id=OVFT.abc&amp;pid=News</News:Image></item>
    <item><title>Ohne Bild</title><link>https://nzz.ch/x</link></item></channel></rss>"""
    meldungen = tb._news_aus_rss(rss)
    assert meldungen[0]["titel"] == "Lawine im Wallis"
    assert meldungen[0]["quelle"] == "SRF"
    assert meldungen[0]["bild"].startswith("https://www.bing.com/th?id=OVFT.abc&pid=News&w=640")
    assert meldungen[0]["text"] == "Text fett"
    assert meldungen[1]["bild"] == "" and meldungen[1]["quelle"] == "nzz.ch"


def test_doppelte_bilder_raus_und_gemischt():
    a = [{"bild": "https://x/1.jpg"}, {"bild": "https://x/2.jpg?w=1"}]
    b = [{"bild": "https://x/2.jpg?w=2"}, {"bild": "https://x/3.jpg"}]
    ergebnis = tb._ohne_doppelte_bilder([a, b], 10)
    assert [e["bild"] for e in ergebnis] == ["https://x/1.jpg", "https://x/2.jpg?w=2", "https://x/3.jpg"]


def test_stand_und_generation(monkeypatch):
    geoeffnet = []
    monkeypatch.setattr("webbrowser.open", lambda url, new=0: geoeffnet.append(url) or True)
    monkeypatch.setattr(tb, "_sicher_sammeln", lambda *a: None)
    assert tb.zeigen("Rom", art="frage", suchbegriff="rom")
    antwort = tb.stand({"v": "-1", "sichtbar": "1"})
    assert antwort["thema"]["titel"] == "Rom" and antwort["thema"]["stufe"] == "suche"
    assert len(geoeffnet) == 1 and geoeffnet[0].endswith("/themen")
    # Seite ist sichtbar offen: kein neuer Tab, nur Aktualisierung.
    tb.zeigen("Athen", art="frage", suchbegriff="athen")
    assert len(geoeffnet) == 1
    assert tb.stand({"v": str(antwort["v"])})["thema"]["titel"] == "Athen"
    # Ein alter Abruf darf das neue Thema nicht ueberschreiben.
    assert tb._setzen(tb._generation - 1, {"titel": "alt"}) is False
    # Unveraendert: nur die Versionsnummer zurueck.
    v = tb.stand({})["v"]
    assert tb.stand({"v": str(v)}) == {"v": v}


def test_seite_ist_html():
    seite = tb.seite_html()
    assert seite["_status"] == 200 and "/themen/stand" in seite["_html"]
