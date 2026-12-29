#!/bin/bash
# Ouvre l'interface sur l'écran du Pi, dès que le service répond.
until curl -fs http://localhost:8000/api/etat >/dev/null; do sleep 1; done
NAV=$(command -v chromium || command -v chromium-browser)
exec "$NAV" --app=http://localhost:8000 --start-maximized --noerrdialogs \
  --disable-session-crashed-bubble --password-store=basic --user-data-dir="$HOME/.eurobot-ecran"
