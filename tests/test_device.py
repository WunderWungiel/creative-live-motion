import os
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      'libexec', 'creative-live-motion-device')


class DeviceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.script = os.path.join(self.tmp, 'creative-live-motion-device')
        shutil.copy(SCRIPT, self.script)
        with open(os.path.join(self.tmp, 'loopback'), 'w') as f:
            f.write('/dev/video9 42\n')
        self.stub('stat', 'echo 42')
        self.stub('systemd-run', f'for arg; do printf "%s\\0" "$arg"; done >"{self.tmp}/job"')
        self.env = {'PATH': f'{self.tmp}/bin:{os.environ["PATH"]}',
                    'RUNTIME_DIRECTORY': self.tmp, 'INVOCATION_ID': 'test'}

    def stub(self, name, body):
        os.makedirs(os.path.join(self.tmp, 'bin'), exist_ok=True)
        path = os.path.join(self.tmp, 'bin', name)
        with open(path, 'w') as f:
            f.write(f'#!/bin/sh\n{body}\n')
        os.chmod(path, 0o755)

    def test_busy_node_is_deleted_after_the_package_is_removed(self):
        self.stub('v4l2loopback-ctl', 'exit 16')  # an app still has it open
        subprocess.run([self.script, 'stop'], env=self.env, check=True)
        with open(os.path.join(self.tmp, 'job')) as f:
            args = f.read().split('\0')[:-1]
        command = [arg for arg in args if not arg.startswith('--')]
        # systemd turns $$ into $ when it runs the job.
        command = [arg.replace('$$', '$') for arg in command]
        os.remove(self.script)
        self.stub('v4l2loopback-ctl', f'echo "$*" >"{self.tmp}/deleted"')
        subprocess.run(command, env=self.env, check=True)
        with open(os.path.join(self.tmp, 'deleted')) as f:
            self.assertEqual(f.read(), 'delete /dev/video9\n')


if __name__ == '__main__':
    unittest.main()
