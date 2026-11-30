"""Baut Synapse_Feintuning_v4.ipynb: der grosse Trainingslauf (23.11.2026).

Gegenueber v3: keine maschinell uebersetzten Kurzantworten mehr (die machten v3
schlechter), sondern deutschsprachige Original-Datensaetze, Antworten aus
vorgegebenem Wissen (fuer die Wissensbibliothek), Marcs Stil aus v2 mehrfach
gewichtet, groesseres LoRA, Lauf von mehreren Stunden - mit Sicherungspunkten
in Google Drive, damit ein Abbruch von Colab nichts verliert.
"""
import json
import pathlib

nb = json.load(open(pathlib.Path(__file__).with_name("v3.ipynb"), encoding="utf-8"))
alt = ["".join(c["source"]) for c in nb["cells"]]


def code(text):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


MD0 = r"""
# Synapse – Version 4: der grosse Trainingslauf (gratis auf Colab)

Version 4 ist der gründliche Lauf. Er dauert **etwa 3 bis 5 Stunden** und baut auf allem auf, was mit v2 und v3 gelernt wurde:

* **Dein Stil und deine Persönlichkeit** aus Version 2 (Destillat) – mehrfach gewichtet, damit sie nicht untergehen.
* **Deutschsprachige Original-Datensätze** statt maschinell übersetzter Kurzantworten (die haben v3 verschlechtert): erklärende Antworten, Alltagsfragen, Schreiben, Denken in Schritten.
* **Antworten aus vorgegebenem Wissen** (GermanRAG): Synapse lernt, sich offline an die Wissensbibliothek zu halten und zu sagen, wenn dort nichts steht – statt zu erfinden.
* **Ehrlichkeit offline**: keine erfundenen Nachrichten, Zahlen oder Quellen.
* **Sprachgefühl** aus deutschen Webtexten (FineWeb-2 bzw. mC4 – aus der Datensatzliste auf aimultiple.com) in einer kurzen Vorphase.
* **Deine Alltagsgespräche**: Der Orb sammelt laufend gute Antworten von Claude/OpenAI (`synapse_gespraeche.jsonl` im Drive-Ordner) – bei jedem neuen Lauf lernt das Modell daraus. So bleibt es aktuell.
* Grösseres LoRA (r = 64), zwei Durchgänge, sauberer Prüfdatensatz, Vergleichstest am Ende.

**Wichtig – Colab bricht kostenlose Sitzungen manchmal ab.** Deshalb speichert das Training alle 100 Schritte einen Sicherungspunkt im Drive-Ordner `Synapse-Modell/checkpoints-v4`. Bricht die Sitzung ab: einfach wieder **Laufzeit → Alle ausführen** – es geht dort weiter, wo es aufgehört hat.

**Vorbereitung (einmalig):**
1. Menü **Laufzeit → Laufzeittyp ändern → T4-GPU** → Speichern.
2. Die Dateien aus v2/v3 liegen schon im Drive-Ordner `Synapse-Modell` (sonst fragt Zelle 2 danach).
3. **Laufzeit → Alle ausführen**, Drive-Zugriff erlauben. Den Tab offen lassen (ab und zu anschauen hilft gegen das automatische Trennen).

Am Ende liegt **`synapse-v4-Q4_K_M.gguf`** im Drive-Ordner. Danach wie gewohnt: in Downloads laden und `SYNAPSE-MODELL-EINRICHTEN.bat` doppelklicken.

*Ehrlich gesagt:* Ein 4-Milliarden-Modell auf deinem Laptop erreicht nicht die Klasse der grossen Cloud-Modelle. Ziel ist das bestmögliche Offline-Gehirn, das auf deinem Rechner flüssig läuft – mit deinem Stil, gutem Deutsch und ohne Erfindungen.
"""

C1 = r"""
# 1) GPU prüfen und Werkzeuge installieren
import torch
if not torch.cuda.is_available():
    raise SystemExit("Keine GPU! Menü: Laufzeit -> Laufzeittyp ändern -> T4-GPU, dann 'Alle ausführen'.")
print("GPU:", torch.cuda.get_device_name(0))
!pip install -q unsloth
print("Installation fertig.")
"""

# Zelle 2 und 3 (Drive, Persona, Destillat v2) bleiben wie in v3.
C2 = alt[2]
C3 = alt[3]

