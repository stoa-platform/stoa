# CAB-2578 — Proposition de scénario et de storyboard

**Version de travail v1 · 150 secondes · Revue humaine en attente**

STOA est une plateforme API et d’intégration souveraine avec module MCP.
Dans ce cas fictif, l’application Commandes doit savoir si le stock suffit pour livrer trois lampes L-42.
Son développeur demande à consulter l’API Stocks. La responsable de l’API décide de l’accès et suit l’appel.
Le résultat attendu est de cinq lampes disponibles. La consultation ne réserve aucun article.

**Extrait autonome de 60 secondes** — `[15, 75)` · « De la découverte d’une API à son utilisation autorisée dans une application métier ».
Conserver le bandeau « STOA · Cas fictif » dès la première image de l’extrait.

## Storyboard CAB-2578

| Début (s) | Fin (s) | Visuel | Action | Narration | Preuve à vérifier | Extrait 60 s |
|---:|---:|---|---|---|---|:---:|
| 0 | 15 | Bon de commande fictif et titre STOA | Entourer la quantité et faire apparaître la question « Stock suffisant ? » | Peut-on livrer trois lampes ? Suivons cette commande avec STOA, une plateforme API et d’intégration souveraine avec module MCP. | À revoir avant capture — Vérifier le positionnement et le cas d’intégration au regard de CAB-1126. | Non |
| 15 | 30 | Portail STOA, catalogue puis fiche Stocks | Rechercher « Stocks » et ouvrir la documentation de consultation par référence. | L’application Commandes doit vérifier la disponibilité de trois lampes L-42. Dans le portail STOA, son développeur trouve l’API Stocks et la façon de l’interroger. | À revoir avant capture — Fiche Stocks accessible avec la référence en entrée et la quantité disponible en sortie. | Oui |
| 30 | 45 | Formulaire de souscription à Stocks | Sélectionner Commandes, envoyer la demande et cadrer son état. | Le développeur demande l’accès à Stocks pour l’application Commandes. La demande apparaît en attente de décision. | À revoir avant capture — Demande enregistrée pour le couple Commandes et Stocks, toujours en attente après actualisation. | Oui |
| 45 | 60 | Console, demandes en attente puis accès actifs | Ouvrir la même demande, vérifier l’application et approuver. | La responsable de l’API vérifie quelle application demande l’accès. Elle approuve la demande de Commandes, qui peut désormais consulter Stocks. | À revoir avant capture — Même identifiant de souscription avant et après le passage de l’état en attente à l’état actif. | Oui |
| 60 | 75 | Espace de test du portail, référence et réponse | Interroger Stocks pour L-42 avec l’accès de Commandes et souligner la quantité. | Pour la référence L-42, l’API indique cinq lampes disponibles. Le stock suffit donc pour les trois lampes de la commande. | À revoir avant capture — Appel autorisé au titre de cette souscription et réponse synthétique pour L-42 indiquant cinq unités. | Oui |
| 75 | 95 | Console, liste des transactions puis détail | Retrouver la consultation de L-42 et rapprocher sa trace de celle de l’appel. | Comment reconnaître cette consultation parmi les autres ? La responsable de Stocks retrouve le même identifiant de trace et vérifie que l’appel a abouti. | À revoir avant capture — Identifiant de trace commun, chemin et statut concordants, mode démo désactivé et transaction non simulée. | Non |
| 95 | 120 | Portail, outil MCP de consultation du stock puis dialogue avec un assistant | Montrer l’outil et lui faire consulter L-42 via l’assistant uniquement après vérification. | Et si on posait la même question à un assistant ? Le module MCP pourrait lui donner accès à un outil de consultation de Stocks. Pour répondre, l’assistant devrait comparer les trois lampes demandées à la quantité renvoyée par l’API. | À revoir avant capture — Outil accessible, appel observé de la même API pour L-42, cinq unités retournées et réponse de l’assistant conforme. | Non |
| 120 | 135 | Schéma légendé « Architecture prévue », Envoy en pointillé | Situer Envoy entre l’application et l’API, à côté de la trace observée. | Dans le plan de données prévu, Envoy doit acheminer les requêtes vers l’API. La réponse de Stocks ne suffit pas à établir le passage par Envoy. | À revoir avant capture — Vérifier la légende et exiger une trace du même appel côté Envoy avant d’affirmer ce passage. | Non |
| 135 | 150 | Bon de commande, décision d’accès et résultat côte à côte | Rapprocher les trois lampes demandées des cinq disponibles. | Du portail au suivi de l’appel, nous avons vu qui autorise la consultation et comment Commandes obtient sa réponse. Les trois lampes sont disponibles, sans réservation. | À revoir avant capture — Recouper la conclusion avec la souscription active, la réponse de Stocks et la transaction correspondante. | Non |

## Préparation sur papier

Relire le scénario, chronométrer la narration et préparer les visuels avec les données fictives, sans accès à un environnement.
Préparer deux pistes de sous-titres, en français et en anglais, synchronisées sur les bornes de chaque scène. Recaler l’extrait à zéro.
Exclure toute donnée réelle et toute valeur d’authentification des écrans, réponses, journaux, narrations, sous-titres et supports.

