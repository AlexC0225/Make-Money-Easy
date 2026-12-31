"""Personal theses are local notes. Market data and order ledgers never own them."""
from datetime import datetime, timezone
from decimal import Decimal
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.core.storage import write_private_json
from backend.services.portfolio import personal_assets as assets


class Plan(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    reasons: list[Literal['基本面', '產業', '事件', '動能', '技術面', '其他']] = Field(max_length=6)
    thesis: str = Field(max_length=600)
    review: str = Field(max_length=300)
    invalidation: str = Field(max_length=300)
    response: Literal['exit', 'trim', 'hold'] | None = None
    exit_rule: Literal['low10', 'low20', 'sma200'] | None = None


class Holding(BaseModel):
    model_config = ConfigDict(extra='forbid')
    owner: Literal['CCC', 'YA']
    currency: Literal['TWD', 'USD']
    symbol: str = Field(min_length=1, max_length=16)


class Update(Holding):
    imported_at: str = Field(max_length=64)
    version: str | None = Field(max_length=64)
    plan: Plan


class Changed(Exception):
    pass


def key(owner, position):
    return f"{owner}:{position['currency']}:{position['symbol']}"


def _path():
    return assets.SNAPSHOT_PATH.with_name('holding-plans.json')


def _read():
    try:
        rows = json.loads(_path().read_text(encoding='utf-8'))
        if not isinstance(rows, dict):
            raise ValueError
        for entry in rows.values():
            if not isinstance(entry, dict) or not isinstance(entry.get('history', []), list):
                raise ValueError
            for revision in [entry, *entry.get('history', [])]:
                Plan.model_validate(revision['plan'])
                assets._timestamp(revision['version'])
        return rows
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError) as exc:
        raise assets.AssetError('持有計畫檔案無法讀取，保留原檔。') from exc


def _latest(entry):
    return dict(version=entry['version'], plan=entry['plan'])


def history(holding: Holding):
    with assets._writer():
        entry = _read().get(key(holding.owner, holding.model_dump()))
    if not entry:
        return []
    return [_latest(entry), *map(_latest, reversed(entry.get('history', [])))]


def _active_plans(snapshot, rows):
    # A new position following an observed zero should never inherit an old decision.
    rows = {code: _latest(entry) for code, entry in rows.items()}
    remaining = set(rows)
    for point in reversed(snapshot.get('_share_history', [])):
        if not remaining:
            break
        for owner, positions in point['positions'].items():
            for position in positions:
                code = key(owner, position)
                if code not in remaining:
                    continue
                if point['imported_at'] <= rows[code]['version']:
                    remaining.remove(code)
                elif Decimal(position['shares']) == 0:
                    rows.pop(code)
                    remaining.remove(code)
    return rows


def current(*, allow_unavailable=False):
    with assets._writer():
        snapshot = assets._read_snapshot()
        if not snapshot:
            return None, {}
        try:
            return snapshot, _active_plans(snapshot, _read())
        except (OSError, assets.AssetError):
            if allow_unavailable:
                return snapshot, None
            raise


def save(update: Update):
    with assets._writer():
        snapshot = assets._read_snapshot()
        if not snapshot or snapshot['imported_at'] != update.imported_at:
            raise Changed
        code = key(update.owner, update.model_dump())
        held = snapshot['summaries'][update.owner]['positions']
        if not any(key(update.owner, p) == code for p in held):
            raise Changed
        rows = _read()
        active = _active_plans(snapshot, rows)
        if active.get(code, {}).get('version') != update.version:
            raise Changed
        plan = update.plan.model_dump(exclude_none=True)
        # Old editors don't know this field. Only an explicit null cancels a confirmed rule.
        if 'exit_rule' not in update.plan.model_fields_set and code in active:
            rule = active[code]['plan'].get('exit_rule')
            if rule:
                plan['exit_rule'] = rule
        revisions = []
        if code in rows:
            revisions = [*rows[code].get('history', []), _latest(rows[code])]
        rows[code] = dict(plan=plan, version=datetime.now(timezone.utc).isoformat(), history=revisions)
        write_private_json(_path(), rows)
        return _latest(rows[code])
