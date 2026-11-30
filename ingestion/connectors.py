"""Research-only connectors. No execution endpoints or guessed symbol mappings."""
import requests
import os
import re
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from cot.services import DATASETS, CFTCClient


class BaseMarketDataConnector:
    """Research-only connector contract; never exposes order/execution operations."""

    def check_connection(self):
        raise NotImplementedError

    def validate_credentials(self):
        raise NotImplementedError

    def fetch_latest(self, **kwargs):
        raise NotImplementedError

    def fetch_historical(self, **kwargs):
        raise NotImplementedError

    def normalize(self, rows):
        return rows

    def validate(self, rows):
        if not isinstance(rows, list):
            raise ValueError('Connector payload must be a list')
        return rows

    def save(self, rows, **kwargs):
        raise NotImplementedError

    def get_status(self):
        raise NotImplementedError


class CFTCConnector(BaseMarketDataConnector):
    def __init__(self, dataset='legacy', session=None):
        if dataset not in DATASETS:
            raise ValueError('Unsupported CFTC dataset')
        self.dataset = dataset
        self.code = DATASETS[dataset][1]
        self.endpoint = f'{CFTCClient.base_url}/{self.code}.json'
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': settings.CFTC_USER_AGENT, 'Accept': 'application/json'})
        self.session.mount('https://', HTTPAdapter(max_retries=Retry(
            total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=['GET'], respect_retry_after_header=True)))

    def validate_credentials(self):
        return True  # Public endpoint; no token required.

    def check_connection(self):
        return bool(self.fetch_latest(limit=1))

    def fetch_latest(self, limit=100):
        return self.fetch_historical(limit=limit)

    def fetch_historical(self, *, since=None, limit=100, market=None):
        from datetime import date
        if limit <= 0:
            raise ValueError('limit must be positive')
        page_size = min(settings.CFTC_API_PAGE_SIZE, 5000)
        params = {'$limit': min(limit, page_size), '$offset': 0,
                  '$order': 'report_date_as_yyyy_mm_dd DESC, cftc_contract_market_code ASC, :id ASC'}
        filters = []
        if since:
            since = date.fromisoformat(str(since))
            filters.append(f"report_date_as_yyyy_mm_dd >= '{since.isoformat()}T00:00:00'")
        if market:
            if not re.fullmatch(r'[A-Za-z0-9]{1,12}', market):
                raise ValueError('Invalid CFTC market code')
            filters.append(f"cftc_contract_market_code = '{market}'")
        if filters:
            params['$where'] = ' AND '.join(filters)
        rows = []
        while len(rows) < limit:
            params['$limit'] = min(page_size, limit - len(rows))
            response = self.session.get(self.endpoint, params=dict(params), timeout=(10, settings.CFTC_API_TIMEOUT_SECONDS))
            response.raise_for_status()
            page = response.json()
            if not isinstance(page, list) or any(not isinstance(row, dict) for row in page):
                raise ValueError('Expected CFTC JSON rows')
            rows.extend(page)
            if len(page) < params['$limit']:
                break
            params['$offset'] += len(page)
        return rows

    def get_status(self):
        return {'status': 'public_access', 'endpoint': self.endpoint,
                'license': 'CFTC public data / U.S. Government work', 'scope': 'futures_only'}

    def normalize(self, rows):
        return rows

    def validate(self, rows):
        rows = super().validate(rows)
        if any(not row.get('cftc_contract_market_code') for row in rows):
            raise ValueError('CFTC rows require explicit market codes')
        return rows

    def save(self, rows, **kwargs):
        from .service import collect
        self.fetch_historical = lambda **ignored: rows
        return collect(self.dataset, connector=self, **kwargs)


class PendingConnector(BaseMarketDataConnector):
    env_key = None

    def _configured(self):
        return bool(self.env_key and os.getenv(self.env_key))

    def get_status(self):
        return {'status': 'configured' if self._configured() else 'not_configured', 'endpoint': self.endpoint,
                'license': 'Commercial/account agreement required; not verified'}

    def validate_credentials(self):
        return False

    def check_connection(self):
        return False

    def fetch_latest(self, **kwargs):
        raise RuntimeError('Source requires verified data entitlement and configuration')

    fetch_historical = fetch_latest


class BarchartConnector(PendingConnector):
    endpoint = 'https://ondemand.websol.barchart.com/getHistory.json'
    env_key = 'BARCHART_API_KEY'


class OANDAConnector(PendingConnector):
    endpoint = 'https://api-fxpractice.oanda.com/v3/instruments/{instrument}/candles'
    env_key = 'OANDA_ACCESS_TOKEN'
