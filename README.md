# VeriClaim Hackathon

VeriClaim est un prototype de tri et d'arbitrage de sinistres d'assurance. Le systeme recoit un dossier de sinistre automobile et produit une decision traceable, un score de risque de fraude et un projet de lettre.

La branche `BRANCH_1demi` contient le prototype, les tests, l'évaluateur figé et les sources Kaggle de l'équipe. Le [guide de reprise](docs/team-handoff.md) présente les résultats, les limites et les prochaines étapes. Le dépôt contient aussi le kit officiel.

## Démarrage de Cerno

Cloner le fork de l'équipe sur la branche `BRANCH_1demi`. Depuis le dépôt, lancer FastAPI avec Python 3.11 ou 3.12 dans un environnement virtuel.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
PYTHONPATH=src python -m uvicorn vericlaim.api:app --host 127.0.0.1 --port 8000
```

Dans un autre terminal, utiliser Node.js 20.9 ou plus récent.

```sh
cd dashboard
npm ci
npm run dev -- --hostname 127.0.0.1 --port 3001
```

Ouvrir [Cerno sur localhost:3001](http://localhost:3001). **New claim** crée un dossier depuis le formulaire; **Upload claim** importe un dossier JSON. **Run sample claim** fonctionne avec un devis texte sans OCR. **Run scanned PDF sample** utilise un PDF image et nécessite un moteur OCR opérationnel (voir ci-dessous). [Guide du tableau de bord](dashboard/README.md).

## Résultats et rapport

- [Rapport PDF en français](docs/report/Cerno-HackShield-1demi-FR.pdf) et [rapport PDF en anglais](docs/report/Cerno-HackShield-1demi-EN.pdf), versions publiques.
- [Exemple de décision réelle du prototype](results/example-decision.json) et [résultats des quatre cas officiels et des perturbations](results/demo-results.json).
- [Évaluation de développement](results/development.json), [résumé du stress test](results/stress-summary.json) et [sortie de la suite unitaire](results/unit.txt).
- [Parcours de démonstration de 6 minutes](docs/demo.md).
- Le candidat évalué `9f142a4` a obtenu 4/4 cas officiels, 12/12 cas de développement, 28/28 cas synthétiques de robustesse et 106 tests unitaires réussis. Sur les 28 cas, le p95 CLI à froid est de 698 ms, avec 0 citation invalide sur 133. Les limites et le protocole sont détaillés dans le rapport.
- Le courriel de clarification des organisateurs prévoit une branche `BRANCH_<équipe>` dans le **fork**, et le dépôt du PDF complet par le canal de soumission. La copie destinée aux organisateurs contient les coordonnées de l'équipe.

## Prototype CPU de l'équipe 1demi

Sous PowerShell avec Python 3.11 et GitHub CLI, cloner la branche de l'équipe puis vérifier le prototype.

```powershell
gh repo clone mehddii/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge --no-upstream -- --branch BRANCH_1demi
Set-Location HackShield-Graduate-Hackathon-2026-Data-AI-Challenge
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt
$env:PYTHONPATH = (Resolve-Path src).Path
& $py -m pytest -q tests/unit
& $py autoresearch/start.py baseline
```

Le résultat attendu est de 12/12 cas de développement exacts. Pour traiter un dossier existant, utiliser `& $py -m vericlaim run C:\chemin\vers\bundle.json --require-manifest`.

Le fichier `bundle.json` contient les objets `claim`, `policy` et `manifest`. Le manifeste contient le même `claim_id` et les pièces avec `path`, `type`, `role`, `size_bytes` et `sha256`. Les chemins sont relatifs au dossier du dossier JSON. Les rôles pris en charge sont `repair_quote` et `damage_photo`. Le pipeline vérifie le type, la taille et l'empreinte avant d'extraire une pièce. Le contrat JSON se trouve dans `contracts/claim-manifest.schema.json`.

Pour convertir une déclaration historique qui contient `claim.attachments`, conservez le nouveau JSON à côté de l'ancien. Le mode sans `--require-manifest` reste disponible pour les anciens appels et construit le même manifeste avant l'extraction.

```powershell
& $py -m vericlaim manifest C:\chemin\vers\ancienne-declaration.json |
  Set-Content -Encoding UTF8 C:\chemin\vers\bundle.json