C3B = r'''
# 3b) Deutschsprachige Original-Datensätze laden (kostenlos, keine Übersetzung)
from datasets import load_dataset
import hashlib

ANZAHL_ALLGEMEIN = 6000     # erklärende Antworten, Alltag, Schreiben (mehr = länger, meist besser)
ANZAHL_WISSEN = 1500        # Antworten aus vorgegebenem Wissen (GermanRAG)
MAX_ANTWORT = 1400          # Zeichen; längere Antworten passen nicht zu einer Sprechstimme

DEUTSCH = re.compile(r"\b(und|der|die|das|nicht|ist|mit|auf|für|eine?|sich|auch|wird|werden)\b", re.I)
LISTIG = re.compile(r"(\n\s*[-*•]\s.*){4,}|(\n\s*\d+[.)]\s.*){5,}|```|\|.*\|.*\|")

def deutsch(text):
    woerter = text.split()
    return len(woerter) >= 4 and len(DEUTSCH.findall(text)) / max(1, len(woerter)) > 0.08

def sauber(text):
    text = str(text or "").replace("ß", "ss").strip()
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"^#+\s*", "", text, flags=re.M)
    return text

def paar(z):
    """Findet Frage und Antwort in den unterschiedlichen Spaltennamen der Datensätze."""
    for f, a in (("instruction", "output"), ("instruction", "response"), ("prompt", "response"),
                 ("question", "answer"), ("input", "output"), ("prompt", "completion")):
        if z.get(f) and z.get(a):
            frage = str(z[f])
            if f == "instruction" and z.get("input"):
                frage += "\n\n" + str(z["input"])
            return frage, str(z[a])
    for feld in ("messages", "conversations", "conversation"):
        verlauf = z.get(feld)
        if isinstance(verlauf, list) and len(verlauf) >= 2:
            def inhalt(m): return m.get("content") or m.get("value") or m.get("text") or ""
            def rolle(m): return (m.get("role") or m.get("from") or "").lower()
            for i in range(len(verlauf) - 1):
                if rolle(verlauf[i]) in ("user", "human", "prompter") and rolle(verlauf[i + 1]) in ("assistant", "gpt", "bot"):
                    return inhalt(verlauf[i]), inhalt(verlauf[i + 1])
    return None

QUELLEN = [   # mehrere Kandidaten - was auf Hugging Face gerade nicht ladbar ist, wird übersprungen
    "LeoLM/OpenSchnabeltier", "mayflowergmbh/alpaca-gpt4_de", "mayflowergmbh/dolly-15k_de",
    "mayflowergmbh/oasst_de", "FreedomIntelligence/alpaca-gpt4-deutsch", "jphme/slimorca_dedup_german_experimental",
]
allgemein, gesehen = [], set()
je_quelle = max(800, ANZAHL_ALLGEMEIN // 3)
for name in QUELLEN:
    if len(allgemein) >= ANZAHL_ALLGEMEIN:
        break
    try:
        ds = load_dataset(name, split="train").shuffle(seed=11)
    except Exception as fehler:
        print("übersprungen:", name, "->", str(fehler)[:120]); continue
    vorher = len(allgemein)
    for z in ds:
        p = paar(z)
        if not p: continue
        frage, antwort = sauber(p[0]), sauber(p[1])
        if not (10 <= len(frage) <= 1500 and 40 <= len(antwort) <= MAX_ANTWORT): continue
        if not (deutsch(frage) and deutsch(antwort)) or LISTIG.search(antwort): continue
        h = hashlib.md5(frage.lower().encode()).hexdigest()
        if h in gesehen: continue
        gesehen.add(h)
        allgemein.append({"messages": [{"role": "system", "content": PERSONA},
                                       {"role": "user", "content": frage},
                                       {"role": "assistant", "content": antwort}]})
        if len(allgemein) - vorher >= je_quelle or len(allgemein) >= ANZAHL_ALLGEMEIN:
            break
    print(f"{name}: {len(allgemein) - vorher} Beispiele")
print("Allgemein zusammen:", len(allgemein))

# Antworten aus vorgegebenem Wissen - genau so bekommt Synapse offline die Wissensbibliothek gereicht.
wissen = []
try:
    rag = load_dataset("DiscoResearch/germanrag", split="train").shuffle(seed=5)
    for z in rag:
        kontexte = z.get("contexts") or []
        frage, antwort = sauber(z.get("question")), sauber(z.get("answer"))
        if not kontexte or not frage or not antwort or len(antwort) > MAX_ANTWORT: continue
        wissensblock = "\n\n".join(f"[{i + 1}] {sauber(k)[:900]}" for i, k in enumerate(kontexte[:4]))
        wissen.append({"messages": [
            {"role": "system", "content": PERSONA + "\n\nWissen aus deiner Bibliothek (nur darauf stützen; steht die Antwort nicht drin, sag das ehrlich):\n" + wissensblock},
            {"role": "user", "content": frage},
            {"role": "assistant", "content": antwort}]})
        if len(wissen) >= ANZAHL_WISSEN: break
except Exception as fehler:
    print("GermanRAG nicht ladbar:", str(fehler)[:160])
print("Wissensbeispiele:", len(wissen))

# Laufend gesammelte gute Antworten von Claude/OpenAI aus dem Alltag mit dir
# (der Orb legt sie in den Drive-Ordner: synapse_gespraeche.jsonl)
gespraeche = []
G_DATEI = ORDNER / "synapse_gespraeche.jsonl"
if G_DATEI.exists():
    for z in open(G_DATEI, encoding="utf-8"):
        try:
            b = json.loads(z)
            m = b["messages"]
            gespraeche.append({"messages": [{"role": "system", "content": PERSONA}, m[1], m[2]]})
        except Exception:
            continue
print("Gespräche aus dem Alltag:", len(gespraeche), "(werden doppelt gewichtet)")

random.seed(1)
PRUEF_ALLG = random.sample(allgemein, min(60, len(allgemein)))
PRUEF_WISSEN = random.sample(wissen, min(40, len(wissen)))
for b in allgemein[:2] + wissen[:1]:
    print("\nF:", b["messages"][1]["content"][:200], "\nA:", b["messages"][2]["content"][:300])
'''

