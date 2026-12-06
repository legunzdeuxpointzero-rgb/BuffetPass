# BuffetPass

Contrôle de passages par QR Code : événements → menus → prestations → règles de passage → scanner.

## Installation (Windows + VS Code)

1. Installer Python 3.10+ (cocher « Add python.exe to PATH »).
2. Dézipper `BUFFETPASS.zip`, puis dans VS Code : **Fichier > Ouvrir le dossier** > `BUFFETPASS`.
3. Ouvrir un terminal (Ctrl+ù) en **Command Prompt** ou PowerShell :

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py demo
python manage.py runserver
```
(PowerShell : si l'activation est bloquée, lancer une fois
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.)

4. Ouvrir http://127.0.0.1:8000

Comptes de démo : `admin / admin12345` (tout) et `agent / agent12345` (scanner seulement).
**Changer ces mots de passe avant un vrai événement.**

## Utilisation

- **/admin** : créer événements, menus, prestations, règles (limites par menu/prestation), participants, inscriptions.
  Chaque modification de limite est historisée (« Historique des limites »).
- **Tableau de bord > Badges QR** : imprimer un QR par participant (format `BP:<code>`).
- **Scanner** : QR → infos participant → choix de la prestation → « Confirmer la remise ».
  Seule la confirmation compte le passage. Les refus (quota, code inconnu…) sont tracés.
- **Tickets externes** : renseigner « Code externe » dans l'inscription ; le scanner (ou un lecteur
  USB, qui « tape » le code dans le champ de saisie) reconnaît ce code.
- **Historique** : filtre accepté/refusé + export CSV (Excel).

## Tests

`python manage.py test`

## Notes

- La caméra du navigateur exige `http://localhost` ou `https://`. Depuis un téléphone sur le Wi-Fi,
  utiliser un tunnel HTTPS (ex. ngrok) ou un lecteur externe / saisie manuelle.
  La librairie de scan (html5-qrcode) est chargée depuis internet.
- Protection anti double validation : identifiant unique par confirmation (double clic) + écritures
  sérialisées (SQLite) / verrou de ligne (PostgreSQL). Pour une forte charge, passer à PostgreSQL.
- Production : définir `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`.

## Inscrire des participants à partir de leurs liens de ticket

Fonctionnement de la billetterie externe : une **réservation** (`/reservation/<code>/`) contient N **billets**
individuels (`/billet/<code>/`), chacun avec son QR personnel (une seule entrée). BuffetPass inscrit
**un participant par billet** et reconnaît le QR de chaque billet.

1. Le participant vous envoie son lien (réservation ou billet).
2. Menu **Inscrire un participant** : choisissez le menu, collez le ou les liens (un par ligne), « Lire le ticket ».
3. BuffetPass lit la page : nom, référence `VT-…`, statut « Paiement confirmé », liste des billets.
   - Les billets **payés** sont pré-cochés ; **expiré / non payé** : impossible à inscrire ;
     **paiement non vérifié** : à cocher vous-même après contrôle.
   - Un avertissement apparaît si le ticket est pour un autre événement que le menu choisi,
     ou s'il est déjà inscrit.
   - Vous pouvez corriger les noms avant d'inscrire (les invités d'une réservation de groupe
     s'appellent « Invité 2 », etc. si la billetterie ne donne pas leur nom).
4. Au scanner, le billet est reconnu quand le QR contient le **lien du billet**, son **code** ou son lien `/qr/…`,
   ou quand l'agent colle le code. Chaque billet a ses propres quotas.

Seule la billetterie listée dans `TICKETS_HOTES` (par défaut `ticket-event-dmqq.onrender.com`) est lue
automatiquement. Pour une autre : `set TICKETS_HOTES=autre-site.com` avant `runserver`. Pour tout autre lien,
la saisie reste possible à la main (code extrait du lien).
Le site gratuit Render peut mettre ~30 s à se réveiller : si la lecture échoue, réessayez.

Mise à jour d'une installation existante : `python manage.py migrate`.
