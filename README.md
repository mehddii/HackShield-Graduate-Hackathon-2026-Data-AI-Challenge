# VeriClaim Hackathon

VeriClaim est un prototype de tri et d'arbitrage de sinistres d'assurance. Le systeme recoit un dossier de sinistre automobile et produit une decision traceable, un score de risque de fraude et un projet de lettre.

Ce depot est le kit de depart des equipes. Il contient le sujet, le perimetre recommande, les contrats d'echange, un dossier de demonstration et la grille d'evaluation.

## Prototype CPU de l'équipe 1demi

Sous PowerShell, depuis ce dépôt et avec Python 3.11 ou supérieur :

```powershell
python -m pip install -r requirements.txt
$env:PYTHONPATH = (Resolve-Path src).Path
python -m pytest -q tests/unit
python -m vericlaim run C:\chemin\vers\bundle.json --require-manifest
```

Le fichier `bundle.json` contient les objets `claim`, `policy` et `manifest`. Le manifeste contient le même `claim_id` et les pièces avec `path`, `type`, `role`, `size_bytes` et `sha256`. Les chemins sont relatifs au dossier du dossier JSON. Les rôles pris en charge sont `repair_quote` et `damage_photo`. Le pipeline vérifie le type, la taille et l'empreinte avant d'extraire une pièce. Le contrat JSON se trouve dans `contracts/claim-manifest.schema.json`.

Pour convertir une déclaration historique qui contient `claim.attachments`, conservez le nouveau JSON à côté de l'ancien. Le mode sans `--require-manifest` reste disponible pour les anciens appels et construit le même manifeste avant l'extraction.

```powershell
python -m vericlaim manifest C:\chemin\vers\ancienne-declaration.json |
  Set-Content -Encoding UTF8 C:\chemin\vers\bundle.json
```

La sortie contient la décision, la lettre, l'EvidenceStore, les incidents par pièce et les états des étapes. Les extracteurs du formulaire, des devis et des SVG s'exécutent indépendamment. Chaque étape possède un délai et au plus deux tentatives en cas de panne opérationnelle. Les erreurs de validation sont rapportées dès la première tentative. Un processus séparé reçoit l'EvidenceStore pour arbitrer.

Le classement des clauses calcule la similarité cosinus avec les embeddings Qwen3 pré-calculés des clauses et des contextes structurés du produit. L'index est lié par SHA-256 au texte du contrat embarqué. Le moteur peut classer les clauses sans réseau à l'exécution. Les règles de couverture évaluent toujours les clauses applicables, quelle que soit leur place dans le classement.

La démo lit les devis texte ou les PDF avec texte incorporé. Elle contrôle les SVG du kit sans déduire de dommages de leurs légendes. Le benchmark et le superviseur Windows résident à côté de ce dépôt dans le dossier `autoresearch` du workspace.

Le pilote GPU VehiDE est reproductible avec la CLI Kaggle depuis le dépôt.

```powershell
kaggle kernels push -p research/kaggle --accelerator NvidiaTeslaT4 --timeout 600
kaggle kernels status ibrahimtanjaoui/hackshield-vehide-gpu-pilot
```

Le pilote privé entraîne un petit modèle de localisation sur les images annotées de VehiDE. Il exporte les mesures IoU agrégées, avec une comparaison à un cadre de référence constant. Les règles de décision d'assurance utilisent uniquement les données et citations validées par la chaîne CPU.

Le banc photo RF-DETR utilise 768 images d'entraînement, 128 de validation et 320 de test issues de VehiDE. Les groupes de prises de vue et les empreintes des fichiers sont disjoints entre les ensembles. Le script vérifie le SHA-256 du manifeste et ne prépare le dossier de test qu'après la sélection du checkpoint sur la validation. Le premier entraînement ajuste RF-DETR Large pendant trois époques sur un GPU Tesla T4.

```powershell
kaggle kernels push -p research/kaggle/freeze_photos --timeout 600
kaggle kernels status ibrahimtanjaoui/hackshield-vehide-photo-freeze
# Attendre le statut COMPLETE avant de lancer l'entraînement.
kaggle kernels push -p research/kaggle/train_rfdetr --accelerator NvidiaTeslaT4 --timeout 2100
kaggle kernels status ibrahimtanjaoui/hackshield-vehide-rfdetr-large
```

Le script d'entraînement utilise le manifeste correspondant à `research/kaggle/train_rfdetr/photo-freeze-summary.json`. Le résultat attendu fournit les métriques COCO du test et l'empreinte du checkpoint entraîné.

## Demarrage rapide

1. Lire [BRIEF.md](BRIEF.md), puis choisir un niveau d'ambition.
2. Prendre connaissance du contrat [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json).
3. Executer la chaine sur [data/sample-claim](data/sample-claim/).
4. Mesurer le resultat avec [EVALUATION.md](EVALUATION.md).
5. Pour noter les equipes, suivre [EVALUATOR_GUIDE.md](EVALUATOR_GUIDE.md).
6. Completer [SUBMISSION.md](SUBMISSION.md) avant la soutenance.
7. Pour le workflow des branches et les acces directs, suivre [COLLABORATION.md](COLLABORATION.md).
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
```

## Services optionnels

Une implementation locale est acceptable. Les services suivants sont facultatifs : un fournisseur LLM, Supabase pour la persistance et Langfuse pour la tracabilite. Les equipes doivent documenter leurs choix et les limites de leur prototype.

## Licence des donnees

Chaque equipe doit verifier la licence des jeux de donnees externes utilises et l'indiquer dans sa presentation. Le dossier `data/sample-claim` est synthetique et fourni uniquement pour la demonstration.
