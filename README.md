# Alfred

Console vocale d'Alfred. La même page (`index.html`) sert partout :

- **iPhone et web** : ouvre la page GitHub Pages dans Safari, puis Partager > Sur l'écran d'accueil. La voix, les scènes, la 3D, les petits outils et la caméra marchent ; les actions sur le Mac non.
- **Mac** : copier `index.html` sous le nom `~/Alfred/interface/alfred.html`, avec `mac/serveur.py` et `mac/bureau.py` à côté, puis lancer `~/Alfred/app/build.sh` (sources dans `mac/app/`). Le serveur local n'écoute que sur 127.0.0.1 et donne à la page les outils du Mac.

L'intro : dis « launch the intro », bouton « see all » puis « The intro », ou `#intro` à la fin de l'adresse. Ses données sont inventées, sauf les marchés (vrais cours, Mac seulement).

La musique de l'intro reste sur le Mac : `interface/musique/intro.json` (`{"spotify": "spotify:track:…", "position": secondes}`) ou un fichier `interface/musique/intro.m4a`. Elle ne va jamais dans ce dépôt public.

Alfred n'envoie jamais un mail ou un message : il l'écrit, tu appuies sur Envoyer.

Tests : `python3 -m unittest discover -s mac/tests`

## Connexion signée

La page ne contient pas l'identifiant de l'agent. Elle demande un laissez-passer à `/api/session` sur le Mac, qui l'obtient d'ElevenLabs avec la clé gardée dans `~/.alfred/elevenlabs.key`. Un iPhone doit être appairé une fois : écrire « pair » à Alfred sur le Mac, puis scanner le code. Sans appairage, la page publique ne peut pas parler à Alfred.
