from datetime import date
from decimal import Decimal
from unittest import TestCase
from operations.contract_billing_math import billing_month, draft_number, quote, MAX


class ContractBillingMathTests(TestCase):
    def test_closed_month_bounds_across_year_and_leap_year(self):
        today=date(2024,3,1)
        self.assertEqual(billing_month('2024-02',today),(date(2024,2,1),date(2024,2,29)))
        self.assertEqual(billing_month('2023-03',today)[0],date(2023,3,1))
        self.assertEqual(billing_month('2023-12',today)[1],date(2023,12,31))
        for value in ('2024-03','2024-04','2023-02','2024-2','2024-13','2024-00',None):
            with self.subTest(value=value),self.assertRaises(ValueError):billing_month(value,today)

    def test_deterministic_number_and_validation(self):
        self.assertEqual(draft_number(15,date(2024,2,1)),'SYS-CI-15-202402')
        for value in (0,True,-1,2**63):
            with self.assertRaises(ValueError):draft_number(value,date(2024,2,1))
        with self.assertRaises(ValueError):draft_number(1,date(2024,2,2))

    def test_exact_tax_is_explicit_and_never_inferred(self):
        self.assertEqual(quote(Decimal('0.10'),'0.20','GHS'),tuple(map(Decimal,('0.10','0.20','0.30'))))
        self.assertEqual(quote(MAX,'0','GHS'),(MAX,Decimal('0.00'),MAX))
        for value in ('','-1','1e2','1.001','NaN',1,None):
            with self.assertRaises(ValueError):quote(Decimal('100'),value,'GHS')
        for subtotal in (Decimal('0'),Decimal('NaN'),Decimal('0.001'),MAX+Decimal('0.01')):
            with self.assertRaises(ValueError):quote(subtotal,'0','GHS')
        with self.assertRaises(ValueError):quote(MAX,'0.01','GHS')
        with self.assertRaises(ValueError):quote(Decimal('100'),'0','USD')