```

La sortie contient la décision, la lettre, l'EvidenceStore, les incidents par pièce et les états des étapes. Les extracteurs du formulaire, des devis et des SVG s'exécutent indépendamment. Chaque étape possède un délai et au plus deux tentatives en cas de panne opérationnelle. Les erreurs de validation sont rapportées dès la première tentative. Un processus séparé reçoit l'EvidenceStore pour arbitrer.

Le classement des clauses calcule la similarité cosinus avec les embeddings Qwen3 pré-calculés des clauses et des contextes structurés du produit. L'index est lié par SHA-256 au texte du contrat embarqué. Le moteur peut classer les clauses sans réseau à l'exécution. Les règles de couverture évaluent toujours les clauses applicables, quelle que soit leur place dans le classement.

Le prototype lit les devis texte, les PDF avec texte incorporé et les devis numérisés. Il contrôle les SVG du kit sans déduire de dommages de leurs légendes. [Évaluateur et superviseur](autoresearch/README.md)

Les quatre travaux Kaggle couvrent les embeddings de clauses Qwen3, le pilote VehiDE, le gel du jeu photo et l'entraînement RF-DETR Large. Le guide détaille la préparation des jobs privés sous le compte du coéquipier, les sources et les résultats du benchmark. [Guide Kaggle](research/kaggle/README.md)

## API Medium

Depuis le dépôt, avec `PYTHONPATH=src`, démarrer le serveur sur l'interface locale.

```powershell
& $py -m uvicorn vericlaim.api:app --host 127.0.0.1 --port 8000
```

Envoyer le dossier JSON comme fichier `bundle` et chaque pièce comme champ multipart `attachments`. Le nom transmis doit correspondre à son chemin dans le manifeste. Une pièce déclarée mais absente apparaît dans le résultat du pipeline, qui peut orienter le dossier vers une revue humaine. L'API retourne la décision, la lettre, les preuves et les diagnostics. Le schéma interactif est accessible sur `http://127.0.0.1:8000/docs`.

```powershell
curl.exe -F "bundle=@bundle.json" -F "attachments=@repair-estimate.pdf" http://127.0.0.1:8000/claims
```

### OCR des devis numérisés

Les pages avec texte incorporé passent directement par `pypdf`. Pour les pages image, PDFium rend la page et le mode par défaut `VERICLAIM_OCR=auto` privilégie RapidOCR sur CUDA. Si CUDA est indisponible ou si la reconnaissance GPU échoue, Tesseract traite la page sur le CPU. Installer Tesseract et les langues `eng` et `fra` sur le système. Sous Debian ou Ubuntu, les paquets sont `tesseract-ocr`, `tesseract-ocr-eng` et `tesseract-ocr-fra`. Choisir `VERICLAIM_OCR=cpu` pour une exécution CPU reproductible.

Sur une machine avec CUDA 13 et cuDNN 9, installer les dépendances GPU optionnelles et vérifier les sessions CUDA avant de lancer l'API. RapidOCR utilise les modèles multilingues PP-OCRv6 Small. Les dépendances GPU restent facultatives pour le poste de démonstration CPU.

```powershell
& $py -m pip install -r requirements-gpu.txt
& $py -c "from vericlaim.ocr import gpu_engine; assert gpu_engine() is not None, 'Le provider CUDA est indisponible'"
```

Les preuves OCR gardent leur numéro de page, le moteur et le score de lecture. Un devis numérisé doit comporter une date et un total égal au montant hors taxe plus la taxe pour permettre un paiement automatique. En cas de lecture incertaine ou de montant non corroboré, le dossier reste en revue. Le test OCR de bout en bout génère ses propres devis numérisés en français et en anglais.

Pour les devis en colonnes, l'agent rapproche un libellé reconnu de sa valeur à droite lorsqu'ils sont sur la même ligne et que l'association est unique. Les tests couvrent les dates et montants séparés ainsi que le cas de plusieurs valeurs concurrentes.

