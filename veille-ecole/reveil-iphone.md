# Réveil automatique sur l'iPhone, calé sur le premier cours

Chaque soir à 21 h, l'iPhone regarde ton premier cours du lendemain dans le planning Makersboard et règle une alarme 1 h avant (délai modifiable). S'il n'y a pas cours, il n'y a pas d'alarme. Tout se passe sur le téléphone : ça marche même si le Mac est éteint.

## 1. Mettre le planning Makersboard dans le Calendrier de l'iPhone (une fois)

Réglages > Apps > Calendrier > Comptes > Ajouter un compte > Autre > **Ajouter un calendrier avec abonnement** > coller le lien d'abonnement Makersboard > Suivant. Appelle-le **Makersboard**.

## 2. Autoriser les raccourcis à supprimer une alarme sans demander (une fois)

Réglages > Apps > Raccourcis > Avancé > activer **Autoriser la suppression sans confirmation**. Sans ça, l'iPhone demanderait chaque soir avant d'enlever l'alarme de la veille.

## 3. Créer l'automatisation

App Raccourcis > onglet **Automatisation** > **+** > **Heure de la journée** > 21:00, **Quotidien** > **Exécuter immédiatement** > Suivant > **Nouvelle automatisation vide**. Ajouter ces actions dans l'ordre :

1. **Obtenir toutes les alarmes**.
2. **Répéter avec chaque élément** (dans Toutes les alarmes) :
   - **Si** *Élément du répétiteur* > Libellé **contient** `Alfred` :
     - **Supprimer l'alarme** *Élément du répétiteur*.
   - Fin Si.
3. **Rechercher des événements de calendrier** :
   - Filtre : *Calendrier* **est** Makersboard ; *Date de début* **est demain**.
   - Trier par *Date de début*, ordre *Plus ancien d'abord*, **Limiter** à 1.
4. **Si** *Événements de calendrier* **a une valeur** :
   - **Ajuster la date** : *Soustraire* 60 *minutes* de la *Date de début* de l'événement.
   - **Créer une alarme** à *Date ajustée*, libellé `Alfred · cours`.
5. Fin Si.

Pour changer le délai, modifie les 60 minutes à l'étape 4 (et `reveil_avant_minutes` dans `config.json` sur le Mac, pour que l'appel d'Alfred tombe à la même heure).

## Et l'appel de réveil d'Alfred ?

Quand Alfred aura son numéro, il pourra t'appeler à cette même heure. Le Mac calcule déjà l'heure dans `~/Alfred/veille-ecole/reveil.json` (premier cours du jour et du lendemain, heure du cours, salle, heure de réveil). L'alarme de l'iPhone reste le filet de sécurité si l'appel ne passe pas.
