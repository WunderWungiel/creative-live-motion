import os
import subprocess
import tempfile
import unittest

SCRIPTLETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          'packaging', 'scriptlets.sh')
FUNCTIONS = ('post_install', 'post_upgrade', 'pre_remove', 'post_remove')
RELOADS = ['systemctl daemon-reload', 'systemctl reload user@*.service', 'udevadm control --reload']
STOP_USER = 'systemctl --user --machine=1000@.host stop creative-live-motion@*.service'
STOP_SYSTEM = 'systemctl stop creative-live-motion@*.service'


class ScriptletsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.systemd = os.path.join(self.tmp, 'systemd')
        os.mkdir(self.systemd)

    def run_function(self, function, status=0):
        """Return the commands that the function ran and what it printed."""
        log = os.path.join(self.tmp, 'log')
        open(log, 'w').close()
        stubs = os.path.join(self.tmp, 'bin')
        os.makedirs(stubs, exist_ok=True)
        for name in ('systemctl', 'udevadm', 'loginctl'):
            path = os.path.join(stubs, name)
            with open(path, 'w') as f:
                f.write(f'#!/bin/sh\necho "{name} $*" >>"{log}"\n')
                if name == 'loginctl':
                    f.write('echo "1000 someone no active"\n')
                f.write(f'exit {status}\n')
            os.chmod(path, 0o755)
        # In an empty directory, so that no file matches the unit patterns.
        result = subprocess.run(
            ['sh', '-euc', f'. "$1"; {function}', 'sh', SCRIPTLETS],
            cwd=self.systemd if os.path.isdir(self.systemd) else self.tmp,
            env={'PATH': f'{stubs}:{os.environ["PATH"]}', 'CLM_SYSTEMD_DIR': self.systemd},
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, f'{function}: {result.stderr}')
        with open(log) as f:
            return f.read().splitlines(), result.stdout

    def test_install_reloads(self):
        self.assertEqual(self.run_function('post_install')[0], RELOADS)

    def test_install_message(self):
        output = self.run_function('post_install')[1]
        for text in ('Plug in the camera', 'replug', 'kernel headers', 'Secure Boot'):
            self.assertIn(text, output)

    def test_upgrade_does_not_stop_or_restart(self):
        log, output = self.run_function('post_upgrade')
        self.assertEqual(log, RELOADS)
        self.assertIn('replug', output)

    def test_remove_stops_user_services_first(self):
        # The daemon holds the virtual camera open, so the order matters.
        log = self.run_function('pre_remove')[0]
        self.assertIn(STOP_USER, log)
        self.assertIn(STOP_SYSTEM, log)
        self.assertLess(log.index(STOP_USER), log.index(STOP_SYSTEM))

    def test_remove_reloads_afterwards(self):
        self.assertEqual(self.run_function('post_remove')[0], RELOADS)

    def test_without_systemd_runs_nothing(self):
        os.rmdir(self.systemd)
        for function in FUNCTIONS:
            with self.subTest(function):
                self.assertEqual(self.run_function(function)[0], [])

    def test_failures_do_not_fail_the_package(self):
        for function in FUNCTIONS:
            with self.subTest(function):
                self.assertTrue(self.run_function(function, status=1)[0])


if __name__ == '__main__':
    unittest.main()
