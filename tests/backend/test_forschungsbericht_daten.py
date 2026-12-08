"""Tests: Der Forschungsbericht soll den Erkenntnisteil nennen, nicht nur Titel.

28.11.2026: Der Lauf schreibt bisher nur Titel, Quelle und Art ins Protokoll.
Damit kann Synapse auf Nachfrage nicht sagen, *was* sie gelernt hat. Die
Karte selbst muss im Protokoll landen und im Lauf-Rueckgabe mitgehen.
"""

from __future__ import annotations


def test_protokoll_speichert_den_erkenntnisteil(monkeypatch, tmp_path) -> None:
    import backend.research.forschungslauf as fl
    import backend.knowledge.wissensbibliothek as wb

    monkeypatch.setattr(fl, "_ordner", lambda: tmp_path)

    class _Buch:
        def __init__(self) -> None:
            self.gespeichert: list[tuple[str, str]] = []

        def merke(self, titel: str, text: str, **kwargs) -> bool:
            self.gespeichert.append((titel, text))
            return True

    buch = _Buch()
    monkeypatch.setattr(wb, "bibliothek", lambda: buch)
    monkeypatch.setattr(
        fl,
        "karten_schreiben",
        lambda gebiet, arbeiten: [
            {
                "titel": "Teststudie",
                "text": (
                    "Die Studie zeigt X. "
                    "Einordnung: Fachzeitschrift: Testzeitschrift. "
                    "Veroeffentlicht 2026-12-08. "
                    "Gebiet: KI. "
                    "Original: «Teststudie»."
                ),
                "url": "https://example.org/a",
                "art": "forschung",
            }
        ],
    )

    fl._QUELLEN["testquelle"] = lambda begriff, n: [
        {
            "id": "test-1",
            "titel": "Teststudie",
            "abstract": "x" * 250,
            "url": "https://example.org/a",
            "datum": "2026-12-08",
            "einordnung": "Fachzeitschrift: Testzeitschrift",
        }
    ]
    stand: dict = {}
    karten = fl.gebiet_lernen(
        {"name": "KI", "suche": "ki", "quellen": ["testquelle"]},
        stand,
        pro_quelle=1,
    )

    assert karten
    eintrag = stand["protokoll"][-1]
    assert eintrag["text"].startswith("Die Studie zeigt X")
    assert "Einordnung: Fachzeitschrift: Testzeitschrift" in eintrag["text"]
    assert buch.gespeichert


def test_lauf_sammelt_neue_karten(monkeypatch) -> None:
    import backend.research.forschungslauf as fl

    monkeypatch.setattr(fl, "gebiete", lambda: [{"name": "KI", "suche": "ki", "quellen": []}])
    monkeypatch.setattr(
        fl,
        "gebiet_lernen",
        lambda gebiet, stand, pro_quelle=3: [
            {"titel": "Titel", "text": "Kern", "url": "https://x", "art": "forschung"}
        ],
    )
    monkeypatch.setattr(fl, "stand_lesen", lambda: {})
    monkeypatch.setattr(fl, "stand_schreiben", lambda stand: None)

    bericht = fl.lauf()

    assert bericht["gesamt"] == 1
    assert bericht["gebiete"]["KI"] == 1
    assert bericht["neu"][0]["titel"] == "Titel"
    assert bericht["neu"][0]["text"] == "Kern"


def test_bericht_kurz_enthaelt_kern_ohne_metadaten() -> None:
    import backend.research.forschungslauf as fl

    text = (
        "Die Studie zeigt X. "
        "Einordnung: Fachzeitschrift: Testzeitschrift. "
        "Gebiet: KI. "
        "Original: «Teststudie»."
    )
    auszug = fl.bericht_kurz([{"gebiet": "KI", "titel": "Titel", "text": text}])

    assert "Die Studie zeigt X" in auszug
    assert "Einordnung:" not in auszug
    assert "Original:" not in auszug
    assert "Titel" in auszug