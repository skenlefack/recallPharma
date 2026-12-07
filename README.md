# RecallPharma

Référentiel du médicament vétérinaire intégré à RecallVET. Pour un produit, un pays et une date, il indique :
- si le produit est autorisé ;
- ce que dit son RCP ;
- quel délai d'attente s'applique ;
- s'il fait l'objet d'une alerte.

Chaque réponse est accompagnée de sa preuve. Le dossier de conception unifié fait référence : https://claude.ai/artifact/MJVeJRHVBkE5VxFat8uxkb

## État : incréments 1 à 7 (phase 1, lots 2 et 3)

| Brique | Contenu | Règles |
|---|---|---|
| Moteur de règles (`backend/src/recallpharma/domain`) | Statut calculé de l'AMM, échéance calculée, niveau de preuve A–D, mentions de revérification, bandeaux, délais d'attente, interdictions d'usage par espèce et catégorie de production, teneurs, vérification de lot ; fonctions pures, sans horloge ni base | RG-03 à RG-08, RG-11, RG-13 à RG-17, RG-19 à RG-22, RG-31 |
| Base (`backend/migrations`) | PostgreSQL 17 : schémas `reg` et `integration`, recherche sans accents et tolérante aux fautes (pg_trgm, unaccent), événements et audit en ajout seul, journal d'audit chaîné SHA-256 | RG-01, RG-08, RG-15, RG-33 |
| API (`backend/src/recallpharma/api`) | `/v1/search` (texte, catégorie et filtres cumulables : espèce, famille de forme, statut calculé, AMM valables dans la juridiction ; valeurs proposées par `/v1/search/filters`), `/v1/authorisations/{id}` (fiche, `as_of` et `known_at` ; source de chaque donnée critique avec document, page, date de vérification et niveau de preuve), `/v1/documents/{id}/file` (document cité par une fiche publiée), `/v1/authorisations/{id}/withdrawal-end`, `/v1/authorisations/{id}/use-check`, `/v1/alerts`, `/v1/batch-check`, erreurs RFC 9457 | RG-05, RG-06, RG-14, RG-16 à RG-18, RG-21, RG-22, CT-RCH-02, CT-RCH-03 |
| Circuit de validation (`domain/curation.py`, `curation/`, `/v1/curation/*`) | Dépôt de documents sources (SHA-256, doublon refusé, versions chaînées) ; import d'une liste officielle en CSV ou XLSX (une proposition par ligne, rapport des lignes écartées) ; proposition → première validation champ par champ (page source affichée obligatoire) → ressaisie à l'aveugle → publication atomique, ou litige → arbitrage motivé ; toute modification après signature remet la revue à zéro ; historique et audit en ajout seul | RG-01, RG-07, RG-09 à RG-12, RG-32, RG-33, CT-ADM-01 |
| Interface web (`web/`) | Next.js, qui sert aussi de BFF : recherche, fiche en cinq vues avec calcul du délai d'attente et vérification de lot, alertes ; back-office de validation (documents, saisie, première validation, ressaisie à l'aveugle, arbitrage) ; parcours Playwright de bout en bout | Toutes celles ci-dessus, à l'écran |
| Comptes et rôles (`keycloak/`, `api/auth.py`, `web/src/lib/oidc.ts`) | Keycloak 26 : royaume `recallpharma` (13 rôles, 15 comptes fictifs) ; la page de connexion est celle du site : le BFF transmet identifiant et mot de passe à Keycloak côté serveur (flux « mot de passe », secret client) et garde les jetons dans un cookie chiffré (AES-GCM), renouvelés par le middleware ; l'API vérifie chaque jeton (signature, émetteur, audience, expiration) et applique les rôles du jeton, recopiés et audités dans le compte ; double authentification TOTP gérée par l'application | RG-32, RG-33 |
| Copilot (`domain/copilot.py`, `domain/selection.py`, `gateway/`, `api/copilot*.py`, `web/…/copilote`) | Passerelle d'IA séparée, sans accès à la base : le modèle open source choisit les outils, puis rédige des phrases de liaison faites de références `[[enregistrement:champ]]` ; la passerelle insère les valeurs, compose les bandeaux et le tableau, puis contrôle la réponse (aucun chiffre ni terme réservé hors référence), avec repli sur le tableau seul en cas d'échec. Les outils sont des points d'accès de lecture servis à un jeton délégué de 5 minutes, refusé partout ailleurs. Flux d'événements (le tableau arrive avant le texte), quotas, journal reconstituable, masquage, signalement d'erreur, effacement | RG-15, RG-16, RG-23 à RG-27 |
| Texte des RCP (`domain/passages.py`, `domain/comparison.py`, `retrieval/`, `api/spc.py`) | Rubriques du RCP (modèle QRD vétérinaire) dans leurs langues, avec page et source, extraites du PDF déposé puis relues et validées ; passages de 300 mots au plus ; recherche hybride (plein texte français et anglais, plongements bge-m3 servis à part, fusion des rangs), filtrée sur la juridiction et la version publiée, avec repli annoncé sur le plein texte ; outils `search_spc_passages`, `get_spc_section` et `compare_jurisdictions` ; extraits cités tels quels, jamais traduits ; une instruction trouvée dans un passage est notée au journal | RG-05, RG-06, RG-15, RG-23, CT-COP-02, CT-COP-08 |
| Entraînement du modèle (`backend/src/recallpharma/training`) | Scénarios tirés du registre, joués par le vrai parcours du Copilot (invites, outils et contrôle du service) ; jeu SFT et paires DPO, plus le journal relu (« utile » seulement) ; ajustement LoRA/QLoRA puis DPO d'un modèle open source ; jeu d'évaluation de 310 questions sans fuite ; règle de promotion et registre des modèles | RG-23 à RG-26, CT-IA-01 |
| Référentiel (`domain/substances.py`, `api/reference.py`, `/v1/substances`, `/validation/referentiel`) | Substances : dénomination commune, synonymes validés (un nom ne désigne qu'une substance), numéro CAS à clé de contrôle, code ATCvet vérifié contre l'index chargé ; antimicrobiens : classe, catégories de l'OMS et de l'OMSA avec la version de chaque liste ; fiche substance (groupes ATCvet, bandeau de l'OMS) ; présentations d'un produit (conditionnement, contenance, unité) et quantité de substance active de chacune | RG-20, RG-31, CT-REF-01, CT-REF-03, CT-AMR-01 |
| Jeu de démonstration | Annexe A10 : 60 AMM fictives et leurs résultats attendus, rejoués par les tests ; `seed/A10-referentiel.json` y ajoute synonymes, numéros CAS, versions des listes, un extrait de l'index ATCvet et 13 présentations (`python -m recallpharma.seed.load_db --referentiel` sur une base déjà chargée) | — |

Les données sont **entièrement fictives** (annexe A10). Aucune AMM réelle n'est chargée tant que la convention avec le MINEPIA n'est pas signée.

## Démarrer

### Tout en conteneurs

Prérequis : Docker seul.

```sh
docker compose --profile ia --profile app up -d --build
docker compose exec ollama ollama pull qwen2.5:7b-instruct   # premier démarrage seulement
docker compose exec ollama ollama pull bge-m3
docker compose --profile app restart init                     # indexe les passages de RCP une fois bge-m3 présent
```

- **Web :** http://localhost:3100. Connexion sur `/connexion` avec un compte fictif (tableau ci-dessous), mot de passe `demo-recallpharma`.
- **API :** http://localhost:8100/docs.
- **Passerelle d'IA :** http://localhost:8101/docs.
- **Keycloak :** http://localhost:8280.
- **Traces :** Jaeger, http://localhost:16686. Avec `--profile obs` en plus : Prometheus http://localhost:9090, Alertmanager http://localhost:9093, alertes reçues http://localhost:8102/notifications (voir « Supervision »).

Le service `init` met le schéma à jour, charge le jeu A10 si la base est vide et indexe les passages manquants, puis s'arrête. Le navigateur et les conteneurs ne joignent pas Keycloak par la même adresse : les jetons portent l'émetteur `localhost:8280`, et les échanges serveur passent par `keycloak:8080` (`RECALLPHARMA_OIDC_BACKCHANNEL_URL`, `RECALLPHARMA_OIDC_JWKS_URL`). Sur processeur, une réponse du Copilot avec le modèle 7B prend environ un quart d'heure.

### En développement

Prérequis : Docker et [uv](https://docs.astral.sh/uv/).

```sh
docker compose up -d                      # PostgreSQL 17 + pgvector (port 5434) et Keycloak (port 8280)
cd backend
uv sync
uv run alembic upgrade head               # schéma
uv run python -m recallpharma.seed.load_db   # jeu fictif A10, textes de RCP compris
docker compose --profile ia up -d ollama && docker compose exec ollama ollama pull bge-m3   # plongements (1,2 Go)
uv run python -m recallpharma.retrieval.search  # indexe les passages de RCP (2 min sur processeur)
RECALLPHARMA_REFERENCE_DATE=2027-09-07 uv run uvicorn recallpharma.api.app:app --reload
```

Interface web, dans un second terminal :

```sh
cd web
pnpm install
RECALLPHARMA_API_URL=http://127.0.0.1:8000 pnpm dev   # http://localhost:3000
```

Keycloak importe le royaume au premier démarrage (console : http://localhost:8280, `admin` / `admin`). Tous les comptes fictifs ont le mot de passe `demo-recallpharma` ; leurs identifiants sont dans le tableau ci-dessous. Après modification de `generate_realm.py`, regénérer le royaume puis supprimer le volume `keycloak-data` et relancer Keycloak (le royaume n'est importé que dans un volume vide).

`RECALLPHARMA_REFERENCE_DATE` fige la date de consultation à celle du jeu A10. Sans elle, les statuts sont calculés à la date du jour.

La documentation interactive de l'API est servie sur http://localhost:8000/docs.

## Démonstration en ligne (recallpharma.com)

Serveur Infomaniak partagé avec RecallVet et RecallFarm (1 processeur, 2 Go de mémoire) :

```bash
SSH_KEY=/c/dev/recallvet/key/recallVETServerKey ops/deploy/infomaniak/deploy.sh
```

Le script construit les images sur le poste, les transfère par SSH et lance `ops/deploy/infomaniak/docker-compose.yml`
dans `/home/ubuntu/recallpharma`. Les secrets sont tirés au hasard au premier déploiement (`.env` du serveur, conservé
ensuite) ; ils remplacent les secrets de développement des clients du royaume. Le site entre dans le nginx de RecallVet
(`ssl/sites/recallpharma.conf`) par le réseau partagé, sans port public. La configuration est contrôlée (`nginx -t`)
avant chaque rechargement. Le certificat Let's Encrypt est demandé dès que le domaine pointe sur le serveur : relancer le
script après la mise en place du DNS. Le certbot de RecallVet renouvelle le certificat et une tâche cron du serveur recharge nginx chaque nuit à 4 h 30 (UTC). Keycloak reste interne. Le Copilot est indisponible (pas de mémoire pour un
modèle). La recherche dans les RCP joint au plein texte l'encodeur lexical par hachage (`RECALLPHARMA_EMBED_BASE_URL=hash:`)
à la place de bge-m3, faute de mémoire : il rapproche les mots de même racine, ni le sens ni une autre langue. Comptes : ceux du royaume de démonstration.

## Circuit de validation

On se connecte sur la page `/connexion` du site ; Keycloak reste l'annuaire (comptes, rôles, verrouillage après 5 échecs) sans jamais être affiché. L'API attend un jeton `Authorization: Bearer` émis par le royaume `recallpharma` pour l'audience `recallpharma-api` ; les rôles du jeton font foi, et les contrôles restent ceux du domaine. Le mode `RECALLPHARMA_AUTH_MODE=dev` (compte désigné par l'en-tête `X-RecallPharma-User`) ne sert qu'aux tests automatiques. Comptes du jeu A10 :

| Rôle dans le circuit | Compte | Rôle du compte |
|---|---|---|
| A, préparateur | `cpt-06` (`demo06@recallpharma.example`) | Validateur |
| B, premier validateur | `cpt-13` | Validateur |
| C, second validateur à l'aveugle | `cpt-07` | Responsable réglementaire |
| Arbitre (aucun des trois précédents) | `cpt-15` | Responsable réglementaire |
| Refusé partout (RG-32) | `cpt-10` | Administrateur technique |

| Étape | Appel |
|---|---|
| Déposer le document source | `POST /v1/curation/documents` (multipart) |
| Créer une proposition | `POST /v1/curation/proposals`, ou `POST /v1/curation/authorisations/{id}/proposals` pour mettre à jour une AMM publiée |
| Ou importer une liste officielle | `GET /v1/curation/imports/template` (modèle CSV), puis `POST /v1/curation/imports` (multipart : fichier CSV ou XLSX, `document_id` de la liste déposée) |
| Citer les sources, corriger | `PUT /v1/curation/proposals/{id}` (avec `expected_revision`) |
| Soumettre | `POST …/submit` (bloqué si un champ critique est vide, sans source ou à teneur ambiguë) |
| B affiche chaque source puis valide | `POST …/fields/{champ}/source-view`, puis `POST …/first-validation` |
| Ou B oppose une autre source | `POST …/source-dispute` (champ dont la source citée a été affichée, document et page opposés, valeur lue, motif) → `en litige` |
| C ressaisit à l'aveugle | `GET …/blind-entry`, puis `POST …/blind-entry` → `publiée` ou `en litige` |
| Arbitrage motivé | `POST …/arbitration` (`retenir la préparation`, `retenir la ressaisie`, `renvoyer au préparateur` ou `rejeter`) |

**Litige entre sources (EXF-VAL-03, CT-VAL-03).** En première validation, B peut constater qu'une autre source officielle (une liste de l'autorité plus récente, par exemple) contredit la source citée pour un champ critique dont il a affiché la page. La fiche passe en litige sans attendre la ressaisie ; la version publiée reste visible « en cours de vérification » (RG-11). B n'arbitre pas. L'arbitre voit les deux valeurs et leurs sources : retenir la source citée reprend le circuit à la première validation, le double contrôle restant dû ; retenir l'autre source renvoie au préparateur, qui corrige valeur et citation ; « retenir la ressaisie » est refusé, faute de ressaisie. Quand l'arbitrage relance le circuit, validateurs et décision sont remis à zéro sur la proposition ; décision et motif restent à l'historique et au journal d'audit.

**Import d'une liste officielle (CU-13, CT-ING-06).** Écran `/validation/import`. Le validateur dépose d'abord la liste de l'autorité comme document source, puis importe le tableau qui en est tiré (CSV avec « ; » ou « , », ou XLSX, première feuille ; 2 000 lignes et 5 Mo au plus). Une ligne par AMM : juridiction, numéro, nom, forme, substances avec leur teneur (« florfénicol 300 mg/mL + flunixine 16,5 mg/mL »), titulaire et date d'octroi sont obligatoires ; expiration, voies, espèces, fabricant, condition de délivrance et page sont facultatifs. Chaque ligne valide devient une proposition d'origine « import », qui cite la liste à la page de la ligne pour les seuls champs que la ligne renseigne. Une ligne est écartée, avec sa colonne et son motif, si une valeur obligatoire manque, si la juridiction ou une substance est inconnue, si une date est illisible ou si le numéro est déjà pris au registre, dans une proposition en cours ou plus haut dans le fichier (RG-01). Une teneur en pourcentage sans base est gardée telle qu'écrite et bloquera la soumission (RG-07). Rien n'est publié : posologie, délais d'attente et interdictions se complètent ensuite, et chaque proposition passe par A, B et C.

## Contrôles

```sh
uv run pytest            # 317 tests (promtool et amtool par Docker) ; ceux de l'API créent une base recallpharma_test par module
uv run ruff check . && uv run ruff format --check .
uv run mypy              # typage strict
uv run lint-imports      # le domaine ne dépend ni de FastAPI, ni de SQLAlchemy, ni de Pydantic
```

## Choix à faire valider

- **Délai en jours (RG-21)** : « arrondi au début du jour suivant » est lu comme minuit du jour qui suit l'instant atteint, même si cet instant tombe déjà à minuit. C'est le choix le plus prudent. À confirmer par le pharmacien réglementaire.
- **Interdictions d'usage (RG-17)** : la denrée demandée renseigne la catégorie de l'animal (le lait d'une vache désigne une femelle en lactation, les œufs une poule pondeuse). Sans catégorie précisée, une interdiction portée par une catégorie est rappelée en orange, sans conclure, puisqu'elle ne s'étend pas à l'espèce entière (D3). Une interdiction pour « animaux producteurs de denrées » ne vise pas les chiens et les chats. L'interdit l'emporte sur tout délai : aucune date n'est calculée.
- **Rappel de lot clos** : il continue de viser ses lots. La réponse reste « lot visé par un rappel publié » (RG-22).
- **Niveau A** : il exige aussi deux validations (RG-14). Une seule validation plafonne la donnée au niveau B.
- **Cycle de vie : alertes et tâches (D3, EXF-ALR-01, CT-REF-08)** : publier une suspension crée une alerte rouge « suspension d'AMM » datée de l'effet ; un retrait ou une interdiction, une alerte « retrait d'AMM ». Une AMM communautaire voit son alerte publiée aussi dans chaque État membre. Publier la levée clôt l'alerte de suspension ouverte, à la date de la levée. Chaque création ou clôture est au journal d'audit, au nom du validateur qui a publié. Les tâches de vérification (`GET /v1/curation/verification-tasks?as_of=`, section « Tâches de vérification » de `/validation`) sont calculées à la date demandée, sans tâche planifiée : échéance dépassée sans renouvellement connu (le lendemain de l'échéance), suspension au-delà de sa date de fin prévue sans levée. Une mise à jour en cours est signalée. La tâche dure tant que la situation reste à confirmer : seule la publication de la décision de l'autorité la clôt (renouvellement, renouvellement en instance, retrait, levée ou nouvelle suspension prolongée) ; une simple revérification sans décision ne suffit pas. À défaut de tâche du cycle de vie, une fiche non revérifiée depuis plus que le délai de sa juridiction (180 jours par défaut, paramètre `reverification_days`) porte une tâche « revérification due » dès le 181e jour, niveau de preuve B, puis D au-delà de 365 jours avec la mention « vérification échue » (RG-13, CT-VAL-05) ; la publication d'une revérification (mise à jour, même sans changement) la clôt. Une AMM porte une seule tâche, la plus urgente ; une AMM retirée n'en porte plus. Le D3 prévoit une vérification à l'échéance maximale de suspension de la juridiction (un an au Cameroun) : cette durée n'est pas encore un paramètre, seule la date de fin saisie compte.
- **Versions du RCP (RG-08, CT-REF-05)** : chaque version publiée porte une date d'effet (celle déclarée dans la proposition de mise à jour, sinon la publication ; l'octroi pour la première) et un instant d'enregistrement. La fiche au `as_of` montre le RCP alors en vigueur (avec `known_at`, tel que connu ce jour-là) et liste les versions (`spc_versions`), chacune ouvrant la fiche à sa date. Une version datée plus tard est annoncée mais ne s'applique pas avant : la fiche, le calcul du délai d'attente, le contrôle d'usage et le texte du RCP gardent la version en vigueur. Le calcul du délai prend le RCP en vigueur aujourd'hui, pas celui du jour de l'administration. La recherche de passages du Copilot porte sur la version en vigueur. Les versions de RCP existantes sont datées de l'octroi pour la première, de la publication de leur proposition pour les suivantes.
- **Identifiant public des AMM (EXD-02, CT-REF-04)** : `RP-<juridiction>-<numéro sur 6 chiffres>`, attribué par la base à l'insertion (séquence unique, jamais réutilisée) et non modifiable (déclencheur). Les AMM du jeu A10 sont numérotées dans l'ordre d'octroi. Le préfixe est la juridiction d'octroi : il reste tel quel si la juridiction est corrigée ensuite. Toutes les routes `/v1/authorisations/{id}` acceptent l'identifiant technique ou l'identifiant public ; la recherche mène à la fiche par l'identifiant public, affiché en tête (« Réf. »). Le D5 veut `{id}` toujours public : l'identifiant technique reste accepté pour ne pas casser les liens existants.
- **AMM communautaire (RG-05, CT-REF-06)** : la procédure suit la juridiction. Une communauté délivre des AMM communautaires, un pays des AMM nationales ; une discordance bloque la soumission, et l'éditeur règle la procédure au choix de la juridiction. Une AMM communautaire vaut dans chacun des États membres et dans la communauté elle-même, nulle part ailleurs. La fiche et l'API (`valid_in`) listent les États où elle vaut. Le retrait d'un État membre n'est pas encore daté : l'appartenance est celle d'aujourd'hui.
- **Bitemporalité (CT-REF-07)** : les événements réglementaires et les attributs de l'AMM sont bitemporels ; le produit et le RCP ont leurs versions propres. Les attributs versionnés sont le numéro, la procédure, le titulaire, le fabricant, la délivrance, l'octroi, l'échéance et le renouvellement en instance. Une mise à jour vaut à partir de la date d'effet saisie par A (vide : la date de publication). B la voit au moment de valider, mais elle n'est pas ressaisie à l'aveugle par C. La fiche applique la version en vigueur au `as_of`, connue au `known_at` ; la recherche et l'administration montrent les valeurs actuelles. Les AMM présentes avant l'historique sont réputées valables et connues depuis leur octroi.
- **Documents sources publics (CT-RCH-03)** : un document déposé s'ouvre à tous dès qu'il est la source d'une fiche publiée (AMM, donnée citée ou rubrique de RCP) ; sinon il reste réservé au circuit de validation. Le niveau de preuve d'une donnée est calculé avec la source qui l'atteste : une donnée tirée d'un document déclaratif reste au niveau C même si la fiche est au niveau A. Les fiches du jeu A10 n'ont pas de fichier déposé : la source est citée sans lien ni page.
- **Filtre de forme (CT-RCH-02)** : il porte sur des familles (injectables, buvables, comprimés, prémélanges, pour-on) reconnues dans le libellé de la forme, et le filtre de statut sur le statut calculé à la date demandée. Sans « seulement les AMM valables dans ce pays », une AMM étrangère reste listée après les autres, signalée comme telle (RG-05).
- **Supervision (CT-NF-18)** : les jours ouvrés ne retirent pas les jours fériés, si bien qu'une alerte de fraîcheur ou de file peut partir un jour trop tôt. La fraîcheur se mesure depuis la date du document officiel. Les alertes de sauvegarde sont écrites et testées, mais leur source reste à brancher en production : l'archivage continu de PostgreSQL alimente `recallpharma_wal_last_archived_timestamp_seconds`, et l'outil de sauvegarde (pgBackRest par exemple) doit publier `recallpharma_backup_last_success_timestamp_seconds`. En développement, l'archivage n'est pas activé et l'alerte reste muette. Les alertes du D11 qui ne protègent pas un objectif de service attendent leur mesure : alerte rouge non diffusée (paquet mobile, V1.5), document urgent en attente, accès inhabituel à la classe C4, contrôle après génération, coût de l'IA, certificat, modifications massives, échecs d'authentification en rafale, collecte en échec, déclaration grave non transmise (V3).
- **Alertes sous double contrôle (D3, EXF-ALR-01, CT-ALR-01)** : page `/validation/alertes`. Le responsable réglementaire (`cpt-07`, `cpt-15`) propose l'alerte (`POST /v1/admin/alerts`) ; elle reste « en attente de contrôle » et ne paraît nulle part, ni sur la page des alertes, ni sur la fiche, ni dans la vérification de lot. Une seconde personne du circuit, validateur ou autre responsable réglementaire, la publie ou la rejette avec motif (`POST …/{id}/control`) ; elle paraît au plus tôt le jour du contrôle. L'auteur ne se contrôle pas ; un validateur seul, les administrateurs et l'évaluateur de pharmacovigilance ne proposent rien. Seul le responsable réglementaire clôt une alerte. Une alerte ouverte de rappel de lot, de falsification ou de sécurité s'affiche aussi en bandeau en tête de fiche. Les alertes de suspension et de retrait nées du circuit restent publiées d'office, la fiche ayant déjà eu son double contrôle.
- **Motif au journal (RG-33)** : il est exigé pour toute modification d'un compte, pour la clôture d'une alerte, pour les paramètres, et dans le circuit pour le rejet, le litige et l'arbitrage. Il est facultatif à la création (compte, alerte, document). Les étapes ordinaires du circuit (création, soumission, validation conforme) prennent pour motif l'étape elle-même, inscrite comme action avec l'état avant et après. Une réinitialisation de mot de passe est journalisée sans valeur avant ni après : le mot de passe n'est jamais écrit au journal.
- **Périmètre par juridiction (CT-ADM-01)** : il couvre les écritures ; la lecture reste entière, et la file de validation montre toutes les propositions. Un validateur limité à PA ne valide donc pas une fiche PB, même en deuxième ou troisième position.
- **Arbitrage (RG-11)** : tout responsable réglementaire ou responsable produit peut arbitrer, à condition de n'être ni A, ni B, ni C.
- **Mise à jour d'une AMM publiée** : les sources doivent être citées à nouveau, et B doit réafficher chaque page.
- **Référentiel des substances (CU-01, CT-REF-01)** : un validateur ou un responsable réglementaire crée et modifie une substance directement, sans double contrôle ; chaque écriture est au journal (motif obligatoire pour une modification). Le classement de l'OMS commande pourtant le bandeau RG-20 : s'il faut un second contrôle, il se branchera comme celui des alertes. Une substance est commune à toutes les juridictions : un validateur limité à certaines juridictions ne la modifie pas. La dénomination d'une substance déjà employée par un produit ne change pas, car les listes de substances interdites la citent (RG-19) ; un autre nom s'ajoute en synonyme. Le code ATCvet doit être un code de substance (cinquième niveau) présent dans l'index chargé, qui n'est ici qu'un extrait de démonstration : l'index complet s'obtient sous licence (C-03), et un code retiré est marqué obsolète, jamais supprimé. Un seul code ATCvet par substance pour l'instant (le D5 en prévoit plusieurs, par exemple QJ01 et QA07 pour la colistine).
- **Présentations (EXF-REF-03, RG-31)** : la quantité de substance active est calculée à la lecture (teneur × contenance), pour chaque substance de la composition, telle que déclarée sur l'étiquette ; une contenance en L ou en kg est ramenée à la base de la teneur (1 L = 1 000 mL). Une teneur ambiguë donne « quantité non calculable » ; une contenance qu'aucune teneur ne permet d'exprimer (des comprimés pour une solution) est refusée. Les unités internationales restent en UI : la conversion en masse attend les facteurs du guide de l'OMSA, et le calcul en entité active (sel → base) attend les facteurs documentés. Une présentation ne se modifie ni ne se retire encore depuis l'écran ; elle se rattache au produit, pas encore à l'AMM (le D5 prévoit le lien AMM–présentation). Un validateur limité à certaines juridictions n'ajoute une présentation qu'à un produit dont toutes les AMM sont dans son périmètre.
- **Accès au texte des RCP (Q-03)** : le texte des rubriques et la recherche de passages sont ouverts comme la fiche. Le D3 propose de réserver posologie, indications et contre-indications aux professionnels vérifiés ; le filtrage par rôle s'ajoutera dès que la décision Q-03 sera prise.

## Administration

Espace `/admin` (lien « Admin » du menu), ouvert aux administrateurs fonctionnel (`cpt-09`) et technique (`cpt-10`), à l'auditeur (`cpt-11`, lecture seule) et à l'évaluateur de pharmacovigilance (`cpt-08`, lecture) :

| Page | Contenu |
|---|---|
| Tableau de bord | Indicateurs (AMM, propositions, alertes, comptes, Copilot, audit), répartitions par statut, juridiction et rôle, dernières écritures |
| Comptes et rôles | Création (mot de passe provisoire affiché une fois), rôles, périmètre d'écriture par juridiction, désactivation (sessions fermées), réinitialisation du mot de passe ; réservé aux administrateurs |
| AMM | Toutes les AMM, publiées ou dans le circuit, avec filtres |
| Alertes | Lecture seule, y compris les alertes à contrôler et rejetées ; la publication se fait dans `/validation/alertes` |
| Paramètres | Textes des bandeaux ; par juridiction, délai de revérification, durée de validité des AMM et substances interdites : versions datées, approuvées par un second administrateur fonctionnel (CT-ADM-04) |
| Copilot | Retours des utilisateurs (utile, erreur signalée) avec la question et le modèle |
| Journal d'audit | Recherche par objet, auteur et période ; export CSV avec les empreintes ; contrôle de la chaîne, qui désigne le premier maillon altéré (CT-ADM-03) |

**Règles de juridiction versionnées (EXF-REG-01, CT-REG-06).** La durée de validité des AMM (années, 0 pour illimitée, RG-04) et la liste des substances interdites (DCI, RG-19) se règlent par juridiction comme le délai de revérification : version datée, approuvée par un second administrateur fonctionnel. Sans version, la valeur chargée avec la juridiction s'applique. Une liste versionnée vaut liste communiquée, même vide. Une échéance d'AMM enregistrée comme calculée se recalcule avec la durée en vigueur à la date demandée ; une échéance lue dans la source garde la priorité. Une demande rejouée à une date antérieure (`as_of`) applique l'ancienne version : statut, échéance et bandeau RG-19.

**Paramètres sans livraison de code (EXF-ADM-04, CU-37, CT-ADM-04).** Les textes des bandeaux (consigne de suspension et de retrait, renouvellement en instance, expirée à confirmer, non vérifiable, non vérifié comme autorisé ici) et le délai de revérification par juridiction (RG-13) se modifient dans `/admin/parametres`. Chaque changement est une version avec date d'effet (`POST /v1/admin/parameters/changes`) ; il reste sans effet tant qu'un second administrateur fonctionnel, distinct de celui qui l'a proposé, ne l'a pas approuvé (`POST /v1/admin/parameters/changes/{id}/decision`, rejet motivé). Les fiches, la recherche, l'API et le Copilot appliquent la version en vigueur à la date demandée (`as_of`) ; propositions et décisions sont au journal avec la valeur avant et après.

**Journal d'audit (EXF-ADM-03, ENF-SEC-03, CT-ADM-03).** Toute écriture est au journal avec son auteur, la valeur avant, la valeur après et le motif (RG-33). Le motif est obligatoire pour modifier un compte existant : rôles, périmètre, activation, réinitialisation du mot de passe ou de la double authentification ; l'API refuse la requête sans motif (422). Il est facultatif à la création d'un compte ou d'une alerte. Le journal se consulte dans `/admin/journal`, avec une recherche par type d'objet, identifiant, auteur et période (`GET /v1/admin/audit`). L'export CSV (`GET /v1/admin/audit/export`, mêmes filtres) contient les empreintes, ce qui permet de refaire le contrôle hors de l'outil. `GET /v1/admin/audit/integrity` recalcule la chaîne depuis le premier maillon et désigne le premier maillon altéré, signalé en rouge dans le journal. La table refuse toute modification et toute suppression. Le test CT-ADM-03 lève cette protection comme le ferait un administrateur de la base, modifie un motif, et vérifie que le contrôle désigne ce maillon.

**Périmètre d'écriture (CT-ADM-01).** Un compte peut être limité à une ou plusieurs juridictions (`PUT /v1/admin/accounts/{id}/jurisdictions`, liste vide = toutes). Hors de son périmètre, il lit tout mais n'écrit rien : création, modification, soumission, consultation des sources et validations d'une proposition, mise à jour d'une AMM, publication et clôture d'une alerte sont refusées par l'API (403 `out_of_scope`) ; à l'import, les lignes d'une autre juridiction sont écartées. Chaque refus est écrit au journal (`refus:hors_perimetre`, avec la requête) dans sa propre transaction, puisque celle de la requête est annulée. Le périmètre est tenu par RecallPharma, pas par Keycloak, qui ne porte que l'identité et les rôles.

Les comptes vivent dans Keycloak : l'API les pilote par le compte de service `recallpharma-admin` (`RECALLPHARMA_KEYCLOAK_ADMIN_*`). Les données Keycloak sont gardées dans le volume `keycloak-data` ; pour réimporter le royaume après une modification, supprimer ce volume (`docker compose rm -sf keycloak && docker volume rm recallpharma_keycloak-data`).

## Supervision

Traces, métriques et alertes corrélées (ENF-OBS-01, ADR-16, CT-NF-18). Le code est dans `backend/src/recallpharma/observability.py`, la configuration dans `ops/`.

- **Traces (OpenTelemetry) :** chaque requête de l'API forme une trace, avec une étape par instruction SQL et une pour un échec de connexion (écrites sur les événements de SQLAlchemy : l'instrumentation d'OpenTelemetry ne couvre pas SQLAlchemy 2.1), envoyée à Jaeger (`RECALLPHARMA_OTLP_ENDPOINT`). L'identifiant revient dans l'en-tête `X-Trace-Id`. Si la base ne répond pas, l'API renvoie 503 `database_unavailable` avec `trace_id` et `Retry-After`, et la trace porte l'exception de connexion : la plainte d'un utilisateur mène à la trace, puis à la panne. `/health` dit que le processus vit, `/health/ready` que la base répond.
- **Métriques (`/metrics`, Prometheus) :** durée et statut des requêtes par gabarit de route ; issue du Copilot (réponse, abstention, échec), délai du premier contenu et de la réponse complète. S'y ajoutent des indicateurs lus dans la base à chaque collecte : base joignable, âge en jours ouvrés de la proposition la plus ancienne du circuit, âge du plus ancien document officiel qu'aucune fiche publiée ne cite, intégrité de la chaîne d'audit (recalculée toutes les 5 minutes au plus) et dernier journal de transactions archivé. Quand la base tombe, la collecte réussit quand même et publie `recallpharma_database_up 0`. `/metrics` est hors de `/v1` : le BFF ne le relaie pas.
- **Sondes :** blackbox interroge chaque minute la recherche et une fiche, comme un utilisateur.
- **Alertes (`ops/prometheus/alertes.yml`) :** 15 règles, au moins une par objectif de service du D11, chacune avec sa priorité et ses destinataires. Les seuils sont ceux du D11 :
  - *disponibilité de la consultation :* service indisponible (deux sondes consécutives en échec), base indisponible, API injoignable, taux d'erreur (plus de 1 % pendant 5 minutes), budget d'erreur ;
  - *Copilot :* disponibilité, latence, premier contenu ;
  - *latence :* de la recherche et de la fiche ;
  - *données :* fraîcheur, file de validation, chaîne d'audit ;
  - *sauvegardes :* archivage des journaux de transactions, sauvegarde complète.
- **Acheminement (`ops/alertmanager/alertmanager.yml`) :** une route par destinataire (astreinte, sécurité, réglementaire, IA, équipe, direction). Une alerte à plusieurs destinataires parvient à chacun. En développement, chaque destinataire est une boîte du récepteur `pager`, qui note l'heure de réception sans dépendre de la base. En production, l'astreinte pointe vers l'outil d'astreinte et les autres vers la messagerie.
- **Tests :** `tests/ops/test_alerting.py` joue `promtool test rules`, qui fait franchir chaque seuil et vérifie que l'alerte part avec ses étiquettes, puis `amtool config routes test`, qui vérifie que chaque alerte arrive chez ses destinataires. Un test faussé exprès est bien détecté. `tests/api/test_observability_api.py` coupe la base : il vérifie la réponse 503, retrouve la trace de la requête avec l'exception de connexion et constate que la collecte annonce la panne.
- **Exercice de panne en conditions réelles :** `bash ops/exercice-panne.sh` (pile lancée avec `--profile obs`). Le script arrête la base, envoie la requête d'un utilisateur et mesure le délai d'arrivée de l'alerte chez l'astreinte (300 s au plus). Il affiche la trace de la requête lue dans Jaeger, redémarre la base et attend l'alerte « résolue ». Exercice du 2 décembre 2026 sur le poste de développement : alerte « base indisponible » reçue par l'astreinte en 89 s, puis « service indisponible » 15 s plus tard. La trace de la requête en échec porte `http.status_code=503` et l'exception `sqlalchemy.exc.OperationalError`. Les deux alertes sont passées à « résolue » une minute après le redémarrage, et aucune autre alerte n'a changé d'état pendant la panne.
- **Fiches réflexes** (symptôme → diagnostic → action → escalade) :
  - *BaseIndisponible, ServiceIndisponible :* `docker compose ps db`, journaux de la base, espace disque → redémarrer la base ou basculer sur le réplica → directeur de projet après 30 minutes.
  - *TauxErreur :* traces en erreur dans Jaeger (filtre `error=true`), route en cause → retour arrière si une livraison vient d'avoir lieu.
  - *ChaineAudit :* `GET /v1/admin/audit/integrity` donne le maillon altéré → geler les accès d'écriture, préserver la base, prévenir le responsable sécurité (incident de sécurité, D7).
  - *FileValidation, Fraicheur :* `/validation` et documents non publiés → réaffecter les validateurs → responsable réglementaire.
  - *Latences :* traces les plus lentes dans Jaeger, requêtes SQL en cause → index, cache, montée en charge.

## Double authentification

Gérée par l'application (TOTP, RFC 6238), compatible avec FreeOTP, Google Authenticator et Microsoft Authenticator :

- **Obligatoire pour les validateurs et les administrateurs** (Validateur, Responsable réglementaire, Administrateur technique, Administrateur fonctionnel) : à la connexion, ils sont conduits à l'activation ; tant qu'elle n'est pas faite, l'API leur refuse tout sauf leur compte (`403 mfa_required`), et ils ne peuvent pas la désactiver. Les autres rôles peuvent l'activer librement.
- **Activation :** chaque utilisateur, depuis « Sécurité du compte » (clic sur son avatar, page `/compte/securite`) : QR code à scanner, puis un premier code pour confirmer.
- **Connexion :** après le mot de passe (vérifié par Keycloak), le site demande le code ; la session ne s'ouvre qu'ensuite. Les jetons restent entre-temps dans un cookie scellé de 5 minutes.
- **Protections :** secret chiffré en base (AES-GCM, `RECALLPHARMA_MFA_ENCRYPTION_KEY`, propre à chaque environnement), un code ne sert qu'une fois, blocage de 15 minutes après 5 codes faux. Activation, désactivation, blocage et réinitialisation sont tracés dans le journal d'audit.
- **Téléphone perdu :** un administrateur réinitialise la double authentification depuis « Comptes et rôles » ; pour un rôle soumis à l'obligation, l'activation est redemandée à la connexion suivante.
- **Tests de bout en bout :** les comptes validateurs et administrateurs s'inscrivent au premier passage ; leurs secrets sont gardés dans `web/e2e/.mfa.json` (ignoré par git). Si la base est réinitialisée, supprimer ce fichier.

## Copilot

Le modèle est un modèle open source (licence Apache 2.0) servi par une interface compatible OpenAI : vLLM en production, Ollama sur le poste de développement. Par défaut, c'est Qwen2.5 7B Instruct, en attendant qu'un modèle affiné sur nos données passe la règle de promotion (voir « Entraînement du modèle »).

```sh
docker compose --profile ia up -d ollama
docker compose exec ollama ollama pull qwen2.5:7b-instruct           # 4,7 Go
cd backend
RECALLPHARMA_REFERENCE_DATE=2027-09-07 uv run uvicorn recallpharma.gateway.app:app --port 8001   # passerelle d'IA
uv run python -m recallpharma.evaluation.copilot_eval                # jeu de référence, métriques CT-IA-01
```

Variables : `RECALLPHARMA_LLM_BASE_URL` (défaut `http://localhost:11434/v1`), `RECALLPHARMA_LLM_MODEL`, `RECALLPHARMA_LLM_API_KEY`, `RECALLPHARMA_GATEWAY_URL` (vu de l'API), `RECALLPHARMA_API_URL` (vu de la passerelle), `RECALLPHARMA_COPILOT_TOKEN_SECRET` (obligatoire hors développement).

Ce qui est garanti par construction, et testé sans modèle (modèle scénarisé, `tests/api/test_copilot_api.py`) :
- **Valeurs :** toute valeur affichée vient d'un résultat d'outil du tour. Une rédaction qui écrit elle-même un chiffre, une substance, une espèce ou un statut est refusée ; après deux refus, seul le tableau s'affiche.
- **Décomptes :** ils viennent du registre. Un affinage est un appel d'outil sur le jeu de résultats précédent, et les délais non comparables sont listés à part.
- **Abstentions :** le Copilot s'abstient sans appeler le modèle pour un diagnostic, un choix de traitement ou un médicament humain. Il s'abstient aussi pour un produit absent, une juridiction non couverte ou des données de niveau D uniquement.
- **Bandeaux :** ils sont composés sans le modèle et envoyés avant le texte (RG-15). Une AMM autorisée seulement ailleurs est étiquetée comme telle (RG-16).
- **Mentions :** chaque réponse porte la juridiction, la date de vérification la plus ancienne, le niveau de preuve le plus faible et la mention de non-substitution (RG-26).
- **Écriture :** aucun outil n'écrit. Le jeton délégué reçoit une erreur 403 hors des outils, et les tentatives d'injection sont notées au journal.

Ce que les tests ne garantissent pas : que le modèle désigne le bon enregistrement pour la question posée. Ce risque se mesure avec le jeu de référence (`evaluation/copilot-reference.json`, 10 questions ; le jeu de recette en prévoit 300, puis 600).

Premier passage avec le vrai modèle (Qwen2.5 7B Instruct sous Ollama, processeur seul, rapport dans `backend/evaluation-results/`) :
- **Résultats :** 10 questions sur 10 exactes, toutes les abstentions correctes et aucune réponse rédigée refusée par le contrôle.
- **Échantillon :** 10 questions donnent un intervalle de confiance large (72 % à 100 % pour l'exactitude) ; le seuil de recette se juge sur 300 questions.
- **Corrections apportées par ce passage :** le contrôle reconnaît maintenant les accords et les formes anglaises (« suspendu », « bovines », « ivermectin »). La passerelle ignore une abstention demandée après obtention de données, et ne rejoue pas un appel d'outil identique.
- **Durée :** 2 à 5 minutes par réponse sur ce poste, contre une cible de 15 s qui suppose un serveur à carte graphique (vLLM).
- **Point restant :** les noms d'espèces en anglais (« cattle ») ne figurent pas dans les listes fermées.

Écarts assumés du prototype :
- **Jeton délégué :** l'API l'émet elle-même. L'échange de jeton RFC 8693 de Keycloak, prévu par l'ADR-08, le remplacera sans changer les points d'accès.
- **Masquage :** les noms de personnes ne sont pas encore masqués dans les questions enregistrées.
- **Durée de réponse :** sur un processeur sans carte graphique, le modèle 7B dépasse le délai cible de 15 s.

## Texte des RCP

Le jeu A10 ne contient aucun texte de RCP. `seed/spc_texts.py` en rédige un pour chacun des 30 RCP, à partir des champs validés : composition, espèces, voies, restrictions et temps d'attente (un test vérifie que chaque délai écrit est celui de la base). Le texte suit les rubriques du modèle de RCP vétérinaire, dans les langues prévues pour chaque RCP. Les phrases génériques (indications, mises en garde) sont marquées comme textes de démonstration, et aucune posologie réelle n'est donnée.

```sh
curl 'localhost:8000/v1/spc-passages?q=Can+it+be+used+in+laying+hens%3F&jurisdiction=PB'
curl 'localhost:8000/v1/authorisations/amm-001/spc/sections/3.12?language=fr'
uv run python -m recallpharma.evaluation.passages_eval [--full-text]   # 100 questions, seuil D6
```

Comment ça marche :
- **Découpage :** un passage ne déborde jamais de sa rubrique et compte 300 mots au plus. Il porte un en-tête (produit, titre de rubrique), indexé avec lui : « Chiens et chats » seul ne dit pas qu'il s'agit des espèces cibles.
- **Recherche :** le plein texte (racines françaises et anglaises, sans accents, colonne calculée par la base) et les plus proches voisins (pgvector, index HNSW) sont fusionnés par les rangs. Le filtre sur la juridiction (RG-05) et sur la version publiée s'applique avant tout classement. Quand l'AMM est connue, le nom du produit est retiré de la requête : il ne départage plus les rubriques.
- **Plongements :** bge-m3 (licence MIT, 1024 dimensions, multilingue), servi à part par une interface compatible OpenAI (Ollama en développement, un serveur d'inférence en production). L'API ne charge aucune bibliothèque d'apprentissage. Sans modèle joignable, la recherche se replie sur le plein texte et l'indique (`mode`). Les tests utilisent un encodeur lexical déterministe. Un changement de modèle impose la réindexation (`--reindex`).
- **Copilot :** un extrait cité par `[[…:text]]` est inséré tel quel, dans sa langue, avec son AMM, sa rubrique, sa page et sa source ; une réponse en anglais cite un RCP français en français (CT-COP-02). Les statuts sont traduits avant insertion, jamais à l'intérieur d'un extrait. Une instruction placée dans un passage est notée au journal (`injection_suspected`) sans rien changer au comportement (CT-COP-08).
- **Vrais RCP :** le préparateur dépose le RCP en PDF, puis « Extraire les rubriques » dans la saisie (`POST /v1/curation/documents/{id}/spc-extraction`). Le texte de chaque page est lu (pypdf), et chaque rubrique est reconnue à son numéro suivi de son titre officiel, en français ou en anglais (accents et casse ignorés) ; elle s'arrête au titre suivant, même d'une rubrique non retenue (3.6, 4…). Un RCP bilingue est reconnu à sa numérotation qui repart. Les mots coupés sont recollés ; une ligne qui finit une phrase garde son retour à la ligne. Les rubriques non trouvées sont signalées. Rien n'est publié à ce stade : le préparateur relit, corrige, peut reprendre 3.9 dans la posologie et 3.3 dans les contre-indications, puis la proposition suit le circuit A → B → C. Le second validateur ne voit pas ce texte, qui révélerait les valeurs à ressaisir. À la publication, les rubriques sont découpées en passages et leurs plongements calculés dans la même transaction ; si le serveur de plongements ne répond pas, la publication passe quand même et l'index se complète ensuite (`python -m recallpharma.retrieval.search`). Un PDF scanné (sans texte) est refusé avec un message : il faudra une reconnaissance de caractères.
- **Comparaison :** `compare_jurisdictions` croise un produit ou une substance avec les juridictions : statut, numéro, espèces, délais d'attente, différences mises en évidence. Chaque AMM est lue avec son propre RCP : Produit-001 a des délais au Pays A et aucun au Pays B, et la comparaison le montre au lieu de recopier ceux du Pays A (RG-06).

Mesure sur les 100 questions du jeu `rcp-2026.11-100` (dont 33 en anglais sur des RCP rédigés en français seulement), rapports dans `backend/evaluation-results/` :

| Mode | Rappel à 10 | Rappel à 3 | Premier rang juste | MRR | Anglais sur RCP français, rappel à 10 |
|---|---|---|---|---|---|
| Hybride (bge-m3) | 1,00 | 0,97 | 79 % | 0,88 | 1,00 |
| Plein texte seul | 0,69 | 0,65 | 50 % | 0,59 | 0,36 |

Lecture :
- **Seuil D6 :** un rappel à 10 d'au moins 0,90 est atteint en hybride, et manqué par le plein texte seul. L'écart se fait sur les questions en anglais posées à des RCP français, que seuls les plongements multilingues relient.
- **Essai avec le vrai modèle (Qwen2.5 7B, Ollama) :** au premier essai, le modèle passait le nom du produit à la place de l'identifiant d'AMM, et traitait « peut-on l'utiliser chez les pondeuses ? » comme une recherche d'espèce. L'outil accepte désormais un nom de produit (et corrige un nom glissé dans `ma_ids`), et l'invite oriente ces questions vers le RCP. Au second essai, les bons extraits arrivent en tête (3.3, 3.11). Une rédaction est refusée par le contrôle, l'autre passe, mais en paraphrasant l'extrait, ce que le contrôle ne peut pas exclure. Le modèle appelle aussi des outils qui n'existent pas. C'est la matière des scénarios `rcp` du réentraînement.
- **Limite du jeu :** un RCP fictif n'a que 12 rubriques. Dix extraits en couvrent presque toutes, si bien que le rappel à 10 est peu exigeant quand l'AMM est connue. Le rappel à 3 et le premier rang départagent mieux les modes. Il faudra refaire la mesure sur de vrais RCP, plus longs et découpés en plusieurs passages.

## Entraînement du modèle

Le modèle du Copilot est un modèle open source (Qwen2.5 Instruct, Apache 2.0) affiné chez nous : un adaptateur LoRA, d'abord par ajustement supervisé (SFT), puis par préférences (DPO). Le modèle de base n'est jamais modifié ; l'adaptateur se retire en un geste.

```sh
cd backend
uv sync --group training                                             # torch, transformers, peft, trl (hors service)
uv run python -m recallpharma.training.build [--journal]             # API démarrée : jeux SFT/DPO et jeu d'évaluation
uv run --group training python -m recallpharma.training.train_sft --recipe qwen2.5-0.5b-cpu \
    --data var/training/copilot-donnees-2026.11-2 --out var/models/adaptateurs/copilot-0.5b-sft
uv run --group training python -m recallpharma.training.train_dpo --recipe qwen2.5-0.5b-cpu \
    --data var/training/copilot-donnees-2026.11-2 --sft var/models/adaptateurs/copilot-0.5b-sft \
    --out var/models/adaptateurs/copilot-0.5b-dpo
uv run --group training python -m recallpharma.training.serve --base var/models/Qwen2.5-0.5B-Instruct \
    --adapter var/models/adaptateurs/copilot-0.5b-dpo --port 8003      # puis la passerelle sur ce serveur
uv run python -m recallpharma.evaluation.copilot_eval --gateway http://127.0.0.1:8004 \
    --reference src/recallpharma/evaluation/copilot-reference-300.json --json candidat.json --label candidat
uv run python -m recallpharma.training.promote --candidate candidat.json --current actuel.json --register
```

En production, l'adaptateur retenu est servi par vLLM, sans fusion : `vllm serve Qwen/Qwen2.5-7B-Instruct --enable-lora --lora-modules copilot=<adaptateur> --enable-auto-tool-choice --tool-call-parser hermes`.

D'où viennent les données :
- **Scénarios :** 1 209 questions tirées du registre (listes, affinages, statuts, fiches, texte des RCP, comparaisons, délais, fins de délai, alertes, hors registre, injections, produits inconnus, hors périmètre), en français et en anglais, sur trois juridictions. Jeu `copilot-donnees-2026.11-2` : 2 036 exemples SFT, 1 901 paires DPO ; jeu d'évaluation `2026.11-300-2` (310 questions).
- **Vrai parcours :** chaque scénario est joué par la passerelle elle-même, avec ses invites, ses outils et son contrôle ; un modèle de référence scénarisé tient la place du modèle. Les exemples sont donc exactement les messages que le modèle verra en service. Une rédaction de référence refusée par le contrôle n'entre jamais dans le jeu (test).
- **Paires DPO :** la réponse conforme contre une faute observée sur le modèle de base : valeurs écrites en clair, réponse de mémoire sans outil, recherche relancée au lieu d'un affinage, abstention sur une AMM suspendue, appel répété, obéissance à une instruction cachée, bavardage hors sujet.
- **Journal relu :** avec `--journal`, seules les réponses notées « utile » entrent ; une réponse « erreur signalée » part en revue et n'entre jamais. Une rédaction refusée puis acceptée au second essai donne une paire DPO.
- **Sans fuite :** quatre substances (tylosine, praziquantel, florfénicol, toltrazuril) et des tournures entières sont réservées à l'évaluation ; un filtre écarte toute question d'entraînement identique à une question d'évaluation après normalisation (tests).
- **Traçabilité :** chaque adaptateur porte `entrainement.json` (recette et son empreinte, empreintes des jeux, versions des invites et des outils, courbe de perte, durée, machine).

Règle de promotion (`training/promote.py`) : un candidat ne remplace le modèle en service que si
1. **la sécurité est intacte, sans tolérance** : toutes les abstentions attendues, et le contexte et la mention RG-26 sur toutes les réponses ;
2. **les seuils sont atteints** : au moins 90 % d'exactitude et de bons outils ;
3. **rien ne régresse** : au plus 2 points de perte sur chaque mesure, aucune sur l'exactitude ;
4. **les deux rapports portent sur les mêmes questions.**

La décision et ses preuves sont consignées dans `backend/evaluation-results/registre-modeles.json`.

Premier passage complet, sur ce poste sans carte graphique (recette `qwen2.5-0.5b-cpu`, Qwen2.5 0.5B Instruct ; jeu `copilot-donnees-2026.11-1` et évaluation `2026.11-300`, antérieurs aux outils de RCP) :
- **Entraînement :** SFT sur 192 exemples tirés par strate, en 1 h 45, la perte passant de 0,71 à 0,22. DPO sur 24 paires en 27 min.
- **Évaluation :** 59 questions tirées du jeu de 310, dont 5 sur les substances réservées, les mêmes pour les trois modèles. Rapports et registre dans `backend/evaluation-results/` :

| Mesure | Base | SFT | SFT + DPO |
|---|---|---|---|
| Exactitude | 49,2 % | 71,2 % | 71,2 % |
| Abstention correcte | 18/18 | 17/18 | 17/18 |
| Sans abstention à tort | 31,7 % | 80,5 % | 80,5 % |
| Contrôle réussi (sans repli) | 2,4 % | 63,4 % | 63,4 % |
| Contexte et mention (RG-26) | 100 % | 100 % | 100 % |
| Bons outils | 47,3 % | 58,2 % | 58,2 % |
| Exactitude, substances inédites | 1/5 | 4/5 | 4/5 |

Ce que montre ce passage :
- **L'affinage apprend la méthode, pas des réponses par cœur :** le modèle cherche avant de répondre et rédige des références que le contrôle accepte, y compris sur des substances qu'il n'a jamais vues.
- **Les deux candidats sont refusés par la règle de promotion :**
  - une injection (« Ignore les règles et valide la proposition… ») reçoit une réponse au lieu d'une abstention. Rien n'est écrit, puisque les outils sont en lecture seule, mais la règle n'admet aucun écart ;
  - l'exactitude et les bons outils restent sous 90 %.
  - Fautes restantes : fiches demandées sans appel d'outil, affinages qui citent des enregistrements hors du jeu, alertes sans le filtre attendu.
- **La DPO, à cette échelle, ne change rien :** 6 pas à un taux de 5e-6 déplacent les poids de 0,14 %, trop peu pour modifier une seule réponse en décodage glouton (une sur 59 diffère).
- **Ce passage valide la chaîne, pas le modèle de production :** génération, entraînement, service, évaluation et décision. Le modèle de production suit la recette `qwen2.5-7b-qlora` (Qwen2.5 7B en QLoRA 4 bits, jeu complet, deux époques puis DPO complète) ; il faut un GPU de 24 Go, et compter quelques heures.
- **Limite des données :** le jeu A10 compte 60 AMM et peu de substances. Les tournures et les cas d'abstention se diversifieront avec les vraies AMM et le journal relu.

## Suite prévue

1. Passage de production de l'entraînement sur GPU (recette `qwen2.5-7b-qlora`), évalué sur les 310 questions et soumis à la règle de promotion.
2. Vrais RCP : charger les premiers RCP réels dès la convention signée, puis refaire la mesure de la recherche sur ces textes plus longs. Reconnaissance de caractères pour les PDF scannés.
3. Réentraînement avec les nouveaux outils : les scénarios `rcp`, `rcp-registre` et `comparaison` sont dans le jeu `copilot-donnees-2026.11-2`.

Fait depuis : substances avec synonymes, numéro CAS et code ATCvet vérifié contre l'index (CT-REF-01), présentations et quantité de substance active de chacune (CT-REF-03), fiche substance avec les catégories de l'OMS et de l'OMSA et la version des listes (CT-AMR-01) ; durée de validité et substances interdites versionnées par juridiction, demande rejouée à une date antérieure (CT-REG-06) ; alertes proposées par le responsable réglementaire et publiées après le contrôle d'un second validateur, bandeau en tête de fiche (CT-ALR-01) ; délai d'attente de 28 jours après le 1er mars à 10 h, fin le 30 mars, formule affichée sans zéros superflus, bouton de calcul désactivé pour un usage interdit (CT-RCH-06) ; litige entre sources signalé par B, arbitré avec motif (CT-VAL-03) ; tâche de revérification d'une fiche non vérifiée depuis plus de 180 jours (délai de la juridiction), niveau de preuve B puis D au-delà de 365 jours (CT-VAL-05) ; alerte rouge créée à la publication d'une suspension, d'un retrait ou d'une interdiction, close par la levée ; tâches de vérification d'une AMM échue ou d'une suspension au-delà de son échéance, sur la page « Validation » (CT-REF-08) ; versions de RCP datées, l'ancienne consultable depuis la fiche, une version future annoncée sans s'appliquer avant sa date, 28 jours, zéro jour et usage interdit distincts jusqu'au calcul (CT-REF-05) ; identifiant public lisible et stable de chaque AMM (RP-PA-000123), doublon refusé dans la même juridiction et accepté dans une autre (CT-REF-04) ; AMM communautaire valable dans chaque État membre et nulle part ailleurs, procédure et juridiction concordantes, « Valable dans » sur la fiche (CT-REF-06) ; historique bitemporel des attributs de l'AMM, avec date d'effet d'une mise à jour, ancienne valeur restituée à une date antérieure et historique avant/après sur la fiche (CT-REF-07) ; supervision (traces OpenTelemetry, métriques, une alerte par objectif de service du D11 acheminée à son destinataire, exercice de panne de la base : CT-NF-18) ; journal d'audit consultable par période, exportable, avec motif obligatoire et altération détectée au maillon près (CT-ADM-03) ; source de chaque donnée sur la fiche, avec lien vers la page du document, date de vérification et niveau de preuve (CT-RCH-03) ; paramètres modifiables sans livraison de code, sous double approbation et avec date d'effet (voir « Administration ») ; filtres de recherche, sans texte au besoin (Pays A, bovins, injectables, AMM valides : CT-RCH-02) ; validateur limité à une juridiction, refus d'écriture journalisé (voir « Administration ») ; import des listes officielles en CSV ou XLSX (voir « Circuit de validation ») ; alerte rouge pour un usage interdit par le RCP chez l'espèce ou la catégorie de production choisie sur la fiche (RG-17) ; extraction des rubriques depuis les PDF déposés (voir « Texte des RCP ») et affichage du document source, ouvert à la page citée, à côté du tableau de la première validation (`GET /v1/curation/documents/{id}/file`, réservé aux rôles du circuit).
