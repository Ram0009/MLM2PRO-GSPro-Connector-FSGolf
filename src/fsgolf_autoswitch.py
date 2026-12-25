"""Reads the distance to the pin from GSPro and switches FS Golf between its
full swing and short game (chipping) modes. Used only with the MEVO+."""
import logging
import re
import time
import traceback
from threading import Event

import win32api
import win32con
import win32gui
from PIL import Image, ImageGrab, ImageOps
from PySide6.QtCore import Signal

from src.worker_base import WorkerBase

PUTT = 'PUTT'
CHIP = 'chip'
FULL = 'full'
MODE_NAMES = {CHIP: 'Short Game', FULL: 'Full Swing'}
DEFAULT_THRESHOLD = 20
MAX_YARDS = 650
CALIBRATION_KEYS = ('pin_top_left', 'pin_bottom_right', 'chip_button', 'full_button', 'gspro_focus')


class TargetWindowError(Exception):
    """A calibrated window is missing, resized or covered, so it is not safe to use."""


class OcrNotInstalled(Exception):
    pass


def default_settings():
    return {'enabled': 'Yes', 'threshold_yards': DEFAULT_THRESHOLD, 'calibration': {}}


def is_calibrated(settings):
    return all(key in settings['calibration'] for key in CALIBRATION_KEYS)


def root_window_at(x, y):
    hwnd = win32gui.WindowFromPoint((x, y))
    return win32gui.GetAncestor(hwnd, win32con.GA_ROOT) if hwnd else 0


def record_point(x, y):
    """Store a screen position relative to the window under it, so that it stays
    correct when that window is moved."""
    hwnd = root_window_at(x, y)
    title = win32gui.GetWindowText(hwnd) if hwnd else ''
    if not title:
        raise TargetWindowError('No application window was found under the mouse.')
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    return {'window': title, 'x': x - left, 'y': y - top, 'width': right - left, 'height': bottom - top}


def locate_point(point):
    """Return (hwnd, x, y) on the screen for a position stored by record_point."""
    hwnd = win32gui.FindWindow(None, point['window'])
    if not hwnd:
        raise TargetWindowError(f"Window '{point['window']}' was not found.")
    if win32gui.IsIconic(hwnd):
        raise TargetWindowError(f"Window '{point['window']}' is minimized.")
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    if (right - left, bottom - top) != (point['width'], point['height']):
        raise TargetWindowError(f"Window '{point['window']}' changed size, please calibrate again.")
    return hwnd, left + point['x'], top + point['y']


def locate_uncovered(point):
    hwnd, x, y = locate_point(point)
    if root_window_at(x, y) != hwnd:
        raise TargetWindowError(f"Window '{point['window']}' is covered by another window.")
    return x, y


def parse_distance(text):
    text = text.upper().strip()
    # GSPro shows putts in feet
    if 'FT' in text or "'" in text:
        return PUTT
    # Only act on an explicit distance in yards
    if 'YD' in text:
        match = re.search(r'\d+', text)
        if match and 1 <= int(match.group()) <= MAX_YARDS:
            return int(match.group())
    return None


def read_distance(calibration):
    _, left, top = locate_point(calibration['pin_top_left'])
    _, right, bottom = locate_point(calibration['pin_bottom_right'])
    image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    # Enlarged grayscale gives cleaner Windows OCR results
    image = ImageOps.grayscale(image)
    image = image.resize((image.width * 2, image.height * 2), Image.Resampling.LANCZOS)
    import winocr
    try:
        result = winocr.recognize_pil_sync(image, lang='en')
    except AssertionError as e:
        raise OcrNotInstalled(
            'Windows English text recognition is not installed. Run this in PowerShell '
            f'as administrator, then restart the connector: {e}') from e
    return parse_distance(result['text'])


def click(x, y):
    win32api.SetCursorPos((x, y))
    time.sleep(0.05)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    time.sleep(0.05)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
    time.sleep(0.1)


def switch_fs_golf(calibration, mode):
    # Check both targets first so that nothing is clicked unless both are usable
    button = locate_uncovered(calibration['chip_button' if mode == CHIP else 'full_button'])
    focus = locate_uncovered(calibration['gspro_focus'])
    original = win32api.GetCursorPos()
    try:
        click(*button)
        click(*focus)
    finally:
        win32api.SetCursorPos(original)


class SwitchDecider:
    """Decides when to switch. A distance has to be read twice in a row so that a
    single misread never causes a switch."""

    def __init__(self):
        self.current_mode = None
        self.last_reading = None

    def update(self, reading, threshold):
        if reading is None:
            return None
        confirmed = reading == self.last_reading
        self.last_reading = reading
        if reading == PUTT or not confirmed:
            return None
        desired = CHIP if reading < threshold else FULL
        return desired if desired != self.current_mode else None


class WorkerFSGolfAutoSwitch(WorkerBase):
    distance = Signal(object)
    switched = Signal(str, int)
    problem = Signal(str)

    INTERVAL = 1.0

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.name = 'WorkerFSGolfAutoSwitch'
        self.decider = SwitchDecider()
        self.last_problem = None
        self._reset = Event()

    def start(self):
        # FS Golf may have been switched by hand while we were not watching
        self._reset.set()
        super().start()

    def run(self):
        self.started.emit()
        while not self._shutdown.wait(self.INTERVAL):
            self._pause.wait()
            if self._shutdown.is_set():
                break
            if self._reset.is_set():
                self._reset.clear()
                self.decider = SwitchDecider()
                self.last_problem = None
            # The webcam handles putts, leave FS Golf alone
            if self.selected_club() == 'PT':
                continue
            try:
                self.check()
                self.last_problem = None
            except TargetWindowError as e:
                self.__report(str(e))
            except OcrNotInstalled as e:
                self.__report(str(e))
                self.stop()
            except Exception as e:
                logging.debug(f'Error in process {self.name}: {format(e)}, {traceback.format_exc()}')
                self.__report(f'{type(e).__name__}: {e}')
        self.finished.emit()

    def check(self):
        settings = self.settings.mevo_plus['auto_switch']
        reading = read_distance(settings['calibration'])
        self.distance.emit(reading)
        mode = self.decider.update(reading, settings['threshold_yards'])
        # The club or state may have changed while the screen was being read
        if mode is None or self.is_paused() or self.selected_club() == 'PT':
            return
        switch_fs_golf(settings['calibration'], mode)
        self.decider.current_mode = mode
        self.switched.emit(mode, reading)

    def __report(self, message):
        # Report a continuing problem once, not every second
        if message != self.last_problem:
            self.last_problem = message
            self.problem.emit(message)
