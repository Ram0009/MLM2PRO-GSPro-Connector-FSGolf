"""Switching rules. No windows or mouse movement."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src import fsgolf_autoswitch as fs
from src.fsgolf_autoswitch import CHIP, FULL, PUTT


class Parsing(unittest.TestCase):
    def test_text(self):
        for text, expected in {'150 YDS': 150, '9.6 yds': 9, '112.4 YDS': 112, '12 FT': PUTT, "8' 4": PUTT,
                               'YDS': None, '': None, '150': None, '999 YDS': None, '0 YDS': None}.items():
            self.assertEqual(fs.parse_distance(text), expected, text)


class Decisions(unittest.TestCase):
    def run_readings(self, readings):
        decider, switches = fs.SwitchDecider(), []
        for reading in readings:
            mode = decider.update(reading, 20)
            if mode:
                decider.current_mode = mode
                switches.append(mode)
        return switches

    def test_hole(self):
        self.assertEqual(self.run_readings([400, 400, 15, 15, 15, PUTT, PUTT, 380, 380]), [FULL, CHIP, FULL])

    def test_single_misread_ignored(self):
        self.assertEqual(self.run_readings([150, 150, 15, 150, 150]), [FULL])

    def test_unreadable_frames(self):
        self.assertEqual(self.run_readings([None, 18, None, 18]), [CHIP])

    def test_threshold(self):
        self.assertEqual(self.run_readings([20, 20, 19, 19]), [FULL, CHIP])


class Worker(unittest.TestCase):
    def setUp(self):
        settings = mock.Mock(mevo_plus={'auto_switch': dict(fs.default_settings(), calibration={})})
        self.worker = fs.WorkerFSGolfAutoSwitch(settings)
        self.worker._pause.set()

    def check(self, readings, switch):
        with mock.patch.object(fs, 'read_distance', side_effect=readings), \
                mock.patch.object(fs, 'switch_fs_golf', side_effect=switch) as clicks:
            for _ in readings:
                try:
                    self.worker.check()
                except fs.TargetWindowError:
                    pass
        return [call.args[1] for call in clicks.call_args_list]

    def test_retries_when_window_is_covered(self):
        self.assertEqual(self.check([15, 15, 15, 15], [fs.TargetWindowError('covered'), None]), [CHIP, CHIP])

    def test_never_clicks_with_putter(self):
        self.worker.club = 'PT'
        self.assertEqual(self.check([15, 15, 15], None), [])

    def test_never_clicks_when_paused(self):
        self.worker._pause.clear()
        self.assertEqual(self.check([15, 15, 15], None), [])


class Clicking(unittest.TestCase):
    def test_nothing_clicked_if_either_target_is_unusable(self):
        def locate(point):
            if point == 'focus':
                raise fs.TargetWindowError('covered')
            return 1, 1
        with mock.patch.object(fs, 'locate_uncovered', side_effect=locate), mock.patch.object(fs, 'click') as click:
            with self.assertRaises(fs.TargetWindowError):
                fs.switch_fs_golf({'chip_button': 'chip', 'gspro_focus': 'focus'}, CHIP)
            click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