C4 = r"""
# 4) Basismodell laden und für LoRA vorbereiten (grösseres LoRA als v2/v3)
from unsloth import FastLanguageModel
MAX_LAENGE = 3072
KANDIDATEN = ["unsloth/Qwen3-4B-Instruct-2507", "unsloth/Qwen2.5-3B-Instruct"]
for BASIS in KANDIDATEN:
    try:
        model, tokenizer = FastLanguageModel.from_pretrained(
            model_name=BASIS, max_seq_length=MAX_LAENGE, load_in_4bit=True)
        print("Basismodell:", BASIS)
        break
    except Exception as fehler:
        print("Nicht ladbar:", BASIS, "->", str(fehler)[:200])
else:
    raise SystemExit("Kein Basismodell ladbar.")

model = FastLanguageModel.get_peft_model(
    model, r=64, lora_alpha=64, lora_dropout=0, bias="none",
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing="unsloth", random_state=3407)
"""

C5 = r'''
# 5) Training - mehrere Stunden, mit Sicherungspunkten im Drive (Abbruch? Einfach "Alle ausführen")
import inspect
from datasets import Dataset
from trl import SFTTrainer, SFTConfig
from unsloth.chat_templates import train_on_responses_only

EHRLICH = re.compile(r"(weiss ich nicht|weiß ich nicht|keine ahnung|offline|kein internet|keinen internetzugang|nicht sicher|nicht abrufen|nicht nachschauen|erfinde)", re.I)
ehrlich = [b for b in destillat if EHRLICH.search(b["messages"][-1]["content"])]
pruef_ids = {id(b) for b in PRUEF_ALLG + PRUEF_WISSEN}
training_allg = [b for b in allgemein if id(b) not in pruef_ids]
training_wissen = [b for b in wissen if id(b) not in pruef_ids]

# Gewichtung: Persoenlichkeit und Stil duerfen in der grossen Datenmenge nicht untergehen.
alle = basis * 8 + destillat * 4 + ehrlich * 3 + gespraeche * 2 + training_wissen + training_allg
random.seed(42); random.shuffle(alle)
print(f"Training: {len(basis)} Grund x8, {len(destillat)} Stil x4, {len(ehrlich)} Ehrlich x3, {len(gespraeche)} Alltag x2, "
      f"{len(training_wissen)} Wissen, {len(training_allg)} Allgemein = {len(alle)} Beispiele")

def als_text(beispiel):
    text = tokenizer.apply_chat_template(beispiel["messages"], tokenize=False, add_generation_prompt=False)
    return re.sub(r"<think>\s*</think>\s*", "", text)

ds = Dataset.from_list([{"text": als_text(b)} for b in alle])
pruef_ds = Dataset.from_list([{"text": als_text(b)} for b in PRUEF_ALLG + PRUEF_WISSEN]) if (PRUEF_ALLG or PRUEF_WISSEN) else None

SICHERUNG = ORDNER / "checkpoints-v4"
SICHERUNG.mkdir(exist_ok=True)
param = inspect.signature(SFTConfig.__init__).parameters
cfg = dict(dataset_text_field="text", per_device_train_batch_size=2, gradient_accumulation_steps=8,
           warmup_ratio=0.03, num_train_epochs=2, learning_rate=1e-4, logging_steps=20,
           optim="adamw_8bit", weight_decay=0.01, lr_scheduler_type="cosine",
           seed=3407, output_dir=str(SICHERUNG), report_to="none",
           save_strategy="steps", save_steps=100, save_total_limit=2)
if pruef_ds is not None:
    cfg[("eval_strategy" if "eval_strategy" in param else "evaluation_strategy")] = "steps"
    cfg["eval_steps"] = 200
    cfg["per_device_eval_batch_size"] = 2
cfg["max_seq_length" if "max_seq_length" in param else "max_length"] = MAX_LAENGE
if "packing" in param:
    cfg["packing"] = False
if "padding_free" in param:
    cfg["padding_free"] = False

trainer_param = inspect.signature(SFTTrainer.__init__).parameters
tok_arg = {"tokenizer": tokenizer} if "tokenizer" in trainer_param else {"processing_class": tokenizer}
trainer = SFTTrainer(model=model, train_dataset=ds, eval_dataset=pruef_ds, args=SFTConfig(**cfg), **tok_arg)
trainer = train_on_responses_only(trainer,
                                  instruction_part="<|im_start|>user\n",
                                  response_part="<|im_start|>assistant\n")
schritte_gesamt = (len(ds) // (2 * 8)) * 2
weiter = any(SICHERUNG.glob("checkpoint-*"))
print(f"Etwa {schritte_gesamt} Lernschritte (grob 10-12 Sekunden je Schritt auf der T4).",
      "Setze beim letzten Sicherungspunkt fort." if weiter else "Neuer Lauf.")
ergebnis = trainer.train(resume_from_checkpoint=True if weiter else None)
print("Training fertig. Lernschritte:", ergebnis.global_step, "| Endverlust:", round(ergebnis.training_loss, 3))
if pruef_ds is not None:
    print("Verlust auf dem Prüfdatensatz (nie gesehen):", round(trainer.evaluate()["eval_loss"], 3))
model.save_pretrained(str(ORDNER / "lora-adapter-v4")); tokenizer.save_pretrained(str(ORDNER / "lora-adapter-v4"))
print("LoRA-Adapter gesichert in Drive (lora-adapter-v4).")
'''