Le [banc d'évaluation OCR](research/ocr/README.md) permet à un évaluateur de mesurer séparément l'extraction GPU et CPU sur des devis réels autorisés et dépersonnalisés.

## Demarrage rapide

1. Lire [BRIEF.md](BRIEF.md), puis choisir un niveau d'ambition.
2. Prendre connaissance du contrat [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json).
3. Executer la chaine sur [data/sample-claim](data/sample-claim/).
4. Mesurer le resultat avec [EVALUATION.md](EVALUATION.md).
5. Pour noter les equipes, suivre [EVALUATOR_GUIDE.md](EVALUATOR_GUIDE.md).
6. Completer [SUBMISSION.md](SUBMISSION.md) avant la soutenance.
7. Pour le rendu, suivre le courriel de clarification des organisateurs et pousser sur la branche de votre fork. Le document [COLLABORATION.md](COLLABORATION.md) décrit les anciennes consignes du kit.
8. Pour les resultats et metriques a fournir, suivre [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md).

## Travail demande aux equipes

Construire un prototype qui transforme un dossier de sinistre automobile en decision exploitable et verifiable.

Le prototype doit au minimum :

- recevoir et valider un dossier de sinistre ;
- analyser au moins deux modalites, par exemple formulaire + image ou formulaire + document ;
- produire des conclusions structurees dans l'EvidenceStore ;
- rechercher les clauses pertinentes du contrat et citer les preuves utilisees ;
- calculer un score de risque de fraude avec des signaux explicables ;
- prendre une decision ou orienter le dossier vers une revue humaine ;
- gerer au moins un fichier manquant, une information contradictoire ou une sortie invalide ;
- fournir une demonstration, des tests et des mesures ;
- documenter les choix techniques, les limites, la latence et le cout estime.

Les equipes peuvent choisir le niveau de base, intermediaire ou avance decrit dans [BRIEF.md](BRIEF.md). Elles doivent privilegier une chaine complete et mesuree plutot qu'une couverture superficielle de toutes les modalites.

## Dataset principal recommande

Le projet recommande **VehiDE** pour l'analyse des dommages automobiles. Il contient environ 13 945 photos haute resolution et plus de 32 000 instances annotees. La page du dataset indique une licence Apache 2.0. Les instructions de telechargement reproductibles sont dans [data/vehide/README.md](data/vehide/README.md).

Les images ne sont pas incluses dans GitHub en raison de leur taille ; chaque equipe les telecharge localement.

Le pack de cas synthetiques inclut aussi des declarations, polices, clauses de contrat et resultats attendus pour tester le flux complet : [data/synthetic-dataset/README.md](data/synthetic-dataset/README.md).



## Principes non negociables

- Les donnees de demonstration sont synthetiques : ne jamais deposer de donnees personnelles reelles.
- L'arbitre ne lit que l'EvidenceStore, jamais les pieces brutes.
- Toute affirmation de decision doit citer un `evidence_id` existant.
- Une sortie invalide doit etre rejetee explicitement et rester observable.
- Les secrets restent dans un fichier `.env` local et ne sont jamais commites.

## Structure

```text
BRIEF.md                 Sujet et objectifs
ARCHITECTURE.md          Architecture cible et flux de demo
DATASETS.md              Donnees autorisees et regles de confidentialite
EVALUATION.md            Mesures et grille de notation
SUBMISSION.md            Checklist de rendu des equipes
EVALUATOR_GUIDE.md       Procedure de notation commune
contracts/               Contrats JSON de l'interface entre agents
data/sample-claim/       Dossier synthetique de demonstration
data/synthetic-dataset/  Cas, polices et contrat synthetiques
data/vehide/             Instructions pour le dataset image principal
src/vericlaim/           Pipeline CPU de traitement des dossiers
tests/unit/              Tests du pipeline
autoresearch/            Évaluateur figé, superviseur et prompts
research/kaggle/         Sources des notebooks et préparation des jobs
docs/team-handoff.md     Résultats et guide de reprise de l'équipe
```

## Services optionnels

Une implementation locale est acceptable. Les services suivants sont facultatifs : un fournisseur LLM, Supabase pour la persistance et Langfuse pour la tracabilite. Les equipes doivent documenter leurs choix et les limites de leur prototype.

## Licence des donnees

Chaque equipe doit verifier la licence des jeux de donnees externes utilises et l'indiquer dans sa presentation. Le dossier `data/sample-claim` est synthetique et fourni uniquement pour la demonstration.
