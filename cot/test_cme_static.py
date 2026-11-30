from datetime import date
from decimal import Decimal

from django.test import TestCase

from .cme_static import parse_cme_static_report, _values


class CFTCStaticCMEParserTests(TestCase):
    def test_thousands_and_signed_changes_are_distinct(self):
        self.assertEqual(_values('1,234 -12 +25 .'), [Decimal('1234'), Decimal('-12'), Decimal('25'), None])

    def test_parses_cme_block_and_preserves_missing_values(self):
        text = """TEST INDEX - CHICAGO MERCANTILE EXCHANGE                 Code-123456
FUTURES ONLY POSITIONS AS OF 10/13/26
--------------------------------------------------------------| NONREPORTABLE
      NON-COMMERCIAL      |   COMMERCIAL    |      TOTAL      |   POSITIONS
--------------------------|-----------------|-----------------|-----------------
    (CONTRACTS OF 25 METRIC TONS)                               OPEN INTEREST:       1,234
COMMITMENTS
          10       20        3       40       50       53       73        0        1
CHANGES FROM 10/06/26 (CHANGE IN OPEN INTEREST:          12)
           1        2        .        4        5        6        7        8        9
PERCENT OF OPEN INTEREST FOR EACH CATEGORY OF TRADERS
         0.8      1.6      0.2      3.2      4.0      4.3      5.9      0.0      0.1
NUMBER OF TRADERS IN EACH CATEGORY (TOTAL TRADERS:       10)
           1        2        3        4        5        6        7
Updated October 16, 2026
"""
        rows, published = parse_cme_static_report(text)
        self.assertEqual(published, date(2026, 10, 16))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["market_code"], "123456")
        self.assertEqual(rows[0]["report_date"], date(2026, 10, 13))
        self.assertEqual(rows[0]["open_interest"], Decimal("1234"))
        self.assertEqual(rows[0]["change_in_open_interest"], Decimal("12"))
        self.assertIsNone(rows[0]["changes"][2])
        self.assertEqual(rows[0]["noncommercial_long"], Decimal("10"))
        self.assertEqual(rows[0]["commercial_short"], Decimal("50"))
