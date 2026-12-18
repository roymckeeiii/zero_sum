"""Analyze plans only senders a plan can be applied to, and Protect/Keep see a hand-made Gmail filter that lists
several senders. Fakes only; no network."""
import os, sys, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("EMAIL_ENCRYPT_SECRET", "test-secret")
os.environ.setdefault("EMAIL_ENCRYPT_SALT", "test-salt")

import actions, ai, aisort, collector, gmailops, guard  # noqa: E402
from fakes import Accounts, Db, Gmail, Patched  # noqa: E402

# the modules a sender action runs through; a stand-in is set in each of them that has the name
MAIL = (guard, collector, gmailops, aisort, actions)


class AnalyzePicksPlannableSenders(unittest.TestCase):
    def test_unknown_and_own_addresses_are_not_planned(self):
        db, acc, picked = Db(), Accounts("me@x.com", "two@x.com"), []
        db.on("SELECT m.from_addr FROM unified.msg m", [("unknown",), ("two@x.com",), ("deals@shop.com",)])
        db.on("SELECT m.from_addr, count(*) FROM unified.msg m", [("unknown", 50), ("two@x.com", 40), ("deals@shop.com", 30)])
        with Patched(ai, db=db, KEY="k", ACC=acc, _analyze=lambda addrs, claimed=False: picked.append(list(addrs))), \
                Patched(guard, db=db, ACC=acc), Patched(ai, background_on=lambda: True):
            ai.analyze({})
            for _ in range(50):   # "Analyze now" plans on a thread
                if picked:
                    break
                time.sleep(0.01)
            ai._running["busy"] = False
            ai.background_plan()
        self.assertEqual(picked, [["deals@shop.com"], ["deals@shop.com"]])

    def test_plannable_keeps_order_and_skips_protected(self):
        with Patched(ai, ACC=Accounts("me@x.com")):
            self.assertEqual(ai.plannable(["a@x.org", "unknown", "", "Me@X.com", "keep@y.com", "b@z.net"], {"keep@y.com"}),
                             ["a@x.org", "b@z.net"])


class MultiSenderFilters(unittest.TestCase):
    def test_any_listed_sender_counts(self):
        S = "deals@shop.com"
        for who in (S, f"{S} OR news@other.com", f"news@other.com|{S}", f"{{news@other.com {S}}}", f"(news@other.com OR {S})",
                    "@shop.com OR @other.com", f'"{S}"', f'"news@other.com" OR "{S}"', f"<{S}>", f"news@other.com, {S}"):
            self.assertTrue(gmailops._filter_covers(who, S, False), who)
        for who in ("news@other.com OR info@else.com", "{a@b.com c@d.com}", "", None, "OR"):
            self.assertFalse(gmailops._filter_covers(who, S, False), who)

    def test_protect_warns_about_a_hand_made_multi_sender_filter(self):
        S = "deals@shop.com"
        db, g, acc = Db(), Gmail(), Accounts("me@x.com")
        db.on("SELECT DISTINCT account_id FROM unified.msg", [("acc1",)]).on("DISTINCT ON (account_id)", [])
        g.filters["acc1"] = [{"id": "H1", "criteria": {"from": f"{S} OR news@other.com"},
                              "action": {"addLabelIds": ["TRASH"]}}]   # made by hand in Gmail
        with Patched(MAIL, db=db, gmail=g, ACC=acc, log=lambda *a, **k: None,
                     gmail_list=lambda a, path, key, limit: g(a, path).get(key, []),
                     label_id=lambda a, n, create=True: "Label_Q"):
            r = actions.sender_action({"addr": S, "action": "protect"})
        self.assertIn("not made by Zero Sum", r["results"][0]["note"])


if __name__ == "__main__":
    unittest.main()
