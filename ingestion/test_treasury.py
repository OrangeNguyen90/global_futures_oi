from datetime import date
from unittest.mock import MagicMock, Mock

from django.test import TestCase

from cot.models import DataSource
from .models import CollectionJob, TreasuryYieldObservation
from .treasury import collect_year, parse_feed


def feed(value='4.5', extra='', day='2025-01-02'):
    return f'''<?xml version="1.0" encoding="utf-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom"
          xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
          xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
      <entry><updated>2025-01-03T12:00:00Z</updated><content type="application/xml"><m:properties>
        <d:NEW_DATE>{day}T00:00:00</d:NEW_DATE><d:BC_2YEAR>{value}</d:BC_2YEAR>
        <d:BC_10YEAR>4.7</d:BC_10YEAR>{extra}
      </m:properties></content></entry></feed>'''.encode()


def mock_session(payload):
    response = MagicMock()
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    response.iter_content.return_value = [payload]
    session = Mock()
    session.get.return_value = response
    return session


class TreasuryTests(TestCase):
    def test_parses_tenors_and_missing_values_without_fabricating_a_release(self):
        rows = parse_feed(feed(extra='<d:BC_30YEAR m:null="true"/>'), year=2025)
        self.assertEqual({r['series_code'] for r in rows}, {'BC_2YEAR', 'BC_10YEAR'})
        self.assertEqual(rows[0]['observation_date'], date(2025, 1, 2))
        self.assertNotIn('publication_timestamp', rows[0])

    def test_rejects_invalid_values_dates_and_unsafe_xml(self):
        for payload in (feed('NaN'), feed('4', day='2024-01-02'),
                        feed('4', extra='<d:BC_2YEAR>5</d:BC_2YEAR>'),
                        b'<!DOCTYPE feed [<!ENTITY x "oops">]><feed/>' ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse_feed(payload, year=2025)

    def test_ingestion_is_idempotent_and_preserves_observed_revisions(self):
        first = collect_year(2025, license_reference='fixture only', session=mock_session(feed()))
        second = collect_year(2025, license_reference='fixture only', session=mock_session(feed()))
        changed = collect_year(2025, license_reference='fixture only', session=mock_session(feed('4.6')))
        self.assertEqual((first.created, second.created, changed.created), (2, 0, 1))
        self.assertEqual(list(TreasuryYieldObservation.objects.filter(series_code='BC_2YEAR')
                              .order_by('revision').values_list('revision', flat=True)), [1, 2])
        self.assertFalse(TreasuryYieldObservation.objects.filter(publication_timestamp__isnull=False).exists())
        self.assertEqual(DataSource.objects.get().metadata['publication_timestamp'], 'unknown')
        self.assertEqual(first.input_metadata['license_reference'], 'fixture only')

    def test_invalid_response_records_failed_job_without_partial_observations(self):
        with self.assertRaises(ValueError):
            collect_year(2025, license_reference='fixture only', session=mock_session(feed('NaN')))
        self.assertEqual(CollectionJob.objects.get().status, 'failed')
        self.assertFalse(TreasuryYieldObservation.objects.exists())

    def test_saving_requires_documented_rights(self):
        with self.assertRaisesRegex(ValueError, 'rights reference'):
            collect_year(2025, license_reference='', session=mock_session(feed()))
        self.assertFalse(DataSource.objects.exists())
