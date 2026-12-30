def execution_counts(details: list[dict]) -> dict[str, int]:
    counts = dict(evaluated=0, eligible=0, applied=0, skipped=0, failed=0)
    for detail in details:
        if (detail.get('execution_identity') or {}).get('disposition') == 'replayed':
            counts['skipped'] += 1
            continue
        signal = detail.get('signal')
        execution = detail.get('execution') or {}
        counts['evaluated'] += signal in ('BUY', 'SELL', 'HOLD')
        counts['eligible'] += signal in ('BUY', 'SELL')
        if execution.get('applied') and execution.get('status') == 'APPLIED':
            counts['applied'] += 1
        elif execution.get('status') == 'SKIPPED':
            counts['skipped'] += 1
        else:
            counts['failed'] += 1
    return counts


def execution_status(counts: dict[str, int]) -> str:
    if counts['failed']:
        return 'partial' if counts['applied'] or counts['skipped'] else 'failed'
    return 'completed'
