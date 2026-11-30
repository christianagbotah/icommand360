from decimal import Decimal
from unittest import TestCase
from operations.ledger_integrity import balanced_total, reserved_reference, MAX

D = Decimal


class LedgerIntegrityTests(TestCase):
    def test_exact_multi_line_total(self):
        self.assertEqual(balanced_total([(1,D('0.10'),D('0')),(1,D('0.20'),D('0')),
                                         (2,D('0'),D('0.30'))]),D('0.30'))
        self.assertEqual(balanced_total([(1,MAX,D('0')),(2,D('0'),MAX)]),MAX)

    def test_reject_invalid_line_amounts(self):
        for value in (D('NaN'),D('Infinity'),D('-1'),D('0.001'),MAX+D('0.01'),1,None):
            with self.subTest(value=value),self.assertRaises(ValueError):
                balanced_total([(1,value,D('0')),(2,D('0'),D('1'))])
        for pair in ((D('1'),D('1')),(D('0'),D('0'))):
            with self.assertRaises(ValueError): balanced_total([(1,*pair),(2,D('0'),D('1'))])

    def test_reject_unbalanced_same_account_and_bad_identifier(self):
        for rows in ([(1,D('1'),D('0')),(2,D('0'),D('2'))],
                     [(1,D('1'),D('0')),(1,D('0'),D('1'))],
                     [(True,D('1'),D('0')),(2,D('0'),D('1'))],
                     [],[(1,D('1'),D('0'))]*51):
            with self.subTest(rows=rows),self.assertRaises(ValueError): balanced_total(rows)

    def test_reserved_reference_is_case_insensitive(self):
        for value in ('SYS-AP-CN-2',' sys-ar-1 ','RV-1-20261130','rv-1'):
            self.assertTrue(reserved_reference(value))
        for value in ('J-001','SYSADMIN','RV001',None): self.assertFalse(reserved_reference(value))
