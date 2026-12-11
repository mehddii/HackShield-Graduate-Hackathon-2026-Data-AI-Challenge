# Démonstration Cerno en 6 minutes

[Préparer FastAPI et Cerno](../README.md#démarrage-de-cerno) et garder le [rapport d'évaluation JSON](../results/stress-summary.json) accessible. Pour les quatre dossiers officiels, consulter [les sorties vérifiées](../results/demo-results.json) et les captures du [rapport](report/Cerno-HackShield-1demi-FR.pdf).

| Temps | À montrer | Résultat attendu |
| --- | --- | --- |
| 0:00–0:45 | Ouvrir **New claim**, repérer les champs d'incident et de police et le dépôt du devis. | Le formulaire construit le dossier et le manifeste. |
| 0:45–2:15 | Cliquer sur **Run scanned PDF sample**, puis sur la citation du montant. | 835 EUR, page du devis, moteur OCR et diagnostics visibles. |
| 2:15–3:15 | Présenter les quatre cas officiels et afficher le cas de revue fraude. | Accord de 1 550 EUR, revue pour pièce manquante, revue fraude pour contradictions et refus pour panne mécanique. |
| 3:15–4:15 | Cliquer sur **Remove repair estimate and rerun**. | La première décision reste visible, la seconde est envoyée en revue sans paiement. |
| 4:15–5:15 | Importer le résumé dans **Evaluation**. | 28/28 cas de robustesse, taux de revue, matrice de confusion, latence et taux de citation invalide. |
| 5:15–6:00 | Montrer l'EvidenceStore et les contrôles de diffusion. | Expliquer le rejet des citations inventées, la séparation des pièces et de l'arbitre, et le périmètre synthétique des mesures. |

Le cas PDF requiert un moteur OCR opérationnel. **Run sample claim** exécute un devis texte sans ce prérequis.
