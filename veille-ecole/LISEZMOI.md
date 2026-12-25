# Veille école d'Alfred (Makersboard, Brightspace, Outlook emlyon)

Ni Brightspace, ni Makersboard, ni le Outlook de l'école n'ouvrent d'accès aux applis tierces pour un étudiant. Alfred passe donc par trois portes autorisées, en **lecture seule** :

| Service | Comment Alfred le suit | Ce qui déclenche une alerte |
|---|---|---|
| Makersboard | lien d'abonnement au planning (.ics) | cours déplacé, ajouté, annulé ou changé de salle ; rappel 45 min avant un cours |
| Brightspace | lien d'abonnement au calendrier (.ics) + mails de notification | échéance à 72 h, 24 h et 3 h ; nouvelle note (sans le détail, c'est un sujet sensible) |
| Outlook emlyon | l'app Mail du Mac, où le compte école est ajouté | nouveau mail non lu de l'école, des profs, de Brightspace ou de Makersboard ; « Urgent » si annulation, report, rappel, convocation |

Le script tourne toutes les 15 minutes sur le Mac, envoie une notification Mac signée Alfred (en anglais, « sir »), se tait de 23 h à 7 h (les alertes de la nuit arrivent au réveil) et écrit un résumé dans `~/Alfred/interface/ecole.json` pour qu'Alfred puisse répondre à « What's on at school, Alfred? ».

## Ce que Marko doit faire (10 minutes)

1. **Planning Makersboard** : Makersboard > guide « Ajouter mon planning de cours dans mon agenda » ([aide emlyon](https://em-lyon.stonly.com/kb/guide/fr/ajouter-mon-planning-de-cours-dans-mon-agenda-NlsvZGhvD7/Steps/2421472)). Copier le lien d'abonnement (il commence souvent par `webcal://` ou `https://` et finit par `.ics`).
2. **Calendrier Brightspace** : Brightspace > Calendrier > « Abonnement » (Subscribe) > choisir « Tous les cours » > copier le lien.
3. **Notifications Brightspace par mail** : Brightspace > ton nom en haut à droite > Notifications > cocher par e-mail les annonces, les notes, les échéances et les commentaires.
4. **Compte école dans l'app Mail du Mac** : Réglages Système > Comptes internet > Microsoft Exchange > `marko.vasic@edu.em-lyon.com` > connexion avec la page emlyon. Si l'école refuse l'app Mail, le dire : on passera par une règle de transfert Outlook vers une boîte Gmail.
5. Coller les deux liens et le nom du compte Mail dans `~/Alfred/veille-ecole/config.json`.

Les liens d'agenda sont personnels : ils restent sur le Mac, jamais dans ce dossier partagé.

## Installation (faite par Claude quand le Mac est allumé)

```
bash ~/Alfred/veille-ecole/installer.sh
python3 ~/Alfred/veille-ecole/veille.py test     # notification de test
python3 ~/Alfred/veille-ecole/veille.py resume   # le résumé que lit Alfred
```

Réveil : le script calcule aussi l'heure de réveil (premier cours moins 1 h) dans `~/Alfred/veille-ecole/reveil.json`, pour l'appel d'Alfred. L'alarme iPhone se règle avec [reveil-iphone.md](reveil-iphone.md).

Au premier passage, le script prend une photo de l'agenda et des mails sans rien signaler, puis il ne prévient que des nouveautés.
