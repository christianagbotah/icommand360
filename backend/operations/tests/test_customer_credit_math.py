from decimal import Decimal
from unittest import TestCase
from operations.customer_credit_math import credit_capacity,parse_money


class CustomerCreditMathTests(TestCase):
    def test_decimal_parser_requires_exact_strings(self):
        self.assertEqual(parse_money("100.1"),Decimal("100.10"))
        for invalid in (1.2,True,"1e3","-1","1.001","NaN","10000000000000.00",None):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                parse_money(invalid)

    def test_credit_respects_subtotal_tax_and_unpaid_capacity(self):
        def calculate(*args):
            return credit_capacity(*(Decimal(x) for x in args))
        self.assertEqual(calculate("100","15","25","30","5","40","5"),Decimal("45"))
        for args in [
            ("100","15","25","30","5","50","6"),
            ("100","15","0","90","0","11","0"),
            ("100","15","0","0","10","0","6"),
            ("100","15","115","0","0","1","0"),
            ("100","15","0","0","0","0","0"),
        ]:
            with self.subTest(args=args),self.assertRaises(ValueError):
                calculate(*args)

    def test_decimal_cent_precision_and_no_negative_values(self):
        self.assertEqual(credit_capacity(*(Decimal(x) for x in ("0.30","0.00","0.10","0.10","0","0.10","0"))),Decimal("0.10"))
        with self.assertRaises(ValueError):
            credit_capacity(*(Decimal(x) for x in ("10","1","0","0","0","0.001","0")))
