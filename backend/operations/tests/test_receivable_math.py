from decimal import Decimal
from unittest import TestCase
from operations.receivable_math import parse_outstanding, recorded_balance


class ReceivableMathTests(TestCase):
    def test_exact_balances(self):
        for subtotal, tax, total, paid, expected in (
            ('100', '15', '115', '25', '90'),
            ('0.10', '0.20', '0.30', '0.29', '0.01'),
            ('100', '0', '100', '100', '0'),
            ('9999999999999.99', '0', '9999999999999.99', '0', '9999999999999.99'),
        ):
            with self.subTest(total=total, paid=paid):
                self.assertEqual(recorded_balance(*map(Decimal, (subtotal, tax, total, paid))), Decimal(expected))

    def test_inconsistent_records(self):
        for values in (
            ('100', '15', '114', '25'), ('100', '15', '115', '116'),
            ('100', '0', '100', '-1'), ('100', '-1', '99', '0'),
            ('0', '0', '0', '0'), ('100', '0', '100', '0.001'),
            ('NaN', '0', '100', '0'), ('100', '0', '100', 'Infinity'),
            ('10000000000000', '0', '10000000000000', '0'),
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                recorded_balance(*map(Decimal, values))
        with self.assertRaises(ValueError):
            recorded_balance(100, Decimal('0'), Decimal('100'), Decimal('0'))

    def test_review_amount_parser(self):
        self.assertEqual(parse_outstanding('750.0'), Decimal('750.00'))
        for value in ('0', '-1', '+1', '1e2', '1.001', '1_00', ' 1', '١', 'NaN', 'Infinity', '10000000000000', 1, True, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_outstanding(value)
