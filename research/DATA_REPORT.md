# Data report for the CPU baseline

| Source | Role | Inspection and size |
| --- | --- | --- |
| Public kit at `0209b9e4236378977a51bbbd55dc120bc129a570` | Official acceptance | Four JSON claims, four policy records and five clauses. The acceptance labels stay in the evaluator. |
| Public demonstration bundle | Integration | One JSON form, one shared text quote and three annotated SVGs. Treat SVG readability as integration evidence. |
| Independent synthetic scenarios | Development | Twelve groups and 55 labeled material facts. The cases cover policy bounds, missing evidence, cross-source contradictions and quoted amounts. |
| VehiDE | Later vision track | Kaggle CLI returned train and validation annotation filenames and a sample image path. Image and annotation contents were outside this CPU setup. |
| External secondary datasets, real customer inputs and reviewer holdout | Outside the available data | No secondary files or approved customer inputs were present. The final holdout belongs to the reviewer and awaits provisioning. |

The four official incident dates and types parse as supplied. Three fixtures reference the same repair estimate. A reused file is evidence of fixture construction. It carries no fraud meaning on its own. The SVG captions disclose damage answers and have no value for evaluating photo recognition.

Use incident type, date, policy period, quote total and quote date with source evidence and explicit missingness. Group derivatives with their originating scenario. IDs support joins and provenance. Labels, post-decision fields and filenames stay out of prediction logic. Audio, actual damage photographs, OCR and independent holdout results are outside the baseline measurements.

Reproduce the inventory from the pinned files under `autoresearch/eval/kit`, the independent groups in `development.json`, and Kaggle CLI's `datasets files` and `datasets metadata` commands.
