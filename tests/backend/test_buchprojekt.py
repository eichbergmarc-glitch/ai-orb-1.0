"""Tests fuer das Buchschreiben: Erkennung, Listenform und Erhalt bestehender Texte."""

from __future__ import annotations

import re


def _daten(kapitel_text: str = "") -> dict:
    return {
        "titel": "Testbuch",
        "untertitel": "",
        "autor": "Marc",
        "kurzname": "testbuch",
        "kapitel": [{"titel": "Kapitel 1", "text": kapitel_text, "notizen": []}],
        "notizen": [],
        "quellen": {},
        "bilder": [],
    }


def test_schreibauftrag_mit_recherche_und_aufzaehlung(monkeypatch):
    from backend.knowledge import buchprojekt as bp

    text = (
        "Synapse, ich möchte, dass du recherchierst Folgendes für Kapitel 1 von dem Buch, "
        "das wir angefangen haben mit dem Titel, wie Weltreiche immer zu gehen. "
        "Im Kapitel 1 schreibst du eine Aufzählung mit Quellenangaben, und zwar eine "
        "Aufzählung in der folgenden Reihenfolge. "
        "Das Römische Reich umfasste Anzahl Kontinente, dann Anzahl Völker, Sprachen, "
        "Städte, Häfen, Menschen, Religionen und Götter. "
        "Das wäre der Text, den du schreiben sollst in Kapitel 1. "
        "Ich wiederhole, nur schreiben, nicht vorlesen oder aussprechen, sondern das "
        "Schreiben in Kapitel 1. Schreibe jetzt Kapitel."
    )
    ergebnis = bp.schreibauftrag_verstehen(text, _daten())
    assert ergebnis is not None
    assert ergebnis["kapitel"] == "1"
    assert "Römische Reich" in ergebnis["wunsch"]
    assert "Götter" in ergebnis["wunsch"]
    assert "recherchierst" not in ergebnis["wunsch"]
    assert "Das wäre der Text" not in ergebnis["wunsch"]


def test_schreibauftrag_eraenze_kapitel_eins(monkeypatch):
    from backend.knowledge import buchprojekt as bp

    ergebnis = bp.schreibauftrag_verstehen(
        "Ergänze Kapitel 1 bitte im Dokument.", _daten()
    )
    assert ergebnis is not None and ergebnis["kapitel"] == "1"
    assert "Ergänze Kapitel 1" in ergebnis["wunsch"]


def test_verfassen_listen_form_und_erhaelt_bestehendes(monkeypatch):
    from backend.knowledge import buchprojekt as bp

    anweisungen = []

    def fake_modell(anweisung, vorlage, *, schluss=False):
        anweisungen.append(anweisung)
        return (
            "1. Kontinente: 3 (Europa, Asien, Afrika) [@quelle1]\n"
            "2. Völker: etwa 20 bis 30 [@quelle2]\n"
            "3. Sprachen: über 100 [@quelle3]\n"
            "4. Städte: viele [@quelle4]\n"
            "5. Häfen: mehrere [@quelle5]\n"
            "6. Menschen: mehrere Millionen [@quelle6]\n"
            "7. Religionen: mehrere [@quelle7]\n"
            "8. Götter: viele [@quelle8]"
        )

    monkeypatch.setattr(bp, "_modell_schreiben", fake_modell)
    monkeypatch.setattr(bp, "vorbereitung", lambda daten, kapitel, unterkapitel="": "VORLAGE")
    monkeypatch.setattr(bp, "speichern", lambda *a, **k: "OK")

    bestehend = (
        "## Einleitung\n\nDas ist ein bestehender Intro.\n\n"
        "## Altes Kapitel\n\nAlte Inhalte bleiben."
    )
    daten = _daten(bestehend)
    wunsch = (
        "Das Römische Reich umfasste Anzahl Kontinente, dann Anzahl Völker, Sprachen, "
        "Städte, Häfen, Menschen, Religionen und Götter"
    )
    meldung = bp.verfassen(daten, "1", "", wunsch)

    text = daten["kapitel"][0]["text"]
    assert "Das ist ein bestehender Intro." in text
    assert "Alte Inhalte bleiben." in text
    assert "## Römisches Reich" in text
    # Acht Nummern, jede in einer eigenen Absatzzeile.
    nummern = re.findall(r"(?m)^(\d{1,2})\.\s", text)
    assert [int(n) for n in nummern] == list(range(1, 9))
    assert "nummerierte Liste" in anweisungen[-1]
    assert "nicht belegbar" in anweisungen[-1]
    # Kein Vorlesen der Textteile mehr.
    assert "Anfang:" not in meldung
    assert "Buch aktualisiert" in meldung


