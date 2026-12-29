#!/bin/bash
# À lancer une seule fois sur le Pi, sans sudo :  bash deploy/installer.sh
set -e
DOSSIER="$(cd "$(dirname "$0")/.." && pwd)"
[ "$(id -u)" = 0 ] && { echo "Lance ce script sans sudo."; exit 1; }

if ! python3 -c "import fastapi, uvicorn, websockets" 2>/dev/null; then
  echo "== Installation des paquets (internet nécessaire)"
  if ! { sudo apt-get update && sudo apt-get install -y python3-fastapi python3-uvicorn python3-websockets curl; }; then
    echo "Échec : le Pi a-t-il internet ? Voir « Donner internet au Pi » dans README.md."; exit 1
  fi
fi

echo "== Service eurobot (démarre avec le Pi, redémarre en cas de plantage)"
sudo tee /etc/systemd/system/eurobot.service >/dev/null <<UNIT
[Unit]
Description=Eurobot - contrôle des PAMI
After=network.target

[Service]
User=$USER
WorkingDirectory=$DOSSIER
ExecStart=/usr/bin/python3 -m eurobot
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
UNIT

echo "== Arrêt des anciennes interfaces"
for f in dashboard_pami robot_controle robot_controle_duo interface_sequences; do pkill -f "$f.py" || true; done
ANCIEN="$HOME/.config/autostart/robot.desktop"
if [ -f "$ANCIEN" ]; then
  mv "$ANCIEN" "$HOME/robot.desktop.ancien"
  echo "   Ancien lancement automatique déplacé dans ~/robot.desktop.ancien"
fi

echo "== Ouverture de l'écran au démarrage"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/eurobot.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Eurobot
Exec=bash "$DOSSIER/deploy/ecran.sh"
DESK

sudo systemctl daemon-reload
sudo systemctl enable eurobot
sudo systemctl restart eurobot
sleep 3
if curl -fs http://localhost:8000/api/etat >/dev/null; then
  echo "OK : http://localhost:8000 sur le Pi, http://192.168.4.1:8000 depuis EUROBOT-NET"
else
  echo "Le service ne répond pas. Détails :  journalctl -u eurobot -n 30"; exit 1
fi
