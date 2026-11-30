from decimal import Decimal as D
from unittest import TestCase
from operations.receivable_posting_math import issue_lines, receipt_lines, reverse_lines, ZERO

class PostingMathTests(TestCase):
    def test_issue(self):
        self.assertEqual(issue_lines(1,2,3,D('100'),D('15')),[(1,D('115'),ZERO),(2,ZERO,D('100')),(3,ZERO,D('15'))])
    def test_zero_tax(self):
        self.assertEqual(len(issue_lines(1,2,None,D('100'),ZERO)),2)
    def test_receipt(self):
        self.assertEqual(receipt_lines(1,2,D('10.01'),D('15'))[1],(1,ZERO,D('10.01')))
    def test_reverse(self):
        self.assertEqual(reverse_lines(receipt_lines(1,2,D('10'),D('10'))),[(2,ZERO,D('10')),(1,D('10'),ZERO)])
    def test_fail(self):
        for f in [lambda: receipt_lines(1,2,D('11'),D('10')),lambda:issue_lines(1,1,None,D('100'),ZERO),lambda:issue_lines(1,2,3,D('100'),ZERO),lambda:reverse_lines([(1,D('10'),ZERO),(2,ZERO,D('11'))]),lambda:receipt_lines(1,2,D('NaN'),D('10'))]:
            with self.assertRaises(ValueError): f()
