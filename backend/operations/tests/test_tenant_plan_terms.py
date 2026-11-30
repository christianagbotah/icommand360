from decimal import Decimal
from unittest import TestCase
from operations.tenant_plan_terms import validate_terms,limit_indicator


class TenantPlanTermsTests(TestCase):
    def setUp(self):
        self.trial={"plan_code":"pilot-trial","mode":"trial","interval":"none","amount":"0.00",
            "duration_days":30,"branch_limit":2,"employee_limit":20,"account_limit":10}

    def test_free_trial_and_paid_terms_are_explicit(self):
        self.assertEqual(validate_terms(self.trial)["amount"],Decimal("0.00"))
        paid={**self.trial,"mode":"subscription","interval":"monthly","amount":"123.45","duration_days":31}
        self.assertEqual(validate_terms(paid)["amount"],Decimal("123.45"))

    def test_reject_invalid_terms_without_coercion(self):
        for changes in (
            {"amount":"1.00"},{"interval":"monthly"},{"duration_days":91},{"duration_days":True},
            {"branch_limit":0},{"employee_limit":100001},{"account_limit":"10"},{"plan_code":"<script>"},
            {"mode":"subscription","amount":"0.00","interval":"annual"},{"amount":0},
        ):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                validate_terms({**self.trial,**changes})

    def test_advisory_usage_never_negative(self):
        self.assertEqual(limit_indicator(2,5),{"used":2,"limit":5,"remaining":3,"state":"within_limit"})
        self.assertEqual(limit_indicator(5,5)["state"],"at_limit")
        self.assertEqual(limit_indicator(7,5),{"used":7,"limit":5,"remaining":0,"state":"over_limit"})
        with self.assertRaises(ValueError):limit_indicator(-1,5)
