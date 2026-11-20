import unittest

import gi
gi.require_version('Gst', '1.0')
from gi.repository import GLib, Gst  # noqa: E402

from creative_live_motion import controls, pipeline  # noqa: E402

SW = controls.by_name(controls.SOFTWARE)
TEST_DESC = ('videotestsrc num-buffers=30 is-live=true ! video/x-raw,width=640,height=480 '
             '! rgb2bayer ! video/x-bayer,format=rggb ! bayer2rgb '
             '! videobalance name=balance ! gamma name=gamma ! videoconvert ! fakesink')


def run_loop(seconds):
    loop = GLib.MainLoop()
    GLib.timeout_add(int(seconds * 1000), loop.quit)
    loop.run()


class PipelineTest(unittest.TestCase):
    def test_describe(self):
        desc = pipeline.describe('/dev/video1', '/dev/video2')
        self.assertIn('v4l2src device=/dev/video1 io-mode=mmap', desc)
        self.assertIn('video/x-bayer,format=rggb,width=640,height=480,framerate=13/1', desc)
        self.assertIn('bayer2rgb ! videobalance name=balance ! gamma name=gamma ! videoconvert', desc)
        self.assertIn('video/x-raw,format=YUY2 ! v4l2sink device=/dev/video2 sync=false', desc)

    def test_runs_and_sets(self):
        p = pipeline.Pipeline(None, None, desc=TEST_DESC)
        p.start()
        try:
            run_loop(0.5)
            self.assertEqual(p.pipe.get_state(0)[1], Gst.State.PLAYING)
            p.set_software(SW['brightness'], 50)
            p.set_software(SW['gamma'], 150)
            balance = p.pipe.get_by_name('balance')
            self.assertEqual(balance.get_property('brightness'), 0.5)
            self.assertAlmostEqual(p.pipe.get_by_name('gamma').get_property('gamma'), 1.5)
        finally:
            p.stop()

    def test_values_survive_restart(self):
        p = pipeline.Pipeline(None, None, desc=TEST_DESC)
        p.set_software(SW['contrast'], 150)
        p.start()
        try:
            self.assertEqual(p.pipe.get_by_name('balance').get_property('contrast'), 1.5)
        finally:
            p.stop()

    def test_restarts_after_error(self):
        p = pipeline.Pipeline(None, None, desc='v4l2src device=/nonexistent ! fakesink')
        p.start()
        try:
            run_loop(4)
            self.assertGreaterEqual(p.starts, 2)
        finally:
            p.stop()
        self.assertIsNone(p.pipe)


if __name__ == '__main__':
    unittest.main()
