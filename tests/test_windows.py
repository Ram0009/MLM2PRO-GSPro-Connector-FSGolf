"""Shows small windows for a few seconds to check real screen reading and window
targeting. The mouse is never moved or clicked."""
import ctypes
import os
import sys
import time
import unittest

ctypes.windll.shcore.SetProcessDpiAwareness(2)
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src import fsgolf_autoswitch as fs


def settle():
    for _ in range(12):
        ROOT.update()
        time.sleep(0.03)


ROOT = tk.Tk()
ROOT.title('Auto-switch test window')
ROOT.attributes('-topmost', True)
LABEL = tk.Label(ROOT, bg='#19232b', fg='white', font=('Segoe UI', -28))
LABEL.pack(fill='both', expand=True)


class Windows(unittest.TestCase):
    def setUp(self):
        ROOT.geometry('300x100+300+300')
        LABEL.config(text='150 YDS')
        settle()
        x, y = LABEL.winfo_rootx(), LABEL.winfo_rooty()
        self.calibration = {'pin_top_left': fs.record_point(x + 5, y + 5),
                            'pin_bottom_right': fs.record_point(x + 290, y + 90)}

    def read(self, text):
        LABEL.config(text=text)
        settle()
        return fs.read_distance(self.calibration)

    def test_reading(self):
        self.assertEqual([self.read(t) for t in ('150 YDS', '20 YDS', '19 YDS', '8 YDS', '12 FT', 'hello')],
                         [150, 20, 19, 8, fs.PUTT, None])

    def test_follows_moved_window(self):
        ROOT.geometry('+650+420')
        settle()
        self.assertEqual(self.read('37 YDS'), 37)
        self.assertEqual(fs.locate_uncovered(self.calibration['pin_top_left']),
                         (LABEL.winfo_rootx() + 5, LABEL.winfo_rooty() + 5))

    def test_resized_window_is_refused(self):
        ROOT.geometry('340x120')
        settle()
        with self.assertRaisesRegex(fs.TargetWindowError, 'changed size'):
            fs.locate_uncovered(self.calibration['pin_top_left'])

    def test_covered_window_is_refused(self):
        cover = tk.Toplevel(ROOT)
        cover.title('Cover')
        cover.attributes('-topmost', True)
        cover.geometry('320x140+290+290')
        cover.lift()
        settle()
        try:
            with self.assertRaisesRegex(fs.TargetWindowError, 'covered'):
                fs.locate_uncovered(self.calibration['pin_top_left'])
        finally:
            cover.destroy()
            settle()

    def test_missing_window_is_refused(self):
        with self.assertRaisesRegex(fs.TargetWindowError, 'not found'):
            fs.locate_point(dict(self.calibration['pin_top_left'], window='No such window 123'))


if __name__ == '__main__':
    unittest.main()
