#!/usr/bin/env bash
# =============================================================================
#  Synapse-Server auf Oracle Cloud "Always Free" einrichten (23.11.2026)
#  Ubuntu 24.04, Ampere A1 (ARM), 4 OCPU / 24 GB.  Einmal ausfuehren:
#     bash oracle-synapse-einrichten.sh
#  Danach laeuft Ollama rund um die Uhr - erreichbar NUR ueber Tailscale.
# =============================================================================
set -euo pipefail
echo "== 1/6 System aktualisieren =="
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y curl iptables-persistent

echo "== 2/6 Auslagerungsspeicher (4 GB) gegen Engpaesse =="
if ! swapon --show | grep -q /swapfile; then
  sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "== 3/6 Tailscale (privates Netz zu deinem PC und Handy) =="
curl -fsSL https://tailscale.com/install.sh | sh
echo ">>> Gleich erscheint ein Anmeldelink. Oeffne ihn und melde dich mit DEINEM Tailscale-Konto an."
sudo tailscale up --hostname=synapse-cloud --ssh

echo "== 4/6 Ollama installieren =="
curl -fsSL https://ollama.com/install.sh | sh
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf >/dev/null <<'EOF'
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
Environment="OLLAMA_KEEP_ALIVE=24h"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_NUM_THREADS=4"
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now ollama
sudo systemctl restart ollama

echo "== 5/6 Firewall: Ollama NUR ueber Tailscale erreichbar =="
sudo iptables -C INPUT -p tcp --dport 11434 ! -i tailscale0 -j DROP 2>/dev/null \
  || sudo iptables -I INPUT -p tcp --dport 11434 ! -i tailscale0 -j DROP
sudo iptables -C INPUT -i tailscale0 -p tcp --dport 11434 -j ACCEPT 2>/dev/null \
  || sudo iptables -I INPUT -i tailscale0 -p tcp --dport 11434 -j ACCEPT
sudo netfilter-persistent save

echo "== 6/6 Reservemodell laden (bis dein eigenes Synapse-Modell hochgeladen ist) =="
ollama pull qwen3:8b || true
mkdir -p ~/synapse

echo
echo "FERTIG. Server-Name im Tailscale-Netz: synapse-cloud"
echo "Test vom PC aus (im Browser):  http://synapse-cloud:11434   -> 'Ollama is running'"
echo "Dein eigenes Modell: auf dem PC ORACLE-MODELL-HOCHLADEN.bat doppelklicken."
