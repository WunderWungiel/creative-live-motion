import glob
import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class InstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = tmp.name
        self.make('install')

    def make(self, target):
        # Not the PREFIX or make flags of a surrounding package build.
        env = {k: v for k, v in os.environ.items()
               if k not in ('PREFIX', 'DESTDIR', 'MAKEFLAGS', 'MFLAGS', 'MAKELEVEL')}
        subprocess.run(['make', '-C', ROOT, target, f'DESTDIR={self.dest}'],
                       check=True, capture_output=True, env=env)

    def test_installs_every_module(self):
        source = os.path.join(ROOT, 'libexec')
        modules = glob.glob(os.path.join(source, 'creative_live_motion/**/*.py'), recursive=True)
        self.assertTrue(modules)
        for module in modules:
            installed = os.path.join(self.dest, 'usr/lib/creative-live-motion',
                                     os.path.relpath(module, source))
            self.assertTrue(os.path.isfile(installed), installed)

    def test_bytecode_ignores_timestamps(self):
        # Packaging tools rewrite timestamps, which would make ordinary bytecode stale.
        compiled = glob.glob(os.path.join(self.dest, '**/*.pyc'), recursive=True)
        self.assertTrue(compiled)
        for path in compiled:
            with open(path, 'rb') as f:
                data = f.read(8)
            self.assertEqual(int.from_bytes(data[4:8], 'little'), 0b11, path)

    def test_uninstall_leaves_no_files(self):
        self.make('uninstall')
        left = [os.path.join(folder, name)
                for folder, folders, files in os.walk(self.dest)
                for name in files + [d for d in folders if os.path.islink(os.path.join(folder, d))]]
        self.assertEqual(left, [])


if __name__ == '__main__':
    unittest.main()
