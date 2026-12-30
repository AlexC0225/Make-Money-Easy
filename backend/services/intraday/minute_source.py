"""Bounded read-only historical minute requests; no daily fallback or retries."""

import json

import requests


class MinuteSourceError(Exception):
    def __init__(self, code, reason, *, permission_missing=False, retryable=False):
        super().__init__(reason)
        self.code = code
        self.permission_missing = permission_missing
        self.retryable = retryable


class FugleMinuteSource:
    def __init__(self, api_key):
        self.api_key = api_key

    def fetch(self, code, day):
        try:
            response = requests.get(
                f'https://api.fugle.tw/marketdata/v1.0/stock/historical/candles/{code}',
                params={'from': day.isoformat(), 'to': day.isoformat(), 'timeframe': '1',
                        'fields': 'open,high,low,close,volume', 'sort': 'asc'},
                headers={'X-API-KEY': self.api_key.get_secret_value()},
                timeout=(3, 10), allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise MinuteSourceError('source_unavailable', '來源連線未完成，未取得可驗證樣本。', retryable=True) from exc
        # Never reflect provider error bodies; they can contain account details.
        if response.status_code in (401, 403):
            raise MinuteSourceError('source_access_denied', '來源拒絕存取，請確認帳戶行情權限。', permission_missing=True)
        if response.status_code == 429:
            raise MinuteSourceError('source_rate_limited', '來源限流，停止本次請求；稍後可重試。', retryable=True)
        if response.status_code == 404:
            raise MinuteSourceError('source_data_missing', '此股票日期沒有可取得的分鐘樣本。')
        if response.status_code != 200:
            raise MinuteSourceError('source_unavailable', '來源未提供成功回應，停止本次請求。', retryable=True)
        try:
            payload = response.json()
            # JSON decoders can turn finite-looking literals such as 1e400 into
            # infinity. Reject rather than rewrite source values for storage.
            json.dumps(payload, allow_nan=False)
            return payload
        except (TypeError, ValueError) as exc:
            raise MinuteSourceError('source_invalid_response', '來源回應不是有效行情格式。') from exc