## Prérequis avant capture sur environnement réel

- Vérifier les écrans, les habilitations des deux rôles et le jeu de données synthétiques. Répéter la demande, son approbation, l’appel autorisé, sa corrélation et la consultation via MCP.
- Dans `control-plane-ui/src/pages/APIMonitoring.tsx`, `fetchData` renseigne `demoMode` à partir de `demo_mode`. Une transaction simulée ne prouve pas l’appel présenté.
- Le [test hors ligne d’Envoy](../docs/testing/o1-offline-envoy.md) et son [workflow manuel](../.github/workflows/o1-envoy-real-proof.yml) ne prouvent pas le trajet de cet appel.
- Garder la mention « À revoir avant capture » tant que la preuve manque. Reprendre la scène et sa narration avant tournage. Écarter toute certification, performance non mesurée ou fonctionnalité non étayée.

## Grille de revue éditoriale

| Objet de la revue | Version examinée | Date de revue | Rôle du relecteur | Réserves | Décision | Référence de la preuve d’accord |
|---|---|---|---|---|---|---|
| Scénario et storyboard CAB-2578 | v1 | À renseigner | À renseigner | Relecture limitée aux exigences de CAB-1126 transmises dans CAB-2578. Texte intégral du parent, preuves de capture et accord humain à obtenir. | `EN_ATTENTE` | À renseigner |

Le test de structure ne vaut pas validation éditoriale. Le critère final reste ouvert et le tournage n’est pas autorisé.
Pour satisfaire ce critère et autoriser le tournage, il faut lever les réserves bloquantes et consigner un accord humain daté et référencé sur le scénario et le storyboard de la version examinée.

---

# Demo Script — "Excel + mails -> Portal + 2 clics" (5 min)

> **CAB-1074** | Presentation: 24 February 2026
> Presenter: Christophe Aboulicam | Platform: STOA

---

## Vue d'ensemble

| Acte | Timing | Duree | Action cle |
|------|--------|-------|------------|
| Intro | 0:00 - 0:30 | 30s | "Excel + mails -> Portal + 2 clics" |
| Discovery | 0:30 - 2:00 | 1m30 | Portal -> Search -> Spec -> Try It |
| Approval | 2:00 - 3:00 | 1m | Owner approve en 1 clic |
| API Call | 3:00 - 4:30 | 1m30 | Credentials -> curl -> Dashboard |
| Outro | 4:30 - 5:00 | 30s | "5-10 jours -> 2 minutes" |

### Personas

| Persona | URL | Role | Actes |
|---------|-----|------|-------|
| art3mis | portal.gostoa.dev | devops (consumer) | Discovery, API Call |
| parzival | console.gostoa.dev | tenant-admin (provider) | Approval |

### Setup navigateur

| Onglet | URL | Pre-logged |
|--------|-----|------------|
| 1 | https://portal.gostoa.dev/apis | art3mis |
| 2 | https://console.gostoa.dev | parzival |
| 3 | Terminal avec curl pret | — |

---

## Acte 1 — INTRO (0:00 - 0:30)

**[Ecran : Portal ouvert sur le catalogue]**

> "Aujourd'hui dans la plupart des grandes entreprises, pour consommer une API, il faut un fichier Excel pour trouver la bonne API, 3 mails pour demander l'acces, et 5 a 10 jours d'attente."

*Pause 2 secondes.*

> "Avec STOA, c'est un portail et 2 clics. Je vais vous le montrer en live."

**Checkpoint 0:30** — Si > 0:35, couper la pause et enchainer.

---

## Acte 2 — DISCOVERY (0:30 - 2:00)

