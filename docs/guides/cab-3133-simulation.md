# CAB-3133 — Rejouer 24 heures hors ligne

Ce dry-run simule six branches de CAB-3061 sur des données synthétiques. Il ne lance aucun agent système, ne programme aucune tâche et n’effectue ni appel réseau ni notification. Chaque lancement repart de zéro en mémoire et rejoue les 24 heures sans attendre.

Le seuil de trois absences consécutives (`absence_threshold_hours`), les identifiants et la conservation des doublons sur une journée sont des conventions de démonstration. Le seuil réel, la durée de rétention, les classifications, les fournisseurs et les autres branches de CAB-3061 restent à confirmer. Ce test ne certifie pas le workflow de production.

Le dépôt externe `stoa-docs` reste inchangé. Le guide pourra y être repris lorsque le responsable technique aura confirmé le chemin cible.

## 1. Lancer la simulation

Depuis la racine du clone contenant ce guide, le [vérificateur](../../scripts/simulate_cab_3133.py) et le [jeu de référence](../../scripts/tests/fixtures/cab_3133/24h.json), vérifiez avec `python3 --version` que vous disposez de Python 3.11 ou ultérieur. La bibliothèque standard suffit.

```sh
python3 scripts/simulate_cab_3133.py scripts/tests/fixtures/cab_3133/24h.json
echo $?
```

## 2. Contrôler les décisions horaires

Le script calcule chaque décision à partir de `input` et de l’état précédent. Une ligne `PASS` indique que la branche, le traitement (`processed`) et le compteur d’absence (`absence_streak`) correspondent à `expected`. Le nombre d’échecs (`provider_failures`) vient des statuts de `provider_a` et `provider_b`, tous deux à `ok` sauf à H04.

| Heure | Entrée | Branche attendue | Traité | Absences | Échecs |
| --- | --- | --- | --- | ---: | ---: |
| H00 | `ext-h00` valide | `NOMINAL` | oui | 0 | 0 |
| H01 | `ext-h01` ambigu | `AMBIGU` | non | 0 | 0 |
| H02 | `ext-h02` anormal | `ANOMALIE` | non | 0 | 0 |
| H03 | `ext-h00` déjà traité | `DOUBLON` | non | 0 | 0 |
| H04 | Deux statuts `error` | `DOUBLE_ECHEC_FOURNISSEUR` | non | 0 | 2 |
| H05 | Aucun extrait | `ABSENCE_EN_COURS` | non | 1 | 0 |
| H06 | Aucun extrait | `ABSENCE_EN_COURS` | non | 2 | 0 |
| H07 | Aucun extrait | `ABSENCE_PROLONGEE` | non | 3 | 0 |
| H08 | `ext-h08` valide | `NOMINAL` | oui | 0 | 0 |
| H09, H10, H11 | `ext-h09` à `ext-h11`, un par heure | `NOMINAL` | oui | 0 | 0 |
| H12, H13, H14 | `ext-h12` à `ext-h14`, un par heure | `NOMINAL` | oui | 0 | 0 |
| H15, H16, H17 | `ext-h15` à `ext-h17`, un par heure | `NOMINAL` | oui | 0 | 0 |
| H18, H19, H20 | `ext-h18` à `ext-h20`, un par heure | `NOMINAL` | oui | 0 | 0 |
| H21, H22, H23 | `ext-h21` à `ext-h23`, un par heure | `NOMINAL` | oui | 0 | 0 |

Vérifiez que seul H00 traite `ext-h00`. À H03, vous devez lire `H03 PASS branch=DOUBLON processed=false absence_streak=0 provider_failures=0`. Le double échec de H04 laisse le compteur inchangé. La série d’absences commence à H05, atteint le seuil à H07 et s’interrompt à H08.

## 3. Lire le bilan et le code de sortie

Sur la sortie standard, `SUMMARY` totalise les comparaisons et chaque ligne `COUNT` indique l’effectif **calculé** de la branche. La référence doit donner ce bilan, puis `echo $?` doit afficher `0`.

```text
SUMMARY passed=24 failed=0 total=24
COUNT NOMINAL=17
COUNT AMBIGU=1
COUNT ANOMALIE=1
COUNT DOUBLON=1
COUNT DOUBLE_ECHEC_FOURNISSEUR=1
COUNT ABSENCE_EN_COURS=2
COUNT ABSENCE_PROLONGEE=1
```

- **Code `0`** — Les 24 comparaisons réussissent et les six branches obligatoires sont couvertes. Relancez la commande pour vérifier que la sortie est identique.
- **Code `1`** — Pour chaque `FAIL`, comparez `expected` à `actual` pour l’heure indiquée. Vérifiez l’identifiant et les absences des heures précédentes avant de corriger les données ou le calcul. Les autres heures sont toutes comparées.
- **Code `2`** — La sortie standard reste vide. Lisez le diagnostic `ERROR [CODE]` sur la sortie d’erreur, puis corrigez la cause indiquée et relancez.

| Diagnostic | Point à vérifier |
| --- | --- |
| `IO_ERROR`, `INVALID_JSON` | Chemin, droits de lecture, encodage UTF-8 et syntaxe JSON |
| `INVALID_SCHEMA`, `MISSING_FIELD`, `INVALID_FIELD` | Objet racine, tableau `hours`, présence, type et valeur du champ cité |
| `INVALID_THRESHOLD` | Entier strictement positif pour `absence_threshold_hours` |
| `INVALID_HOUR_COUNT`, `DUPLICATE_HOUR`, `INVALID_HOUR_SEQUENCE` | 24 valeurs de `hour` de 0 à 23 dans l’ordre, chacune une seule fois |
| `MISSING_BRANCH` | Entrées produisant les branches manquantes. Seul l’état intermédiaire `ABSENCE_EN_COURS` est facultatif. |

## 4. Tester la régression du dédoublonnage

Sur macOS ou Linux, exécutez ce test depuis la même racine. Il remplace l’attendu de H03 sur une copie temporaire en mémoire transmise par `/dev/stdin`. Le fichier de référence reste intact.

```sh
python3 -B - <<'PY'
import json, subprocess, sys
from pathlib import Path

day = json.loads(Path("scripts/tests/fixtures/cab_3133/24h.json").read_bytes())
day["hours"][3]["expected"]["branch"] = "NOMINAL"
run = subprocess.run([sys.executable, "scripts/simulate_cab_3133.py", "/dev/stdin"],
                     input=json.dumps(day), text=True, capture_output=True)
print(run.stdout, end="")
assert run.returncode == 1, run.stderr
assert "H03 FAIL expected(branch=NOMINAL," in run.stdout
assert "actual(branch=DOUBLON, processed=false," in run.stdout
assert "SUMMARY passed=23 failed=1 total=24" in run.stdout
PY
```

Le test réussit si le vérificateur renvoie `1` et signale uniquement l’écart volontaire de H03. Le bilan conserve 17 traitements nominaux et un doublon.
