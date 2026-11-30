/*
 * Dateien im Chat anhaengen (23.11.2026).
 *
 * Bueroklammer neben dem Eingabefeld oder Datei aufs Chatfenster ziehen. Die
 * Datei geht an das Backend (/anhang/hochladen) und liegt danach in
 * Dokumente/Synapse-Anhaenge. Ins Eingabefeld kommt "[Anhang: name]" - dahinter
 * schreibt Marc, was Synapse damit tun soll ("fass zusammen", "korrigier ...").
 */
(function () {
  "use strict";

  var HOECHSTENS = 40 * 1024 * 1024;

  async function basis() {
    try {
      if (window.aiOrb && typeof window.aiOrb.getBackendUrl === "function") {
        var url = await window.aiOrb.getBackendUrl();
        if (url) return String(url).replace(/\/$/, "");
      }
    } catch (e) { /* Browser: gleiche Adresse */ }
    return "";
  }

  function alsBase64(datei) {
    return new Promise(function (ok, fehler) {
      var leser = new FileReader();
      leser.onload = function () { ok(String(leser.result || "")); };
      leser.onerror = function () { fehler(leser.error); };
      leser.readAsDataURL(datei);
    });
  }

  function meldung(text, art) {
    var liste = document.getElementById("chat-messages");
    if (!liste) return null;
    var el = document.createElement("div");
    el.className = "chat-message chat-message--" + (art || "orb");
    el.textContent = text;
    liste.appendChild(el);
    liste.scrollTop = liste.scrollHeight;
    return el;
  }

  async function hochladen(datei) {
    var eingabe = document.getElementById("chat-input");
    if (!datei) return;
    if (datei.size > HOECHSTENS) {
      meldung("Die Datei «" + datei.name + "» ist grösser als 40 MB.", "orb");
      return;
    }
    var hinweis = meldung("📎 " + datei.name + " wird hochgeladen …", "pending");
    try {
      var daten = await alsBase64(datei);
      var antwort = await fetch((await basis()) + "/anhang/hochladen", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: datei.name, daten: daten }),
      });
      var ergebnis = antwort.ok ? await antwort.json() : null;
      if (!ergebnis || !ergebnis.ok) {
        throw new Error((ergebnis && ergebnis.fehler) || ("HTTP " + antwort.status));
      }
      if (hinweis) {
        hinweis.className = "chat-message chat-message--user";
        hinweis.textContent = "📎 " + ergebnis.name + " angehängt";
      }
      if (eingabe) {
        var marke = "[Anhang: " + ergebnis.name + "] ";
        eingabe.value = marke + eingabe.value.replace(/\[Anhang: [^\]]*\]\s*/g, "");
        eingabe.placeholder = "Was soll Synapse damit tun?";
        eingabe.focus();
        eingabe.setSelectionRange(eingabe.value.length, eingabe.value.length);
      }
    } catch (fehler) {
      if (hinweis) {
        hinweis.className = "chat-message chat-message--orb";
        hinweis.textContent = "Hochladen ging nicht: " + (fehler && fehler.message ? fehler.message : fehler);
      }
    }
  }

  function einrichten() {
    var form = document.getElementById("chat-form");
    var panel = document.getElementById("chat-panel");
    if (!form || document.getElementById("chat-anhang")) return;

    var waehler = document.createElement("input");
    waehler.type = "file";
    waehler.id = "chat-anhang-datei";
    waehler.hidden = true;
    waehler.multiple = true;

    var knopf = document.createElement("button");
    knopf.type = "button";
    knopf.id = "chat-anhang";
    knopf.title = "Datei anhängen (oder aufs Chatfenster ziehen)";
    knopf.setAttribute("aria-label", "Datei anhängen");
    knopf.textContent = "📎";
    knopf.addEventListener("click", function () { waehler.click(); });
    waehler.addEventListener("change", async function () {
      var dateien = Array.prototype.slice.call(waehler.files || []);
      for (var i = 0; i < dateien.length; i++) await hochladen(dateien[i]);
      waehler.value = "";
    });

    form.insertBefore(knopf, form.firstChild);
    form.appendChild(waehler);
    form.style.gridTemplateColumns = "38px 1fr 38px";

    var ziel = panel || form;
    ziel.addEventListener("dragover", function (e) {
      if (e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], "Files") >= 0) {
        e.preventDefault();
        ziel.classList.add("chat-panel--ziehen");
      }
    });
    ziel.addEventListener("dragleave", function () { ziel.classList.remove("chat-panel--ziehen"); });
    ziel.addEventListener("drop", async function (e) {
      if (!e.dataTransfer || !e.dataTransfer.files || !e.dataTransfer.files.length) return;
      e.preventDefault();
      ziel.classList.remove("chat-panel--ziehen");
      var dateien = Array.prototype.slice.call(e.dataTransfer.files);
      for (var i = 0; i < dateien.length; i++) await hochladen(dateien[i]);
    });
    // Ein Bild aus der Zwischenablage einfuegen (Strg+V im Eingabefeld)
    var eingabe = document.getElementById("chat-input");
    if (eingabe) {
      eingabe.addEventListener("paste", async function (e) {
        var teile = (e.clipboardData && e.clipboardData.files) ? e.clipboardData.files : [];
        if (!teile.length) return;
        e.preventDefault();
        for (var i = 0; i < teile.length; i++) {
          var d = teile[i];
          if (!d.name || d.name === "image.png") {
            d = new File([d], "Bild " + new Date().toLocaleString("de-CH").replace(/[:/,]/g, "-") + ".png",
                         { type: d.type || "image/png" });
          }
          await hochladen(d);
        }
      });
    }
  }

  var stil = document.createElement("style");
  stil.textContent =
    "#chat-anhang{border:1px solid rgba(76,201,255,.58);border-radius:10px;color:#fff;background:rgba(9,34,63,.9);cursor:pointer;font-size:16px}" +
    "#chat-anhang:hover{background:#126ca8}" +
    ".chat-panel--ziehen{outline:2px dashed #55ddff;outline-offset:-6px}";
  document.head.appendChild(stil);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", einrichten);
  } else {
    einrichten();
  }
})();
