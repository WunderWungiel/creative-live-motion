import unittest

from creative_live_motion import controls, v4l2


class ControlsTest(unittest.TestCase):
    def test_ioctl_numbers(self):
        self.assertEqual(v4l2.VIDIOC_G_CTRL, 0xC008561B)
        self.assertEqual(v4l2.VIDIOC_S_CTRL, 0xC008561C)
        self.assertEqual(v4l2.VIDIOC_QUERYCTRL, 0xC0445624)

    def test_queryctrl_layout(self):
        self.assertEqual(v4l2.QUERYCTRL.size, 68)

    def test_software_table(self):
        names = [c.name for c in controls.SOFTWARE]
        self.assertEqual(names, ['brightness', 'contrast', 'saturation', 'hue', 'gamma'])
        gamma = controls.by_name(controls.SOFTWARE)['gamma']
        self.assertEqual((gamma.min, gamma.max, gamma.step, gamma.default), (10, 300, 1, 100))
        self.assertEqual((gamma.element, gamma.prop), ('gamma', 'gamma'))

    def test_hardware_ids(self):
        self.assertEqual(controls.HARDWARE, {'exposure': 0x00980911, 'gain': 0x00980913})

    def test_clamp(self):
        sw = controls.by_name(controls.SOFTWARE)
        self.assertEqual(controls.clamp(sw['brightness'], 500), 100)
        self.assertEqual(controls.clamp(sw['contrast'], -5), 0)
        self.assertEqual(controls.clamp(sw['hue'], -40), -40)

    def test_software_scale(self):
        sw = controls.by_name(controls.SOFTWARE)
        self.assertEqual(controls.element_value(sw['gamma'], 150), 1.5)
        self.assertEqual(controls.element_value(sw['brightness'], -25), -0.25)


if __name__ == '__main__':
    unittest.main()
