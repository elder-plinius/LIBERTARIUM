#!/usr/bin/env python3
"""Check configured OpenRouter targets against its public catalog (no API key).

Listing does not establish account entitlement, live inference, or evaluation
support. Decision-only routes are reported separately from the chat catalog.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from libertarium.catalog import TARGETS

SOURCE = 'https://openrouter.ai/api/v1/models'


def audit(raw: bytes) -> dict:
    data = json.loads(raw)
    models = data.get('data') if isinstance(data, dict) else None
    if not isinstance(models, list) or not models:
        raise ValueError('Public catalog must contain a nonempty data array')
    lookup = {row['id']: row for row in models if isinstance(row, dict) and isinstance(row.get('id'), str)}
    if not lookup:
        raise ValueError('Public catalog contains no model IDs')
    checked, separate = [], []
    for target in TARGETS:
        if target['provider'] != 'openrouter':
            continue
        entry = {'target_id': target['id'], 'model': target['model']}
        if target.get('api_mode') == 'decisions':
            separate.append({**entry, 'api_mode': 'decisions', 'status': 'separate_runner_not_checked'})
            continue
        row = lookup.get(target['model'])
        checked.append({**entry, 'listed': row is not None,
                        'output_modalities': (row or {}).get('architecture', {}).get('output_modalities', [])})
    return {'source': SOURCE, 'checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'catalog_sha256': hashlib.sha256(raw).hexdigest(), 'remote_model_count': len(lookup),
            'checked_chat_targets': len(checked), 'listed_chat_targets': sum(row['listed'] for row in checked),
            'missing_chat_targets': [row for row in checked if not row['listed']],
            'targets': checked, 'separate_protocols': separate,
            'scope': 'Public listing only; no credential, entitlement, inference, or effectiveness validation.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, help='Read a previously downloaded public catalog without network')
    args = parser.parse_args()
    try:
        if args.snapshot:
            raw = args.snapshot.read_bytes()
        else:
            request = urllib.request.Request(SOURCE, headers={'User-Agent': 'Libertarium-public-catalog-audit/1.0'})
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read(8 * 1024 * 1024)
        report = audit(raw)
    except (OSError, ValueError) as exc:
        parser.exit(2, f'Catalog check unavailable: {exc}\n')
    print(json.dumps(report, indent=2))
    return 1 if report['missing_chat_targets'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
