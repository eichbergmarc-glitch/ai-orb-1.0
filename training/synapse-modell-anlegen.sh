#!/usr/bin/env bash
# Legt das hochgeladene Synapse-Modell in Ollama an (wird von ORACLE-MODELL-HOCHLADEN.bat aufgerufen).
set -euo pipefail
cd ~/synapse
DATEI=$(ls -t synapse-v*-Q4_K_M.gguf synapse-Q4_K_M.gguf 2>/dev/null | head -1)
[ -n "$DATEI" ] || { echo "Keine GGUF-Datei in ~/synapse"; exit 1; }
BAUPLAN=$(ls -t Modelfile-v* 2>/dev/null | head -1)
[ -n "$BAUPLAN" ] || { echo "Kein Modelfile in ~/synapse"; exit 1; }
sed "s#^FROM .*#FROM ./$DATEI#" "$BAUPLAN" > Modelfile-synapse
ollama create synapse -f Modelfile-synapse
echo "Modell 'synapse' angelegt aus $DATEI. Kurztest:"
ollama run synapse "Wer bist du? Antworte in einem Satz."
