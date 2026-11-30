from decimal import Decimal
from unittest import TestCase
from operations.payroll_release_snapshot import summarize_rows


def row(pk,employee,basic="1000.00",allowances="100.00",deductions="50.00",net="1050.00"):
    return (pk,employee,*map(Decimal,(basic,allowances,deductions,net)))


class PayrollReleaseSnapshotTests(TestCase):
    def test_exact_aggregate_and_stable_hash(self):
        rows=[row(1,10),row(2,20,"0.30","0.10","0.20","0.20")]
        result=summarize_rows(rows)
        self.assertEqual(result["net_pay"],"1050.20")
        self.assertEqual(result["basic"],"1000.30")
        self.assertEqual(result["payslip_count"],2)
        self.assertEqual(result,summarize_rows(list(reversed(rows))))
        self.assertNotEqual(result["rows_sha256"],summarize_rows([row(1,10),row(2,21,"0.30","0.10","0.20","0.20")])["rows_sha256"])

    def test_reject_invalid_arithmetic_duplicate_or_imprecise_rows(self):
        for rows in ([],[row(1,10),row(1,20)],[row(1,10),row(2,10)],
            [row(1,10,net="1049.99")],[row(1,10,basic="NaN")],[row(1,10,basic="1.001")],
            [row(True,10)],[row(1,10,basic="-1")]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):summarize_rows(rows)