def test_bloecke_leer_erkennt_platzhalter():
    from backend.knowledge import buchprojekt as bp

    assert bp._bloecke_leer([{"art": "p", "text": "(Dieses Kapitel ist noch leer.)"}])
    assert bp._bloecke_leer([])
    assert not bp._bloecke_leer([{"art": "p", "text": "Reiner Text."}])
    assert not bp._abschnitt_leer("", "Die Frage ist offen.")


def test_leeres_odt_ueberschreibt_nicht_besiehenen_text(monkeypatch):
    from backend.knowledge import buchprojekt as bp

    bestehend = (
        "## Einleitung\n\nDas ist bestehender Text.\n\n"
        "## Altes Kapitel\n\nAlte Inhalte bleiben."
    )
    daten = _daten(bestehend)
    xml, _ = bp._render_inhalt(daten)
    xml = xml.replace("Das ist bestehender Text.", "(Dieses Kapitel ist noch leer.)")
    assert bp.aus_dokument_uebernehmen(daten, xml) == 0
    assert daten["kapitel"][0]["text"] == bestehend

# --- Kapitel aus einem Dokument (27.11.2026) ---------------------------------

def _minimal_pdf(text: str) -> bytes:
    """Ein kleines PDF mit einer Text-Ebene (ohne pypdf/ReportLab).

    Der lokale PDF-Fallback in anhaenge.py liest genau diesen Typ: einen
    Content-Stream mit (...) Tj-Strings. Die Umlaute sind hier absichtlich
    ASCII, damit der Test nicht von der PDF-Kodierung abhaengt.
    """
    text = (text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)"))
    content = ("BT /F1 12 Tf 72 700 Td\n"
               f"({text}) Tj\nET\n").encode("ascii")
    objekte = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    for nummer, objekt in enumerate(objekte, 1):
        out += str(nummer).encode() + b" 0 obj\n" + objekt + b"\nendobj\n"
    out += b"trailer\n<< /Root 1 0 R /Size 6 >>\n%%EOF\n"
    return bytes(out)


def test_kapitel_text_reinigen_entfernt_toc_und_titel():
    from backend.knowledge import buchprojekt as bp

    text = (
        "Wie Weltreiche untergehen\nMark Eichberg\n\nInhalt\nKapitel 1 Das Römische Reich 3\n\n"
        "KAPITEL 1 · AUFTAKT\nDas Römische Reich\n"
        "Dieser Auftakt nennt Groessenordnungen und Zeitraemen. "
        "Die Zahlen sind Schaetzungen. " * 6 +
        "\nZahlen: was sich sagen laesst und was nicht\n"
        "Kontinente: drei. Flaeche: vier Millionen. Menschen: viele.\n\n"
        "Quellen.\n(1) Beispielquelle."
    )
    aus = bp._kapitel_text_reinigen(text)
    assert "Inhalt" not in aus
    assert "KAPITEL" not in aus.upper()
    assert aus.startswith("Dieser Auftakt")
    assert aus.count("Zahlen: was sich sagen laesst und was nicht") == 1
    assert "## Quellen" in aus
    assert "(1) Beispielquelle." in aus


def test_kapitel_aus_dokument_ersetzt_text(monkeypatch, tmp_path):
    from backend.knowledge import anhaenge, buchprojekt as bp

    pfad = tmp_path / "Buchanfang.pdf"
    pfad.write_bytes(_minimal_pdf(
        "KAPITEL 1 - AUFTAKT\nDas Romische Reich\n"
        "Dieser Auftakt nennt Groessenordnungen und Zeitraemen. " * 10 +
        "Zahlen: was sich sagen laesst und was nicht\n"
        "Kontinente: drei. Flaeche: vier Millionen. Menschen: 4.937.000. " * 5 +
        "Quellen.\n(1) Beispielquelle."
    ))
    monkeypatch.setattr(bp, "speichern", lambda *a, **k: "OK")
    daten = _daten("Alte, generische Weltreichs-Texte sollen verschwinden. " * 20)
    meldung = bp.kapitel_aus_dokument(
        daten, 1, pfad, modus="ersetzen", titel="Das Römische Reich")
    assert "ersetzen" in meldung
    kapitel = daten["kapitel"][0]
    assert kapitel["titel"] == "Das Römische Reich"
    assert "Alte, generische Weltreichs-Texte" not in kapitel["text"]
    assert "Kontinente: drei" in kapitel["text"]
    assert "4.937.000" in kapitel["text"]
    assert "## Quellen" in kapitel["text"]


