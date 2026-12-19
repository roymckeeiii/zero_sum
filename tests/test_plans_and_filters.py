"""Analyze plans only senders a plan can be applied to, and Protect/Keep see a hand-made Gmail filter that lists
several senders. Fakes only; no network."""
import os, sys, threading, time, unittest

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


    def test_skipped_senders_at_the_top_do_not_stop_the_analyst(self):
        """The senders plannable() drops never get a plan, so they stay the biggest unplanned ones: the analyst reads
        on past them instead of planning nothing again once there are more of them than it reads."""
        rows = [(f"alerts{i}@bank{i}.com", 1000 - i) for i in range(12)] + [("deals@shop.com", 300)]
        db, acc, picked = Db(), Accounts("me@x.com"), []
        db.protected = {a for a, _ in rows[:12]}   # a pasted keep-list: protected, but no Newsletter status
        db.on("SELECT m.from_addr, count(*) FROM unified.msg m", lambda p: rows[:p["n"]])   # the query's LIMIT
        db.on("SELECT m.from_addr FROM unified.msg m", lambda p: [(a,) for a, _ in rows][:p[1]])
        with Patched(ai, db=db, KEY="k", ACC=acc, _analyze=lambda addrs, claimed=False: picked.append(list(addrs)),
                     background_on=lambda: True), Patched(guard, db=db, ACC=acc), Patched(ai, PLANS_PER_RUN=4):
            ai.background_plan()
            self.assertEqual(picked, [["deals@shop.com"]])
            ai._running["busy"] = False
            try:
                self.assertEqual(ai.analyze({"limit": 6}), {"started": True, "senders": 1})
                for _ in range(50):   # "Analyze now" plans on a thread
                    if len(picked) > 1:
                        break
                    time.sleep(0.01)
            finally:
                ai._running["busy"] = False
        self.assertEqual(picked, [["deals@shop.com"], ["deals@shop.com"]])

    def test_the_analyst_stops_reading_when_the_list_ends(self):
        db, acc, picked = Db(), Accounts("me@x.com"), []
        db.protected = {"keep@bank.com"}
        db.on("SELECT m.from_addr, count(*) FROM unified.msg m", lambda p: [("keep@bank.com", 9)][:p["n"]])
        with Patched(ai, db=db, KEY="k", ACC=acc, _analyze=lambda addrs, claimed=False: picked.append(list(addrs)),
                     background_on=lambda: True), Patched(guard, db=db, ACC=acc):
            ai.background_plan()
        self.assertEqual(picked, [])
        self.assertEqual(len(db.said("SELECT m.from_addr, count(*) FROM unified.msg m")), 1)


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


class ProtectDuringAFilter(unittest.TestCase):
    """Protect on a domain or another spelling takes another sender lock than a Block on the address, so it can run
    between the Block's protected check and its Trash filter. The Block checks again once its filter is on record."""

    def race(self, key):
        S = "deals@shop.com"
        db, g, acc = Db(), Gmail(), Accounts("me@x.com")
        db.on("SELECT DISTINCT account_id FROM unified.msg", [("acc1",)]).on("DISTINCT ON (account_id)", [])
        real_create, protect = gmailops._create_filter, []

        def create(acc_id, addr, action, kind, crit, source):
            if kind == "trash" and not protect:   # the other tab's Protect runs now, start to finish
                t = threading.Thread(target=lambda: protect.append(actions.sender_action({"addr": key, "action": "protect"})))
                t.start()
                t.join()
            return real_create(acc_id, addr, action, kind, crit, source)

        with Patched(MAIL, db=db, gmail=g, ACC=acc, log=lambda *a, **k: None,
                     gmail_list=lambda a, path, key, limit: g(a, path).get(key, []),
                     label_id=lambda a, n, create=True: "Label_Q"), Patched(gmailops, _create_filter=create):
            block = actions.sender_action({"addr": S, "action": "block"})
        self.assertTrue(protect[0]["results"][0]["ok"], protect)
        self.assertTrue(guard.is_protected(S, db.protected))
        self.assertFalse(block["results"][0]["ok"], block)
        self.assertIn("protected", block["results"][0]["note"])
        self.assertEqual([(f[2], f[3]) for f in db.filters], [(key, "never_spam")])
        self.assertEqual([f["criteria"]["from"] for f in g.filters["acc1"]], [key])

    def test_protecting_the_domain_mid_block_leaves_no_trash_filter(self):
        self.race("@shop.com")

    def test_protecting_another_spelling_mid_block_leaves_no_trash_filter(self):
        self.race("deals+promo@shop.com")

    def test_a_filter_that_stays_allowed_is_kept(self):
        db, g, acc = Db(), Gmail(), Accounts("me@x.com")
        with Patched(MAIL, db=db, gmail=g, ACC=acc, log=lambda *a, **k: None):
            fid = gmailops._filter("acc1", "deals@shop.com", gmailops.TRASH_FILTER, "trash")
        self.assertTrue(fid)
        self.assertEqual([(f[1], f[2], f[3]) for f in db.filters], [(fid, "deals@shop.com", "trash")])
        self.assertEqual([f["id"] for f in g.filters["acc1"]], [fid])


if __name__ == "__main__":
    unittest.main()