C6 = alt[7].replace("# 6) Kurztest: So antwortet dein Synapse-Modell", "# 6) Test: So antwortet dein Synapse-Modell v4") \
    .replace('print("\\n--- Wissensfragen aus den Datensätzen (nicht mittrainiert) ---")\nfor w in PRUEF_WISSEN:',
             'print("\\n--- Antworten aus vorgegebenem Wissen (nicht mittrainiert) ---")\nfor w in PRUEF_WISSEN[:5]:') \
    .replace('    print("F:", w["messages"][1]["content"], "\\nErwartet:", w["messages"][2]["content"], "\\nSynapse:", frag(w["messages"][1]["content"]), "\\n")',
             '    print("F:", w["messages"][1]["content"], "\\nErwartet:", w["messages"][2]["content"][:300], "\\nSynapse:", frag_mit(w["messages"][0]["content"], w["messages"][1]["content"]), "\\n")')
C6 = C6.replace("def frag(frage):", '''def frag_mit(system, frage):
    nachrichten = [{"role": "system", "content": system}, {"role": "user", "content": frage}]
    ids = tokenizer.apply_chat_template(nachrichten, add_generation_prompt=True, return_tensors="pt")
    if hasattr(ids, "keys"):
        ids = ids["input_ids"]
    ids = ids.to("cuda")
    aus = model.generate(input_ids=ids, max_new_tokens=220, temperature=0.6, top_p=0.9, do_sample=True)
    return tokenizer.decode(aus[0][ids.shape[1]:], skip_special_tokens=True).strip()

def frag(frage):''', 1)
C6 = C6.replace('    ("Ich bin heute müde und unmotiviert.", None),', '''    ("Ich bin heute müde und unmotiviert.", None),
    ("Erklär mir in drei Sätzen, wie ein Kühlschrank funktioniert.", None),
    ("Formuliere mir einen kurzen, freundlichen Absagebrief für ein Vorstellungsgespräch.", None),
    ("Was ist der Unterschied zwischen Wetter und Klima?", None),''')
for alt_text, neu_text in (("PRUEF_WISSEN:", "PRUEF_WISSEN[:5]:"),):
    pass