def test_dokument_zu_kapitel_erkennt_vorwurf(monkeypatch, tmp_path):
    from backend.knowledge import anhaenge, buchprojekt as bp

    pfad = tmp_path / "Buchanfang.pdf"
    pfad.write_bytes(_minimal_pdf("KAPITEL 1\nDieser Auftakt ist lang genug, um gelesen zu werden. " * 20))
    monkeypatch.setattr(anhaenge, "ordner", lambda: tmp_path)
    daten = _daten("Alte Texte")
    ergebnis = bp.dokument_zu_kapitel(
        "habe synapse gebeten das erste kapitel zu schreiben aber sie nimt nicht "
        "die infos die ich angegeben habe", daten)
    assert ergebnis is not None
    assert ergebnis[0] == 1
    assert ergebnis[1] == pfad


def test_dokument_zu_kapitel_ohne_quelle_oder_negativ(monkeypatch, tmp_path):
    from backend.knowledge import anhaenge, buchprojekt as bp

    pfad = tmp_path / "Buchanfang.pdf"
    pfad.write_bytes(_minimal_pdf("KAPITEL 1\n" + "Dieser Text ist nur als Test da. " * 30))
    monkeypatch.setattr(anhaenge, "ordner", lambda: tmp_path)
    daten = _daten("Alte Texte")
    assert bp.dokument_zu_kapitel("Schreib Kapitel 1 neu, aber ohne Dokument", daten) is None
    assert bp.dokument_zu_kapitel("Welche Quellen sind vorhanden?", daten) is None
    assert bp.dokument_zu_kapitel("Schreib Kapitel 2 aus dem Dokument neu", daten) is None


def test_pdf_text_fallback_liest_text_ebene(monkeypatch, tmp_path):
    """Ohne pypdf/OpenAI muss der lokale PDF-Fallback die Text-Ebene lesen."""
    from backend.knowledge import anhaenge

    pfad = tmp_path / "Buchanfang.pdf"
    pfad.write_bytes(_minimal_pdf(
        "KAPITEL 1 - AUFTAKT\n"
        "Dieser Auftakt nennt Groessenordnungen und Zeitraemen. " * 10 +
        "Kontinente: drei. Flaeche: vier Millionen. Menschen: 4.937.000. " * 5
    ))
    text = anhaenge._pdf_text_fallback(pfad, 20000)
    assert "Kontinente: drei" in text
    assert "4.937.000" in text
    assert "KAPITEL 1" in text


def test_dokument_zu_kapitel_text_ersetzen_ohne_wort_dokument(monkeypatch, tmp_path):
    """Die tatsaechlichen Formulierungen: 'Text' und 'ersetzen', ohne 'Dokument'."""
    from backend.knowledge import anhaenge, buchprojekt as bp

    pfad = tmp_path / "Buchanfang.pdf"
    pfad.write_bytes(_minimal_pdf("KAPITEL 1\n" + "Dieser Text ist nur als Test da. " * 30))
    monkeypatch.setattr(anhaenge, "ordner", lambda: tmp_path)
    daten = _daten("Alte Texte")
    for text in (
        "Also Synapse, schreibe bitte das erste Kapitel des Textes, das wir angefangen haben, "
        "wie Weltreiche untergehen, komplett neu.",
        "Synapse, du sollst das schreiben, du sollst das erste Kapitel im Text ersetzen.",
    ):
        ergebnis = bp.dokument_zu_kapitel(text, daten)
        assert ergebnis is not None
        assert ergebnis[0] == 1
        assert ergebnis[1] == pfad


def test_verfassen_komplett_neu_ersetzt_ganzes_kapitel(monkeypatch):
    from backend.knowledge import buchprojekt as bp

    alter_text = "## Alt\n\n" + ("Alte Texte. " * 40) + "\n\n## Noch Alt\n\n" + ("Noch alte Texte. " * 40)
    daten = _daten(alter_text)
    aufrufe = []

    def fake_modell(anweisung, vorlage, *, schluss=False):
        aufrufe.append((anweisung, vorlage))
        return "## Neu\n\nNeuer Kapiteltext."

    monkeypatch.setattr(bp, "_modell_schreiben", fake_modell)
    monkeypatch.setattr(bp, "speichern", lambda *a, **k: "OK")
    meldung = bp.verfassen(
        daten, "1", "",
        "Also Synapse, schreibe bitte das erste Kapitel des Textes, das wir angefangen haben, "
        "wie Weltreiche untergehen, komplett neu.")
    assert "jetzt" in meldung
    assert "Alt" not in daten["kapitel"][0]["text"]
    assert "Neuer Kapiteltext." in daten["kapitel"][0]["text"]
    assert len(aufrufe) == 1
    assert "GESAMTES KAPITEL ERSETZEN" in aufrufe[0][1]
