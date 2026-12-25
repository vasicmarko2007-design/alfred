# Alfred

Console vocale d'Alfred. La même page (`index.html`) sert partout :

- **iPhone et web** : ouvre la page GitHub Pages dans Safari, puis Partager > Sur l'écran d'accueil. La voix, les scènes, la 3D, les petits outils et la caméra marchent ; les actions sur le Mac non.
- **Mac** : copier `index.html` sous le nom `~/Alfred/interface/alfred.html`, avec `mac/serveur.py` et `mac/bureau.py` à côté, puis lancer `~/Alfred/app/build.sh` (sources dans `mac/app/`). Le serveur local n'écoute que sur 127.0.0.1 et donne à la page les outils du Mac.

La démo : bouton « see all » puis « The demo », ou `#demo` à la fin de l'adresse. Ses données sont inventées.

Alfred n'envoie jamais un mail ou un message : il l'écrit, tu appuies sur Envoyer.

Tests : `python3 -m unittest discover -s mac/tests`