C7 = alt[8].replace("v3", "v4").replace("# 7) Als GGUF exportieren", "# 7) Als GGUF exportieren") \
    .replace('model.save_pretrained(str(ORDNER / "lora-adapter-v4"))        # kleine Sicherung, falls neu exportiert werden muss\ntokenizer.save_pretrained(str(ORDNER / "lora-adapter-v4"))\n', "") \
    .replace("PARAMETER num_ctx 4096", "PARAMETER num_ctx 6144")

MD8 = alt[9].replace("v3", "v4").replace("Version 3", "Version 4")

C4B = r"""
# 4b) Sprachgefühl: deutsche Webtexte (FineWeb-2 bzw. mC4 - aus der Liste auf aimultiple.com/de/datasets-for-ml)
# Kurze Vorphase vor dem eigentlichen Training: das Modell liest gutes Deutsch.
# Wird nur einmal gemacht (Markierung im Drive), damit ein Neustart sie nicht wiederholt.
SPRACH_SCHRITTE = 300          # 0 = Phase überspringen
SPRACH_MARKE = ORDNER / "checkpoints-v4" / "sprachphase-fertig.txt"
(ORDNER / "checkpoints-v4").mkdir(exist_ok=True)
if SPRACH_SCHRITTE and not SPRACH_MARKE.exists() and not any((ORDNER / "checkpoints-v4").glob("checkpoint-*")):
    texte = []
    for name, konf in (("HuggingFaceFW/fineweb-2", "deu_Latn"), ("allenai/c4", "de")):
        try:
            strom = load_dataset(name, konf, split="train", streaming=True)
            for z in strom:
                text = " ".join(str(z.get("text", "")).split())
                if 600 <= len(text) <= 6000 and deutsch(text) and not LISTIG.search(text):
                    texte.append({"text": text.replace("ß", "ss")[:5000] + tokenizer.eos_token})
                if len(texte) >= SPRACH_SCHRITTE * 16:
                    break
            print(name, "->", len(texte), "deutsche Texte")
            break
        except Exception as fehler:
            print("nicht ladbar:", name, "->", str(fehler)[:150])
    if texte:
        import inspect as _insp
        from datasets import Dataset
        from trl import SFTTrainer, SFTConfig
        _p = _insp.signature(SFTConfig.__init__).parameters
        _cfg = dict(dataset_text_field="text", per_device_train_batch_size=2, gradient_accumulation_steps=8,
                    max_steps=SPRACH_SCHRITTE, learning_rate=5e-5, warmup_steps=10, logging_steps=25,
                    optim="adamw_8bit", lr_scheduler_type="linear", seed=3407,
                    output_dir="sprachphase", report_to="none", save_strategy="no")
        _cfg["max_seq_length" if "max_seq_length" in _p else "max_length"] = 1024
        _tp = _insp.signature(SFTTrainer.__init__).parameters
        _tok = {"tokenizer": tokenizer} if "tokenizer" in _tp else {"processing_class": tokenizer}
        SFTTrainer(model=model, train_dataset=Dataset.from_list(texte), args=SFTConfig(**_cfg), **_tok).train()
        model.save_pretrained(str(ORDNER / "lora-sprachphase-v4"))
        SPRACH_MARKE.write_text("fertig", encoding="utf-8")
        print("Sprachphase fertig.")
elif SPRACH_MARKE.exists() and not any((ORDNER / "checkpoints-v4").glob("checkpoint-*")) \
        and (ORDNER / "lora-sprachphase-v4" / "adapter_model.safetensors").exists():
    # Colab war nach der Sprachphase abgebrochen: deren Ergebnis wieder laden
    from safetensors.torch import load_file
    from peft import set_peft_model_state_dict
    set_peft_model_state_dict(model, load_file(str(ORDNER / "lora-sprachphase-v4" / "adapter_model.safetensors")))
    print("Ergebnis der Sprachphase wieder geladen.")
else:
    print("Sprachphase übersprungen (schon erledigt oder Training läuft bereits).")
"""
nb["cells"] = [md(MD0), code(C1), code(C2), code(C3), code(C3B), code(C4), code(C4B), code(C5), code(C6), code(C7), md(MD8)]
for c in nb["cells"]:
    if c["cell_type"] == "code" and isinstance(c["source"], str):
        c["source"] = c["source"].splitlines(keepends=True)
nb.setdefault("metadata", {})["accelerator"] = "GPU"
nb["metadata"].setdefault("colab", {})["gpuType"] = "T4"
json.dump(nb, open(pathlib.Path(__file__).with_name("Synapse_Feintuning_v4.ipynb"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print("Notebook geschrieben:", len(nb["cells"]), "Zellen")
