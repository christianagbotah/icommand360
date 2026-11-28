from decimal import Decimal
from unittest import TestCase
from operations.payroll_adjustment_math import validate_adjustment


class PayrollAdjustmentMathTests(TestCase):
    def test_zero_and_exact_cent_values(self):
        validate_adjustment("no_change",Decimal("0.00"),Decimal("100.00"))
        validate_adjustment("decrease",Decimal("0.10"),Decimal("0.30"),reserved_decreases=Decimal("0.20"))
        validate_adjustment("increase",Decimal("0.01"),Decimal("99999999999.98"))

    def test_reject_cumulative_decrease_and_increase_without_offsetting(self):
        with self.assertRaises(ValueError):
            validate_adjustment("decrease",Decimal("40.01"),Decimal("100"),Decimal("200"),Decimal("60"))
        with self.assertRaises(ValueError):
            validate_adjustment("increase",Decimal("0.02"),Decimal("99999999999.97"),Decimal("0.01"))
        with self.assertRaises(ValueError):
            validate_adjustment("no_change",Decimal("0"),Decimal("100"),Decimal("0"),Decimal("100.01"))

    def test_reject_malformed_direction_and_precision(self):
        for direction,amount in (("no_change",Decimal("1")),("decrease",Decimal("0")),("other",Decimal("1")),
            ("increase",Decimal("0.001")),("increase",Decimal("NaN")),("increase",Decimal("-1"))):
            with self.subTest(direction=direction,amount=amount),self.assertRaises(ValueError):
                validate_adjustment(direction,amount,Decimal("100"))
