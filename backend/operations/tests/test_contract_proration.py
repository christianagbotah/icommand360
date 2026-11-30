from datetime import date
from decimal import Decimal
from unittest import TestCase
from operations.contract_proration import service_subtotal

class ProrationTests(TestCase):
    def test_leap(self):
        self.assertEqual(service_subtotal(Decimal('1000'),date(2024,2,1),date(2024,2,29),date(2024,2,15),date(2024,3,1),date(2024,2,14),'calendar_days')[-1],Decimal('517.24'))
    def test_full(self):
        self.assertEqual(service_subtotal(Decimal('1000'),date(2024,2,1),date(2024,2,29),date(2024,2,1),date(2024,3,1),date(2024,2,1),'full_month')[-1],Decimal('1000.00'))
    def test_refusal(self):
        for basis in ('full_month','other'):
            with self.assertRaises(ValueError):service_subtotal(Decimal('1000'),date(2024,2,1),date(2024,2,29),date(2024,2,15),date(2024,3,1),date(2024,2,14),basis)
    def test_no_overlap(self):
        with self.assertRaises(ValueError):service_subtotal(Decimal('1000'),date(2024,2,1),date(2024,2,29),date(2024,3,1),date(2024,3,31),date(2024,3,1),'calendar_days')
