from datetime import date, datetime
from unittest import TestCase
from operations.provisioning_policy import admission_error, term_status


class ProvisioningPolicyTests(TestCase):
    def test_exclusive_term_boundaries_and_invalid_dates(self):
        start, end = date(2026, 1, 10), date(2026, 2, 10)
        for today, expected in ((date(2026, 1, 9), 'not_started'), (start, 'current'),
                                (date(2026, 2, 9), 'current'), (end, 'expired')):
            self.assertEqual(term_status(today, start, end), expected)
        self.assertEqual(term_status(start, None, None), 'not_configured')
        for effective, expires in ((None, end), (start, None), (end, start), (start, start), (datetime(2026, 1, 10), end)):
            self.assertEqual(term_status(start, effective, expires), 'invalid')

    def test_admission_is_opt_in_and_does_not_affect_existing_records(self):
        args = dict(enabled=True, state='current', used=5, limit=5, increase=1)
        self.assertIsNotNone(admission_error(**args))
        for changes in ({'enabled':False}, {'state':'not_configured'}, {'increase':0, 'state':'expired'}):
            self.assertIsNone(admission_error(**{**args, **changes}))
        self.assertIsNone(admission_error(**{**args, 'used':4}))
        self.assertIsNotNone(admission_error(**{**args, 'used':4, 'increase':2}))

    def test_admission_fails_closed_on_invalid_and_inactive_terms(self):
        args = dict(enabled=True, state='current', used=0, limit=10, increase=1)
        for changes in ({'state':'expired'}, {'state':'not_started'}, {'state':'invalid'},
                        {'used':-1}, {'used':True}, {'limit':0}, {'increase':-1}, {'limit':None}):
            with self.subTest(changes=changes):
                self.assertIsNotNone(admission_error(**{**args, **changes}))
