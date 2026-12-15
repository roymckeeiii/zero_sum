"""The sender peek (20 most recent emails, app.js recent()) doesn't keep a failed read, and is read again after an
action moves the sender's mail (runs app.js under node)."""
import os, shutil, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class RecentCache(unittest.TestCase):
    def test_failures_are_not_kept_and_actions_clear_the_list(self):
        r = subprocess.run(["node", os.path.join(HERE, "recent_cache.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("RECENT-CACHE OK", r.stdout)


if __name__ == "__main__":
    unittest.main()
