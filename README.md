# Contrôle des PAMI

    PAMI (ESP32) <--UDP--> service Python sur le Pi <--WebSocket--> écran du Pi, Mac, téléphone

Fonctionne avec le firmware actuel des PAMI, sans rien retéléverser.

| Fichier | Rôle |
|---|---|
| `eurobot/robots.py` | Découverte des robots, état, commandes confirmées |
| `eurobot/serveur.py` | Page web et WebSocket |
| `eurobot/web/index.html` | L'interface |
| `simulateur.py` | Faux PAMI pour tester sans matériel |
| `tests/` | Tests automatiques |
| `deploy/` | Installation sur le Pi |

## Essayer sur le Mac, sans robot

    cd eurobot-app
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m eurobot

Dans un deuxième terminal, même dossier :

    .venv/bin/python simulateur.py --robots 4 --panne 2

Puis ouvrir http://localhost:8000

## Installer sur le Pi

1. Mac connecté à `EUROBOT-NET`, depuis le dossier qui contient `eurobot-app.zip` :

       scp eurobot-app.zip robotecam@192.168.4.1:~/

2. Donner internet au Pi (seulement pour la première installation). Le Pi n'a
   qu'une carte Wi-Fi, donc soit un câble Ethernet, soit on quitte `EUROBOT-NET`
   quelques minutes. À faire sur l'écran du Pi, car le SSH va se couper :

       nmcli connection show --active        # noter le nom du hotspot
       sudo nmcli device wifi connect "WIFI_DU_TELEPHONE" password "MOT_DE_PASSE"

3. Sur le Pi :

       cd ~ && unzip -o eurobot-app.zip
       cd eurobot-app && bash deploy/installer.sh

4. Remettre le réseau des robots, avec le nom noté à l'étape 2 :

       sudo nmcli connection up "NOM_DU_HOTSPOT"

5. `sudo reboot` : l'interface s'ouvre toute seule.

## Au quotidien

    sudo systemctl restart eurobot     # après une modification
    journalctl -u eurobot -f           # voir ce qui se passe
    python3 -m unittest discover tests # vérifier que rien n'est cassé

Une seule application à la fois peut écouter les robots (port UDP 4211) :
ne pas relancer `dashboard_pami.py` en parallèle.

Toute personne connectée à `EUROBOT-NET` peut ouvrir l'interface et lancer
les robots : change le mot de passe du Wi-Fi avant la compétition.
