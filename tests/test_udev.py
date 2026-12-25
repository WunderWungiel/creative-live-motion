import glob
import os
import unittest

RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'udev')


class UdevRulesTest(unittest.TestCase):
    def test_rules_apply_to_every_event_but_remove(self):
        # logind sends "change" events at login. A rule that skips them drops its
        # tags, and systemd then stops the camera's services.
        paths = glob.glob(os.path.join(RULES, '*.rules'))
        self.assertEqual(len(paths), 2)
        for path in paths:
            with open(path) as f:
                rules = [line for line in f if line.startswith('ACTION')]
            self.assertEqual(len(rules), 1, path)
            self.assertTrue(rules[0].startswith('ACTION!="remove", '), path)


if __name__ == '__main__':
    unittest.main()
