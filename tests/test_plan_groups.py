"""An AI plan keeps its valid groups: invalid ones are dropped before the plan is cut to 4 groups, and a keep group is
never the one cut (its mail would fall to the default, usually Quarantine)."""
import json, os, sys, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("EMAIL_ENCRYPT_SECRET", "test-secret")
os.environ.setdefault("EMAIL_ENCRYPT_SALT", "test-salt")

import ai  # noqa: E402


def plan(groups, default="quarantine"):
    ans = {"mode": "words", "default": default, "groups": groups}
    with mock.patch.object(ai, "_subjects", return_value=([("Your order shipped", 3), ("50% off", 9)], 12)), \
         mock.patch.object(ai, "_ask", return_value=json.loads(json.dumps(ans))):
        return ai.make_plan("deals@shop.com")


class PlanGroups(unittest.TestCase):
    def test_invalid_groups_do_not_push_a_valid_keep_group_out(self):
        p = plan([{"label": "Promo", "words": ["sale"], "action": "unsubscribe"},
                  {"label": "News", "words": ["-"], "action": "archive"},
                  {"label": "Points", "words": ["points"], "action": "archive"},
                  {"label": "Deals", "words": ["deal"], "action": "delete"},
                  {"label": "Orders", "words": ["order", "receipt"], "action": "keep"}])
        self.assertEqual([(g["label"], g["action"]) for g in p["groups"]],
                         [("Points", "archive"), ("Deals", "delete"), ("Orders", "keep")])

    def test_over_four_valid_groups_keep_groups_stay_in_order(self):
        gs = [{"label": f"G{i}", "words": [f"w{i}"], "action": a}
              for i, a in enumerate(["archive", "delete", "archive", "quarantine", "keep", "keep"])]
        p = plan(gs)
        self.assertEqual([g["label"] for g in p["groups"]], ["G0", "G1", "G4", "G5"])
        self.assertEqual(len(p["groups"]), 4)

    def test_four_or_fewer_valid_groups_are_unchanged(self):
        gs = [{"label": f"G{i}", "words": [f"w{i}"], "action": "archive"} for i in range(4)]
        self.assertEqual([g["label"] for g in plan(gs)["groups"]], ["G0", "G1", "G2", "G3"])


if __name__ == "__main__":
    unittest.main()
