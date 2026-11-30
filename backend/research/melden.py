"""Synapse meldet sich von selbst (28.11.2026).

Hintergrundlaeufe (Stellen-Waechter, Forschungs-Wochenbericht) laufen in
eigenen Faeden. Sagen koennen sie etwas nur ueber den Kern des Orb - den
Weg, den auch faellige Erinnerungen nehmen (aufs Handy, sonst am PC
gesprochen). Der Kern meldet ihn hier mit ``melder_setzen`` an.

Nachts wird nichts gesagt: Ausserhalb von ``hinweise.von`` bis
``hinweise.bis`` (Standard 8 bis 21 Uhr) warten Meldungen, bis wieder Tag ist.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Awaitable, Callable

from backend.system.logging_setup import get_logger

logger = get_logger(__name__)

_lock = threading.Lock()
_melder: Callable[[str], Awaitable[Any]] | None = None
_loop_holen: Callable[[], Any] | None = None
_warteschlange: list[str] = []


def melder_setzen(melder: Callable[[str], Awaitable[Any]], loop_holen: Callable[[], Any]) -> None:
    global _melder, _loop_holen
    _melder, _loop_holen = melder, loop_holen


def _einstellung(name: str, standard: int) -> int:
    try:
        from backend.config import get_config

        return int(get_config().get(f"hinweise.{name}", standard))
    except Exception:  # noqa: BLE001
        return standard


def ruhezeit(stunde: int | None = None) -> bool:
    stunde = time.localtime().tm_hour if stunde is None else stunde
    return not (_einstellung("von", 8) <= stunde < _einstellung("bis", 21))


def _senden(text: str) -> bool:
    if _melder is None or _loop_holen is None:
        return False
    loop = _loop_holen()
    if loop is None or not loop.is_running():
        return False
    try:
        asyncio.run_coroutine_threadsafe(_melder(text), loop)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Hinweis liess sich nicht senden.")
        return False


def melden(text: str) -> None:
    """Sagt Marc etwas - sofort oder, nachts, am Morgen."""

    text = " ".join(str(text or "").split())
    if not text:
        return
    with _lock:
        if ruhezeit() or not _senden(text):
            if text not in _warteschlange:
                _warteschlange.append(text)
                del _warteschlange[:-10]
            logger.info("Hinweis vorgemerkt: %s", text[:120])
            return
    logger.info("Hinweis gesagt: %s", text[:120])


def offene_senden() -> int:
    """Wartende Hinweise sagen, sobald es geht. Gibt die Zahl zurueck."""

    with _lock:
        if not _warteschlange or ruhezeit():
            return 0
        gesendet = 0
        while _warteschlange:
            if not _senden(_warteschlange[0]):
                break
            _warteschlange.pop(0)
            gesendet += 1
        return gesendet
