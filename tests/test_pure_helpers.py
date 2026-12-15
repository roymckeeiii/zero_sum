"""Small pure helpers that destructive paths rely on, tested directly: record ids from requests (undo, rule backups),
the order of a word plan's steps, the check on an AI keep/drop answer, which Gmail filters reach a sender, and when
a label change counts as taking mail out of view."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("EMAIL_ENCRYPT_SECRET", "test-secret")
os.environ.setdefault("EMAIL_ENCRYPT_SALT", "test-salt")

import actions, ai, core, gmailops, guard  # noqa: E402


class RecordId(unittest.TestCase):
    def test_whole_numbers_and_their_digits_are_ids(self):
        self.assertEqual(core.record_id(7), 7)
        self.assertEqual(core.record_id("7"), 7)
        self.assertEqual(core.record_id("007"), 7)
        self.assertEqual(core.record_id(2 ** 63 - 1), 2 ** 63 - 1)
        self.assertEqual(core.record_id("9" * 18), int("9" * 18))

    def test_anything_else_is_a_bad_request(self):
        for bad in (True, False, 0, "0", -1, "-1", 7.5, "7.0", " 7", "7\n", "", None, [7], {"id": 7},
                    2 ** 63, "9" * 19, "٣"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "bad id"):
                core.record_id(bad)


class PlanSteps(unittest.TestCase):
    ORDERS = {"label": "Orders", "kq": "subject:(order)", "action": "keep"}
    SALE = {"label": "", "kq": "subject:(sale)", "action": "delete"}

    def test_no_groups(self):
        self.assertEqual(actions.plan_steps([], "keep"), [])
        self.assertEqual(actions.plan_steps([], "delete"), [("everything else", "delete", {}, "")])

    def test_the_default_takes_only_what_no_group_matched(self):
        self.assertEqual(actions.plan_steps([self.ORDERS], "archive"), [
            ("Orders", "keep", {"query": "subject:(order)"}, "subject:(order)"),
            ("everything else", "archive", {"negatedQuery": "subject:(order)"}, " -subject:(order)"),
        ])

    def test_a_later_group_never_takes_an_earlier_groups_mail(self):
        steps = actions.plan_steps([self.ORDERS, self.SALE], "quarantine")
        self.assertEqual(steps[1], ("delete", "delete",   # no label: the step is named for its action
                                    {"query": "subject:(sale)", "negatedQuery": "subject:(order)"},
                                    "subject:(sale) -subject:(order)"))
        self.assertEqual(steps[2], ("everything else", "quarantine",
                                    {"negatedQuery": "subject:(order) OR subject:(sale)"},
                                    " -subject:(order) -subject:(sale)"))

    def test_a_keep_default_adds_no_step(self):
        self.assertEqual(len(actions.plan_steps([self.ORDERS, self.SALE], "keep")), 2)

    def test_the_search_for_existing_mail(self):
        self.assertEqual(actions.plan_query("x@shop.com", "keep", ""), 'from:"x@shop.com" -is:starred -in:trash -in:spam')
        self.assertEqual(actions.plan_query("x@shop.com", "archive", "  subject:(sale) "),
                         'from:"x@shop.com" subject:(sale) in:inbox')


class AiVerdicts(unittest.TestCase):
    def test_a_verdict_for_every_number(self):
        self.assertEqual(ai._verdicts({"keep": [1], "drop": [2]}, 2), [True, False])
        self.assertEqual(ai._verdicts({"keep": ["1", " 2 "], "drop": []}, 2), [True, True])
        self.assertEqual(ai._verdicts({"keep": [], "drop": [3, 1, 2]}, 3), [False, False, False])

    def test_not_exactly_one_verdict_each_changes_nothing(self):
        for ans in ({"keep": [1], "drop": [1, 2]}, {"keep": [1], "drop": []}, {"keep": [1, 2, 3], "drop": []},
                    {"keep": [0, 1], "drop": [2]}, {"keep": [], "drop": []}):
            with self.subTest(ans=ans), self.assertRaisesRegex(ValueError, "exactly one verdict"):
                ai._verdicts(ans, 2)

    def test_something_that_is_not_an_email_number(self):
        for x in (True, 1.0, "²", "1234567", "one", None, [1]):
            with self.subTest(x=x), self.assertRaisesRegex(ValueError, "not an email number"):
                ai._verdicts({"keep": [x], "drop": [2]}, 2)

    def test_an_answer_without_both_lists(self):
        for ans in ("keep 1", None, [], {"keep": [1]}, {"keep": "1", "drop": []}, {"keep": [1], "drop": None}):
            with self.subTest(ans=ans), self.assertRaisesRegex(ValueError, "keep and drop lists"):
                ai._verdicts(ans, 1)


class FilterCovers(unittest.TestCase):
    def test_a_domain_filter_reaches_its_addresses(self):
        self.assertTrue(gmailops._filter_covers("@shop.com", "a@shop.com", False))
        self.assertTrue(gmailops._filter_covers("shop.com", "a@shop.com", False))   # Gmail allows it without "@"
        self.assertTrue(gmailops._filter_covers("@shop.com", "a@mail.shop.com", False))

    def test_a_bare_top_level_domain_is_not_a_domain_filter(self):
        self.assertFalse(gmailops._filter_covers("com", "a@shop.com", False))
        self.assertFalse(gmailops._filter_covers("@com", "a@shop.com", False))

    def test_the_senders_own_filter_and_its_subdomains(self):
        self.assertTrue(gmailops._filter_covers(" A@SHOP.COM ", "a@shop.com", False))
        self.assertTrue(gmailops._filter_covers("a@mail.shop.com", "@shop.com", False))
        self.assertFalse(gmailops._filter_covers("b@shop.com", "a@shop.com", False))

    def test_other_spellings_count_only_for_protect(self):
        self.assertTrue(gmailops._filter_covers("a.b+x@gmail.com", "ab@gmail.com", True))
        self.assertFalse(gmailops._filter_covers("a.b+x@gmail.com", "ab@gmail.com", False))

    def test_an_empty_filter_reaches_nothing(self):
        for who in (None, "", "   "):
            with self.subTest(who=who):
                self.assertFalse(gmailops._filter_covers(who, "a@shop.com", True))


class RemovesMail(unittest.TestCase):
    def test_starring_and_back_to_inbox_do_not(self):
        for add, remove in (([], []), (["STARRED"], []), (["INBOX"], []), (["INBOX", "STARRED"], []),
                            ([], ["STARRED"]), ([], ["TRASH"])):
            with self.subTest(add=add, remove=remove):
                self.assertFalse(guard.removes_mail(add, remove))

    def test_trash_spam_a_holding_label_or_out_of_the_inbox_do(self):
        for add, remove in ((["TRASH"], []), (["SPAM"], []), (["Label_1"], []), ([], ["INBOX"]),
                            (["STARRED", "TRASH"], [])):
            with self.subTest(add=add, remove=remove):
                self.assertTrue(guard.removes_mail(add, remove))


class InboxParts(unittest.TestCase):
    def test_a_search_already_in_the_inbox_is_one_part(self):
        self.assertEqual(gmailops.inbox_parts("from:x in:inbox"), ["from:x in:inbox"])
        self.assertEqual(gmailops.inbox_parts("in:inbox from:x"), ["in:inbox from:x"])

    def test_any_other_search_splits_into_inbox_and_archived(self):
        for q in ("from:x", "from:x in:inboxes", "from:x label:inbox"):
            with self.subTest(q=q):
                self.assertEqual(gmailops.inbox_parts(q), [f"{q} in:inbox", f"{q} -in:inbox"])


if __name__ == "__main__":
    unittest.main()
