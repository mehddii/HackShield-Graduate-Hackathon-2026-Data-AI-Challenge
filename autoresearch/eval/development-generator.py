"""Build the pinned public acceptance and independent synthetic development data."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1] / 'HackShield-Graduate-Hackathon-2026-Data-AI-Challenge'
KIT = '0209b9e4236378977a51bbbd55dc120bc129a570'
FILES = (
    'contracts/evidence-store.schema.json',
    'data/synthetic-dataset/claims.json',
    'data/synthetic-dataset/policies.json',
    'data/synthetic-dataset/expected-results.json',
    'data/synthetic-dataset/contracts/auto-policy-synthetic.md',
    'data/sample-claim/repair-estimate.txt',
    'data/sample-claim/damage-left-side.svg',
    'data/sample-claim/damage-front-bumper.svg',
    'data/sample-claim/damage-rear-view.svg',
)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def development_cases():
    # Independently authored groups. The same group is never assigned to another split.
    standard = dict(policy_id='DEV-AUTO', effective_from='2025-03-01',
                    effective_to='2025-10-31', coverage=['collision_damage'], deductible_eur='120')
    specs = [
        ('ordinary', '2025-05-10', 'collision', '800', '800', '2025-05-11', 'covered', 'automatic', '680'),
        ('start', '2025-03-01', 'collision', '900', '900', '2025-03-04', 'covered', 'automatic', '780'),
        ('end', '2025-10-31', 'collision', '760', '760', '2025-11-02', 'covered', 'automatic', '640'),
        ('old', '2025-02-28', 'collision', '500', '500', '2025-03-02', 'not_covered', 'automatic', None),
        ('no-date', None, 'collision', '700', '700', '2025-06-06', 'undetermined', 'human_review', None),
        ('missing', '2025-06-03', 'collision', '600', None, None, 'undetermined', 'human_review', None),
        ('excluded', '2025-07-07', 'mechanical_failure', '610', None, None, 'not_covered', 'automatic', None),
        ('conflict', '2025-08-05', 'collision', '2500', '900', '2025-08-02', 'undetermined', 'fraud_review', None),
        ('deductible', '2025-09-05', 'collision', '75', '75', '2025-09-06', 'covered', 'automatic', '0'),
        ('fractional', '2025-09-05', 'collision', '220.125', '220.125', '2025-09-07', 'covered', 'automatic', '100.13'),
        ('grouped-fr', '2025-04-10', 'collision', '1234.56', '1 234,56', '2025-04-11', 'covered', 'automatic', '1114.56'),
        ('split-tax', '2025-07-03', 'collision', '480', '480', '2025-07-05', 'covered', 'automatic', '360'),
    ]
    cases = []
    for name, date, kind, amount, quote, quote_date, decision, route, payout in specs:
        quote_text = f'Montant total TTC: {quote} EUR\nDate du devis: {quote_date}\n' if quote is not None else None
        if name == 'split-tax':
            quote_text = 'Total HT: 400 EUR\nTVA: 80 EUR\nTotal TTC: 480 EUR\nDate du devis: 2025-07-05\n'
        facts = {'ev-form-type': kind, 'ev-form-amount': amount}
        if date:
            facts['ev-form-date'] = date
        if quote:
            facts.update({'ev-quote-amount': '1234.56' if name == 'grouped-fr' else quote,
                          'ev-quote-date': quote_date})
        cases.append({'group': f'independent-{name}', 'claim': {'claim_id': f'DEV-{name}',
                      'incident': {'date': date, 'type': kind}, 'estimated_amount_eur': amount},
                      'policy': standard, 'quote': quote_text,
                      'expected': {'decision': decision, 'route': route, 'amount': payout}, 'facts': facts})
    return cases


def main():
    manifest = ROOT / 'freeze.json'
    if manifest.exists():
        raise SystemExit('Freeze already exists. Use a new protocol directory for revisions.')
    for name in FILES:
        path = ROOT / 'kit' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(subprocess.check_output(['git', '-C', str(REPO), 'show', f'{KIT}:{name}']))
    cases = development_cases()
    write_json(ROOT / 'development.json', cases)
    shutil.copyfile(Path(__file__), ROOT / 'development-generator.py')
    files = [f'kit/{name}' for name in FILES] + ['development.json', 'development-generator.py']
    write_json(manifest, {'kit_commit': KIT, 'entry_point': 'python -m vericlaim',
                          'split_method': 'Independent handwritten dev groups; pinned public cases for acceptance only',
                          'development_groups': [case['group'] for case in cases],
                          'holdout': 'Reviewer-owned final split pending',
                          'official_overlays': {'CLM-SYN-001': {'amount': '1550'}},
                          'regressions': ['missing-quote', 'excluded-missing-quote', 'unreadable',
                                          'unknown-vs-outside-period', 'invalid-citations', 'replay', 'blind'],
                          'scoring': 'Exact decision, route, review flag and Decimal amount; material fact and source checks',
                          'promotion': 'Six passing gates, fixed denominators, no regressing count, at least one improved count',
                          'sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in files}})


if __name__ == '__main__':
    main()
