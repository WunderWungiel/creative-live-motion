import os
import tempfile
import unittest

from creative_live_motion import settings

DEFAULTS = {'controls': {}, 'led': True}


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'sub', 'settings.json')

    def tearDown(self):
        self.dir.cleanup()

    def write(self, text):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, 'w') as f:
            f.write(text)

    def test_missing_settings_give_defaults(self):
        self.assertEqual(settings.load(self.path), DEFAULTS)

    def test_corrupt_settings_give_defaults(self):
        for text in ('{"controls": 3', '[]', '{"controls": [1], "led": "yes"}'):
            self.write(text)
            self.assertEqual(settings.load(self.path), DEFAULTS, text)

    def test_bad_entries_dropped(self):
        self.write('{"controls": {"gain": 12, "gamma": "x", "hue": true}, "led": false}')
        self.assertEqual(settings.load(self.path), {'controls': {'gain': 12}, 'led': False})

    def test_save_is_atomic(self):
        data = {'controls': {'brightness': 20}, 'led': False}
        settings.save(self.path, data)
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ['settings.json'])
        self.assertEqual(settings.load(self.path), data)

    def test_default_path(self):
        old = os.environ.get('XDG_CONFIG_HOME')
        try:
            os.environ['XDG_CONFIG_HOME'] = '/x/cfg'
            self.assertEqual(settings.default_path(), '/x/cfg/creative-live-motion/settings.json')
            del os.environ['XDG_CONFIG_HOME']
            self.assertEqual(settings.default_path(), os.path.expanduser(
                '~/.config/creative-live-motion/settings.json'))
        finally:
            if old is not None:
                os.environ['XDG_CONFIG_HOME'] = old


if __name__ == '__main__':
    unittest.main()
