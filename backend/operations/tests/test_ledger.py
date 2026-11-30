"""General-ledger authorization, balancing, period closing, reversing and consolidation."""
from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations import models


class LedgerWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        org=models.Organisation.objects.create(name="Command Finance",slug="command-finance")
        other=models.Organisation.objects.create(name="Another Enterprise",slug="another-enterprise")
        cls.org=org
        cls.other=other
        cls.accra=models.Branch.objects.create(organisation=org,code="ACC",name="Accra")
        cls.tema=models.Branch.objects.create(organisation=org,code="TMA",name="Tema")
        cls.foreign=models.Branch.objects.create(organisation=other,code="OTHER",name="Foreign")
        User=get_user_model()
        cls.author=User.objects.create_user("ledger-author",password="TestPassSecure&33")
        cls.poster=User.objects.create_user("ledger-poster",password="TestPassSecure&33")
        cls.reverser=User.objects.create_user("ledger-reverser",password="TestPassSecure&33")
        cls.accra_fin=User.objects.create_user("accra-fin",password="TestPassSecure&33")
        cls.tema_fin=User.objects.create_user("tema-fin",password="TestPassSecure&33")
        cls.foreign_fin=User.objects.create_user("foreign-fin",password="TestPassSecure&33")
        cls.ops=User.objects.create_user("operations",password="TestPassSecure&33")
        for user,own_org,branch,role in [
            (cls.author,org,None,"finance"),(cls.poster,org,None,"executive"),
            (cls.reverser,org,None,"admin"),(cls.accra_fin,org,cls.accra,"finance"),
            (cls.tema_fin,org,cls.tema,"finance"),
            (cls.foreign_fin,other,None,"finance"),
            (cls.ops,org,cls.accra,"operations"),
        ]:
            models.AccessGrant.objects.create(user=user,organisation=own_org,branch=branch,role=role)
        cls.today=timezone.localdate()
        cls.period_month=cls.today.replace(day=1)
    def setUp(self):
        # Isolate DRF rate-limit cache across cases without disabling production throttling.
        cache.clear()
        self.api=APIClient()
        self.use(self.author)
    def use(self,user):
        self.api.force_authenticate(user=user)
    def account(self,code,name,kind,org=None):
        owning=org or self.org
        return models.LedgerAccount.objects.create(organisation=owning,code=code,name=name,type=kind)
    def prepare(self):
        cash=self.account("1010","Bank","asset")
        revenue=self.account("4000","Contract revenue","revenue")
        expense=self.account("5000","Field salaries","expense")
        self.use(self.author)
        period=self.api.post("/api/v1/ledger-periods/",{
            "organisation":self.org.pk,"month":self.period_month.isoformat(),
        },format="json")
        self.assertEqual(period.status_code,201,period.data)
        return cash,revenue,expense,period.data["id"]
    def journal(self,period,branch=None,ref="J-001",user=None,debit=None,credit=None,when=None,value="400.00"):
        self.use(user or self.accra_fin)
        return self.api.post("/api/v1/ledger-journals/",{
            "organisation":self.org.pk,
            "branch":(branch or self.accra).pk,"period":period,
            "entry_date":(when or self.today).isoformat(),"reference":ref,
            "description":"Security operations accounting movement",
            "lines":[
                {"account":debit.pk,"debit":value,"credit":"0.00","memo":"Expense or bank debit"},
                {"account":credit.pk,"debit":"0.00","credit":value,"memo":"Revenue or bank credit"},
            ],
        },format="json")
    def post(self,journal,user=None):
        self.use(user or self.poster)
        return self.api.post(f"/api/v1/ledger-journals/{journal}/post/",{},format="json")
    def reverse(self,journal,user=None,when=None,reason="Journal correcting reversal required"):
        self.use(user or self.reverser)
        return self.api.post(f"/api/v1/ledger-journals/{journal}/reverse/",{
            "reason":reason,"entry_date":(when or self.today).isoformat(),
        },format="json")

    def test_starter_chart_is_idempotent_and_tenant_isolated(self):
        self.use(self.author)
        a=self.api.post("/api/v1/ledger-accounts/starter/",{"organisation":self.org.pk},format="json")
        self.assertEqual(a.status_code,200,a.data)
        self.assertGreater(a.data["created"],10)
        second=self.api.post("/api/v1/ledger-accounts/starter/",{"organisation":self.org.pk},format="json")
        self.assertEqual(second.data["created"],0)
        self.use(self.foreign_fin)
        denied=self.api.get(f"/api/v1/ledger-accounts/?organisation={self.org.pk}")
        self.assertEqual(denied.status_code,403)
        self.assertFalse(models.LedgerAccount.objects.filter(organisation=self.other).exists())

    def test_branch_cannot_create_chart_or_month(self):
        self.use(self.accra_fin)
        result=self.api.post("/api/v1/ledger-accounts/",{
            "organisation":self.org.pk,"code":"1111","name":"Branch petty cash","type":"asset"
        },format="json")
        self.assertEqual(result.status_code,403)
        period=self.api.post("/api/v1/ledger-periods/",{
            "organisation":self.org.pk,"month":self.period_month.isoformat()
        },format="json")
        self.assertEqual(period.status_code,403)

    def test_account_parent_cannot_cross_tenant_or_account_type(self):
        parent=self.account("1000","Assets","asset")
        wrong=self.account("2000","Payable","liability")
        foreign=self.account("5000","Other","asset",self.other)
        self.use(self.author)
        for parent_id in (wrong.pk,foreign.pk):
            result=self.api.post("/api/v1/ledger-accounts/",{
                "organisation":self.org.pk,"code":"1001","name":"Restricted account",
                "type":"asset","parent":parent_id
            },format="json")
            self.assertEqual(result.status_code,400)
        good=self.api.post("/api/v1/ledger-accounts/",{
            "organisation":self.org.pk,"code":"1001","name":"Local bank account",
            "type":"asset","parent":parent.pk
        },format="json")
        self.assertEqual(good.status_code,201,good.data)

    def test_period_must_start_on_first_of_month(self):
        self.use(self.author)
        result=self.api.post("/api/v1/ledger-periods/",{
            "organisation":self.org.pk,"month":self.today.isoformat(),
        },format="json")
        expected=201 if self.today.day==1 else 400
        self.assertEqual(result.status_code,expected)

    def test_balanced_draft_and_independent_hq_post(self):
        cash,revenue,expense,period=self.prepare()
        result=self.journal(period,debit=expense,credit=cash)
        self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(result.data["status"],"draft")
        self.assertEqual(result.data["total"],"400.00")
        self.assertEqual(self.post(result.data["id"],user=self.accra_fin).status_code,403)
        posted=self.post(result.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data["status"],"posted")
        self.assertEqual(self.post(result.data["id"]).status_code,400)
        self.assertEqual(models.JournalEntry.objects.filter(status="posted").count(),1)

    def test_draft_author_hq_cannot_post_own_journal(self):
        cash,revenue,expense,period=self.prepare()
        result=self.journal(period,user=self.author,debit=expense,credit=cash)
        self.assertEqual(result.status_code,201)
        self.assertEqual(self.post(result.data["id"],user=self.author).status_code,403)
        self.assertEqual(self.post(result.data["id"],user=self.poster).status_code,200)

    def test_imbalanced_or_same_account_lines_rejected_without_partial_journal(self):
        cash,revenue,expense,period=self.prepare()
        self.use(self.accra_fin)
        base={
            "organisation":self.org.pk,"branch":self.accra.pk,"period":period,
            "entry_date":self.today.isoformat(),"reference":"BAD-ENTRY",
            "description":"This should not be posted",
        }
        bad=self.api.post("/api/v1/ledger-journals/",{
            **base,"lines":[{"account":cash.pk,"debit":"400.00"},{"account":expense.pk,"credit":"399.00"}]
        },format="json")
        self.assertEqual(bad.status_code,400)
        same=self.api.post("/api/v1/ledger-journals/",{
            **base,"lines":[{"account":cash.pk,"debit":"400.00"},{"account":cash.pk,"credit":"400.00"}]
        },format="json")
        self.assertEqual(same.status_code,400)
        self.assertFalse(models.JournalEntry.objects.filter(reference="BAD-ENTRY").exists())

    def test_negative_both_sides_and_fractional_cents_rejected(self):
        cash,revenue,expense,period=self.prepare()
        for value in ("-10","12.345","NaN","Infinity"):
            result=self.journal(period,ref="INVALID-"+str(value),debit=expense,credit=cash,value=value)
            self.assertEqual(result.status_code,400,value)
        self.use(self.accra_fin)
        result=self.api.post("/api/v1/ledger-journals/",{
            "organisation":self.org.pk,"branch":self.accra.pk,"period":period,
            "entry_date":self.today.isoformat(),"reference":"BOTH-SIDES",
            "description":"Incorrect journal accounting lines",
            "lines":[{"account":expense.pk,"debit":"300.00","credit":"100.00"},
                     {"account":cash.pk,"debit":"0","credit":"200.00"}],
        },format="json")
        self.assertEqual(result.status_code,400)

    def test_account_and_branch_cross_tenant_rejected(self):
        cash,revenue,expense,period=self.prepare()
        outsider=self.account("6010","Foreign expense","expense",org=self.other)
        cross=self.journal(period,debit=outsider,credit=cash)
        self.assertEqual(cross.status_code,400)
        wrong=self.journal(period,branch=self.foreign,debit=expense,credit=cash)
        self.assertIn(wrong.status_code,(400,403))
        self.assertEqual(models.JournalEntry.objects.count(),0)

    def test_branch_only_sees_own_journals_and_reports(self):
        cash,revenue,expense,period=self.prepare()
        first=self.journal(period,branch=self.accra,ref="A-001",debit=expense,credit=cash)
        second=self.journal(period,branch=self.tema,ref="T-001",user=self.tema_fin,debit=expense,credit=cash)
        self.assertEqual(first.status_code,201)
        self.assertEqual(second.status_code,201)
        self.assertEqual(self.post(first.data["id"]).status_code,200)
        self.assertEqual(self.post(second.data["id"]).status_code,200)
        self.use(self.accra_fin)
        registry=self.api.get(f"/api/v1/ledger-journals/?organisation={self.org.pk}")
        self.assertEqual(registry.status_code,200)
        self.assertEqual([r["reference"] for r in registry.data],["A-001"])
        cross=self.api.get(f"/api/v1/ledger-journals/?organisation={self.org.pk}&branch={self.tema.pk}")
        self.assertEqual(cross.status_code,403)
        trial=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(trial.status_code,200)
        self.assertEqual(trial.data["totals"]["movement_debit"],"400.00")
        self.use(self.author)
        combined=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(combined.data["totals"]["movement_debit"],"800.00")

    def test_trial_balance_and_profit_loss_only_use_posted_journals(self):
        cash,revenue,expense,period=self.prepare()
        first=self.journal(period,ref="EX-100",debit=expense,credit=cash,value="175.00")
        second=self.journal(period,ref="RE-100",debit=cash,credit=revenue,value="600.00")
        self.assertEqual(first.status_code,201)
        self.assertEqual(second.status_code,201)
        self.assertEqual(self.post(first.data["id"]).status_code,200)
        self.use(self.author)
        trial=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(trial.data["totals"]["balanced"],True)
        self.assertEqual(trial.data["totals"]["movement_debit"],"175.00")
        self.assertEqual(trial.data["totals"]["movement_credit"],"175.00")
        self.assertEqual(trial.data["totals"]["debit"],"175.00")
        pl=self.api.get(f"/api/v1/ledger-income-statement/?organisation={self.org.pk}&from={self.period_month.isoformat()}&to={self.today.isoformat()}")
        self.assertEqual(pl.data["totals"]["expenses"],"175.00")
        self.assertEqual(pl.data["totals"]["revenue"],"0.00")
        self.assertEqual(pl.data["totals"]["net_result"],"-175.00")
        self.assertEqual(self.post(second.data["id"]).status_code,200)
        pl=self.api.get(f"/api/v1/ledger-income-statement/?organisation={self.org.pk}&from={self.period_month.isoformat()}&to={self.today.isoformat()}")
        self.assertEqual(pl.data["totals"]["net_result"],"425.00")

    def test_consolidated_profit_loss_shows_independent_branches(self):
        cash,revenue,expense,period=self.prepare()
        a=self.journal(period,branch=self.accra,ref="A-20",debit=cash,credit=revenue,value="1000.00")
        b=self.journal(period,branch=self.tema,ref="T-20",user=self.tema_fin,debit=expense,credit=cash,value="230.00")
        self.assertEqual(self.post(a.data["id"]).status_code,200)
        self.assertEqual(self.post(b.data["id"]).status_code,200)
        self.use(self.author)
        report=self.api.get(f"/api/v1/ledger-income-statement/?organisation={self.org.pk}&from={self.period_month.isoformat()}&to={self.today.isoformat()}")
        self.assertEqual(report.status_code,200,report.data)
        self.assertEqual(len(report.data["branches"]),2)
        self.assertEqual(report.data["totals"]["net_result"],"770.00")
        self.use(self.tema_fin)
        local=self.api.get(f"/api/v1/ledger-income-statement/?organisation={self.org.pk}&from={self.period_month.isoformat()}&to={self.today.isoformat()}")
        self.assertEqual(local.data["totals"]["net_result"],"-230.00")

    def test_locked_period_blocks_new_drafts(self):
        cash,revenue,expense,period=self.prepare()
        self.use(self.poster)
        closed=self.api.post(f"/api/v1/ledger-periods/{period}/lock/",{},format="json")
        self.assertEqual(closed.status_code,200,closed.data)
        self.assertEqual(closed.data["status"],"locked")
        forbidden=self.journal(period,debit=expense,credit=cash)
        self.assertEqual(forbidden.status_code,400)
        self.use(self.poster)
        self.assertEqual(self.api.post(f"/api/v1/ledger-periods/{period}/lock/",{},format="json").status_code,400)

    def test_cannot_close_period_with_draft_until_voided(self):
        cash,revenue,expense,period=self.prepare()
        entry=self.journal(period,debit=expense,credit=cash)
        self.use(self.poster)
        self.assertEqual(self.api.post(f"/api/v1/ledger-periods/{period}/lock/",{},format="json").status_code,400)
        self.use(self.accra_fin)
        void=self.api.post(f"/api/v1/ledger-journals/{entry.data['id']}/void/",{
            "reason":"Duplicate import entry cancelled",
        },format="json")
        self.assertEqual(void.status_code,200,void.data)
        self.assertEqual(void.data["status"],"void")
        self.assertEqual(self.post(entry.data["id"]).status_code,400)
        self.use(self.poster)
        self.assertEqual(self.api.post(f"/api/v1/ledger-periods/{period}/lock/",{},format="json").status_code,200)

    def test_posted_journal_cannot_be_voided(self):
        cash,revenue,expense,period=self.prepare()
        entry=self.journal(period,debit=expense,credit=cash)
        self.assertEqual(self.post(entry.data["id"]).status_code,200)
        self.use(self.author)
        void=self.api.post(f"/api/v1/ledger-journals/{entry.data['id']}/void/",{
            "reason":"Attempt editing posted entry",
        },format="json")
        self.assertEqual(void.status_code,400)
        self.assertEqual(models.JournalEntry.objects.get(pk=entry.data["id"]).status,"posted")

    def test_reversal_offsets_original_without_deleting_records(self):
        cash,revenue,expense,period=self.prepare()
        entry=self.journal(period,debit=expense,credit=cash,value="350.00")
        self.assertEqual(self.post(entry.data["id"]).status_code,200)
        self.assertEqual(self.reverse(entry.data["id"],user=self.poster).status_code,403)
        correct=self.reverse(entry.data["id"])
        self.assertEqual(correct.status_code,201,correct.data)
        self.assertEqual(correct.data["status"],"posted")
        self.assertEqual(correct.data["reversal_of"],entry.data["id"])
        original=models.JournalEntry.objects.get(pk=entry.data["id"])
        self.assertEqual(original.status,"reversed")
        self.assertEqual(self.reverse(entry.data["id"]).status_code,400)
        self.use(self.author)
        tb=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(tb.data["totals"]["debit"],"0.00")
        self.assertEqual(tb.data["totals"]["credit"],"0.00")
        self.assertEqual(tb.data["totals"]["movement_debit"],"700.00")
        self.assertEqual(models.JournalEntry.objects.filter(organisation=self.org).count(),2)

    def test_reversal_after_original_month_is_locked_posts_current_month(self):
        cash,revenue,expense,period=self.prepare()
        first_day=self.period_month
        last_month_end=first_day-timedelta(days=1)
        prior_month=last_month_end.replace(day=1)
        self.use(self.author)
        previous=self.api.post("/api/v1/ledger-periods/",{
            "organisation":self.org.pk,"month":prior_month.isoformat(),
        },format="json")
        self.assertEqual(previous.status_code,201)
        old=self.journal(previous.data["id"],debit=expense,credit=cash,
                         when=last_month_end,ref="OLD-ACCOUNTING")
        self.assertEqual(old.status_code,201)
        self.assertEqual(self.post(old.data["id"]).status_code,200)
        self.use(self.author)
        locked=self.api.post(f"/api/v1/ledger-periods/{previous.data['id']}/lock/",{},format="json")
        self.assertEqual(locked.status_code,200)
        result=self.reverse(old.data["id"],when=self.today)
        self.assertEqual(result.status_code,201,result.data)
        self.use(self.author)
        prev=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}&as_of={last_month_end.isoformat()}")
        self.assertEqual(prev.data["totals"]["debit"],"400.00")
        current=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}&as_of={self.today.isoformat()}")
        self.assertEqual(current.data["totals"]["debit"],"0.00")

    def test_reversal_cannot_be_backdated_before_original(self):
        cash,revenue,expense,period=self.prepare()
        entry=self.journal(period,debit=expense,credit=cash)
        self.assertEqual(self.post(entry.data["id"]).status_code,200)
        earlier=self.today-timedelta(days=1)
        blocked=self.reverse(entry.data["id"],when=earlier)
        self.assertEqual(blocked.status_code,400)
        self.assertEqual(models.JournalEntry.objects.get(pk=entry.data["id"]).status,"posted")

    def test_reversal_requires_open_period_and_reason(self):
        cash,revenue,expense,period=self.prepare()
        entry=self.journal(period,debit=expense,credit=cash)
        self.assertEqual(self.post(entry.data["id"]).status_code,200)
        self.assertEqual(self.reverse(entry.data["id"],reason="bad").status_code,400)
        self.use(self.author)
        self.assertEqual(self.api.post(f"/api/v1/ledger-periods/{period}/lock/",{},format="json").status_code,200)
        self.assertEqual(self.reverse(entry.data["id"]).status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_duplicate_journal_reference_rejected(self):
        cash,revenue,expense,period=self.prepare()
        first=self.journal(period,debit=expense,credit=cash)
        self.assertEqual(first.status_code,201)
        self.assertEqual(self.journal(period,branch=self.tema,debit=expense,credit=cash,
                                     user=self.tema_fin).status_code,400)

    def test_other_tenant_cannot_post_lock_reverse_or_read_reports(self):
        cash,revenue,expense,period=self.prepare()
        draft=self.journal(period,debit=expense,credit=cash)
        self.assertEqual(draft.status_code,201)
        self.assertEqual(self.post(draft.data["id"],user=self.foreign_fin).status_code,403)
        self.use(self.foreign_fin)
        self.assertEqual(self.api.post(f"/api/v1/ledger-periods/{period}/lock/",{},format="json").status_code,403)
        self.assertEqual(self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}").status_code,403)
        self.assertEqual(self.api.get(f"/api/v1/ledger-journals/?organisation={self.org.pk}").status_code,403)
        self.assertEqual(models.JournalEntry.objects.get(pk=draft.data["id"]).status,"draft")

    def test_operational_expenses_do_not_implicitly_create_ledger_postings(self):
        cash,revenue,expense,period=self.prepare()
        budget=models.BranchBudget.objects.create(organisation=self.org,branch=self.accra,
            period_month=self.period_month,category="transport",ceiling=Decimal("1000"),
            created_by=self.author,updated_by=self.author)
        models.ExpenseRequest.objects.create(
            organisation=self.org,branch=self.accra,budget=budget,amount=Decimal("50"),
            vendor="Transport depot",purpose="Fuel invoice completed outside platform",
            status="settled",requested_by=self.accra_fin,decided_by=self.author,
            decided_at=timezone.now(),settled_by=self.reverser,settled_at=timezone.now(),
            external_payment_reference="PAID-OUTSIDE-001")
        self.use(self.author)
        report=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(report.status_code,200)
        self.assertEqual(report.data["totals"]["movement_debit"],"0.00")
        self.assertEqual(models.JournalEntry.objects.count(),0)

    def test_reserved_source_references_cannot_be_created_manually(self):
        cash,revenue,expense,period=self.prepare()
        for reference in ("SYS-AP-CN-99","sys-ar-1","RV-99-20261130","rv-2"):
            self.assertEqual(self.journal(period,ref=reference,debit=expense,credit=cash).status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),0)

    def test_unbalanced_import_cannot_be_posted_or_reversed_or_reported(self):
        cash,revenue,expense,period=self.prepare()
        draft=self.journal(period,debit=expense,credit=cash)
        pk=draft.data["id"]
        models.JournalLine.objects.filter(journal_id=pk,credit__gt=0).update(credit=Decimal("399.00"))
        self.assertEqual(self.post(pk).status_code,400)
        models.JournalLine.objects.filter(journal_id=pk,credit__gt=0).update(credit=Decimal("400.00"))
        self.assertEqual(self.post(pk).status_code,200)
        models.JournalLine.objects.filter(journal_id=pk,credit__gt=0).update(credit=Decimal("399.00"))
        self.assertEqual(self.reverse(pk).status_code,400)
        self.use(self.author)
        for path in ("ledger-trial-balance/?organisation=", "ledger-income-statement/?from="+self.period_month.isoformat()+"&to="+self.today.isoformat()+"&organisation="):
            self.assertEqual(self.api.get("/api/v1/"+path+str(self.org.pk)).status_code,400)
        self.use(self.tema_fin)
        self.assertEqual(self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}").status_code,200)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_foreign_account_import_cannot_leak_or_be_reversed(self):
        cash,revenue,expense,period=self.prepare()
        draft=self.journal(period,debit=expense,credit=cash)
        pk=draft.data["id"]
        self.assertEqual(self.post(pk).status_code,200)
        foreign=self.account("F-1","Private foreign account","asset",org=self.other)
        models.JournalLine.objects.filter(journal_id=pk,credit__gt=0).update(account=foreign)
        self.use(self.author)
        for endpoint in ("ledger-journals","ledger-trial-balance"):
            response=self.api.get(f"/api/v1/{endpoint}/?organisation={self.org.pk}")
            self.assertEqual(response.status_code,400,response.data)
            self.assertNotIn(foreign.name,str(response.data))
        self.assertEqual(self.reverse(pk).status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),1)
