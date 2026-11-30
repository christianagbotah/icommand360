from unittest import TestCase
from operations.runtime_upgrade_digest import digest_plan


class UpgradeDigestTests(TestCase):
    def setUp(self):
        self.base = ('operations', '0032')
        self.chain = (('operations', '0033'), ('operations', '0034'))
        self.pins = dict(zip((self.base, *self.chain), ('a'*40, 'b'*40, 'c'*40)))

    def test_digest_binds_all_prefixes_and_pins(self):
        results = [digest_plan(self.base, self.chain, self.pins, self.chain[i:]) for i in range(3)]
        self.assertEqual(len(set(results)), 3)
        self.assertEqual(results[0], digest_plan(self.base, self.chain, dict(reversed(list(self.pins.items()))), self.chain))
        altered = {**self.pins, self.base: 'd'*40}
        self.assertNotEqual(results[0], digest_plan(self.base, self.chain, altered, self.chain))

    def test_unreviewed_suffix_or_migration_pins_refused(self):
        for pending in ((self.chain[0],), tuple(reversed(self.chain)), (('operations', '0050'),)):
            with self.assertRaises(ValueError): digest_plan(self.base, self.chain, self.pins, pending)
        for pins in ({}, {**self.pins, self.base: 'not-a-hash'}, {**self.pins, ('operations','0050'): 'd'*40}):
            with self.assertRaises(ValueError): digest_plan(self.base, self.chain, pins, self.chain)