**[Onglet 1 : Portal — https://portal.gostoa.dev/apis]**

> "Je suis Art3mis, developpeur dans l'equipe mobile. J'ai besoin d'integrer l'API Petstore."

### 2.1 — Catalogue (0:30 - 0:50)

1. Le catalogue est deja affiche (page `/apis`)
2. Pointer les cartes API visibles

> "Premier changement : toutes les APIs de l'entreprise sont ici, dans un catalogue en self-service. Plus besoin de chercher dans un Excel."

### 2.2 — Recherche + Spec (0:50 - 1:15)

1. Taper `petstore` dans la barre de recherche
2. Cliquer sur la carte **Petstore API**
3. La page detail s'ouvre
4. Cliquer sur l'onglet **Endpoints**
5. Cliquer sur l'onglet **OpenAPI Spec**

> "La spec OpenAPI complete, directement dans le portail. Plus besoin de demander au tech lead ou de fouiller Confluence."

### 2.3 — Souscription (1:15 - 1:45)

1. Cliquer sur **Subscribe**
2. Selectionner **OASIS Mobile App**
3. Selectionner **Standard Plan**
4. Confirmer

> "Un clic. Pas de mail, pas de reunion, pas de ticket ServiceNow."

5. La modale affiche **l'API Key generee**
6. Montrer le message "Copy and save this API key now"

> "Credentials generees instantanement."

7. **Copier la cle** (on en aura besoin a l'Acte 4)

### 2.4 — Try It (1:45 - 2:00)

1. Cliquer sur **Try this API**
2. Selectionner `GET /pets`
3. Cliquer **Send**
4. Resultat : **200 OK**

> "Test en live, directement depuis le portail. C'est notre premier clic."

*Laisser le 200 OK visible a l'ecran.*

**Checkpoint 2:00** — Si > 2:15, sauter le Try It (montrer juste le bouton).

---

## Acte 3 — APPROVAL (2:00 - 3:00)

**[Onglet 2 : Console — https://console.gostoa.dev]**

> "Maintenant, passons de l'autre cote. Je suis Parzival, API owner. C'est moi qui gere les acces."

### 3.1 — Dashboard (2:00 - 2:15)

1. Page Dashboard — montrer les indicateurs

> "Vue d'ensemble en temps reel."

### 3.2 — Approbation en 1 clic (2:15 - 2:50)

1. Cliquer sur **Applications** dans la sidebar
2. Pointer **Gunter Analytics Dashboard** — statut **Pending**

> "Ici, une souscription en attente pour la Payments API. Dans un ESB classique, c'est 3 mails et une reunion. Ici..."

3. Cliquer **Approve**

> "Un clic. C'est notre deuxieme clic."

### 3.3 — Monitoring (2:50 - 3:00)

1. Cliquer sur **API Monitoring**
2. Montrer le dashboard rapidement

> "Chaque appel est trace et mesure. Plus de boite noire."

**Checkpoint 3:00** — Si > 3:15, sauter le monitoring et passer a l'Acte 4.

---

## Acte 4 — API CALL (3:00 - 4:30)

**[Onglet 3 : Terminal]**

> "Maintenant, on va consommer l'API pour de vrai."

### 4.1 — curl avec credentials (3:00 - 3:30)

1. Dans le terminal, afficher la commande curl preparee :

```bash
curl -s -H "X-API-Key: <PASTE_KEY>" \
  https://httpbin.org/anything/pets?status=available \
  | python3 -m json.tool | head -20
```

2. Coller la cle API copiee a l'Acte 2
3. Executer — reponse **200 OK** avec les donnees

> "On a decouvert l'API, souscrit, teste, et maintenant on l'appelle en production. Le tout en moins de 5 minutes."

### 4.2 — Dashboard metriques (3:30 - 4:15)

**[Retour onglet 2 : Console]**

1. Cliquer sur **API Monitoring**
2. Montrer l'appel qui vient d'apparaitre dans les metriques

> "L'appel qu'on vient de faire est deja visible ici. Le provider voit tout en temps reel."

### 4.3 — Recapitulatif visuel (4:15 - 4:30)

> "Recapitulons le parcours :"

Pointer du doigt (ou montrer une slide) :

> "1. Decouvrir l'API dans le catalogue — sans Excel.
> 2. Souscrire en 1 clic — sans mail.
> 3. Tester en live — sans attendre.
> 4. Appeler en production — sans reunion.
> 5. L'owner approuve ou monitore — sans bureaucratie."

**Checkpoint 4:30** — Si > 4:40, passer directement a l'Outro.

---

## Acte 5 — OUTRO (4:30 - 5:00)

**[Slide : "5-10 jours -> 2 minutes"]**

> "Avec un ESB classique, obtenir un acces API prend 5 a 10 jours ouvrables. Avec STOA, ca prend 2 minutes."

> "Un portail, 2 clics, zero mail."

**[Slide : QR code + contact]**

> "Scannez le QR code pour acceder a la documentation. Si vous voulez voir ca sur vos APIs, venez me voir apres."

| | |
|---|---|
| Documentation | https://docs.gostoa.dev |
| Contact | christophe@gostoa.dev |
| Demo Portal | https://portal.gostoa.dev |

> "Merci."

---

## Plan B — Si ca plante

| Probleme | Action |
|----------|--------|
| Portal ne charge pas | Montrer screenshots dans le slide deck |
| Login Keycloak echoue | Session pre-authentifiee (cookies en place) |
| Subscribe echoue (409) | "Deja souscrit — c'est idempotent" -> My Subscriptions |
| Test Sandbox erreur | Montrer le curl dans le terminal |
| Console lente | Sauter le monitoring, aller au curl |
| Reseau down | Basculer sur hotspot mobile, puis video backup |
| Tout down | Lancer `backup-final.mp4` (offline) |

### Commande curl de secours

```bash
# Fonctionne sans la plateforme STOA (httpbin toujours disponible)
curl -s https://httpbin.org/anything/pets?status=available \
  | python3 -m json.tool | head -20
```

---

## Timing checkpoints

| Temps | Checkpoint | Si en retard |
|-------|-----------|-------------|
| 0:30 | Intro finie | Couper la pause |
| 2:00 | Discovery finie | Sauter Try It |
| 3:00 | Approval fini | Sauter monitoring |
| 4:30 | API Call fini | Sauter le recap visuel |
| 5:00 | Fin | — |
