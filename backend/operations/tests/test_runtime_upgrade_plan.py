from pathlib import Path
from unittest import TestCase
from operations.runtime_upgrade_plan import BASELINE,CHAIN,TARGET,approved_suffix,verify_pinned_files


class RuntimeUpgradePlanTests(TestCase):
    def test_exact_pinned_migration_files(self):
        verify_pinned_files(Path(__file__).resolve().parents[1]/"migrations")

    def test_full_and_partial_forward_chain(self):
        for prefix in range(len(CHAIN)+1):
            applied={BASELINE,*CHAIN[:prefix],("auth","0012_alter_user_first_name_max_length")}
            plan=[(*node,False) for node in CHAIN[prefix:]]
            self.assertEqual(approved_suffix(applied,[TARGET],plan),CHAIN[prefix:])

    def test_rejects_noncontiguous_backward_unrelated_and_unreviewed_leaf(self):
        plan=[(*node,False) for node in CHAIN]
        cases=[
            (set(),[TARGET],plan),
            ({BASELINE,CHAIN[1]},[TARGET],plan),
            ({BASELINE,("operations","0051_unreviewed")},[TARGET],plan),
            ({BASELINE,("operations","0034_unreviewed")},[TARGET],plan),
            ({BASELINE},[("operations","9999_unreviewed")],plan),
            ({BASELINE},[TARGET],plan+[("auth","unreviewed",False)]),
            ({BASELINE},[TARGET],[(*CHAIN[0],True),*plan[1:]]),
            ({BASELINE},[TARGET],list(reversed(plan))),
            ({BASELINE},[TARGET],plan[:-1]),
        ]
        for applied,leaves,steps in cases:
            with self.subTest(applied=applied,leaves=leaves),self.assertRaises(ValueError):
                approved_suffix(applied,leaves,steps)
