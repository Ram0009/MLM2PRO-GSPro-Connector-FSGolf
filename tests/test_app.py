"""Runs the real main window off screen, in a temporary folder, against a stand-in GSPro.
Screen reading and mouse clicks are replaced, so nothing on the desktop is touched."""
import json
import logging
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['QT_QPA_FONTDIR'] = r'C:\Windows\Fonts'
WORK = tempfile.mkdtemp()
os.chdir(WORK)

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

for name in ('information', 'warning'):
    setattr(QMessageBox, name, staticmethod(lambda *a, **k: None))

from src import AutoSwitchForm as form_module, fsgolf_autoswitch as fs
from src.MainWindow import MainWindow
from src.ctype_screenshot import ScreenMirrorWindow
from src.settings import LaunchMonitor

app = QApplication.instance() or QApplication([])
fs.WorkerFSGolfAutoSwitch.INTERVAL = 0.05


def point(window, x, y):
    return {'window': window, 'x': x, 'y': y, 'width': 1000, 'height': 800}


CALIBRATION = {'pin_top_left': point('GSPro', 10, 10), 'pin_bottom_right': point('GSPro', 110, 50),
               'chip_button': point('FS GOLF PC 2.0', 10, 10), 'full_button': point('FS GOLF PC 2.0', 90, 10),
               'gspro_focus': point('GSPro', 500, 500)}


def new_window():
    # The connector deletes its log at startup, so release the previous window's
    for handler in list(logging.getLogger().handlers):
        handler.close()
        logging.getLogger().removeHandler(handler)
    return MainWindow(app)


def wait(condition, seconds=5):
    end = time.time() + seconds
    while time.time() < end and not condition():
        app.processEvents()
        time.sleep(0.01)
    return condition()


class App(unittest.TestCase):
    def setUp(self):
        self.reading, self.clicks = None, []
        for patch in (mock.patch.object(fs, 'read_distance', side_effect=lambda c: self.reading),
                      mock.patch.object(form_module, 'read_distance', side_effect=lambda c: self.reading),
                      mock.patch.object(fs, 'switch_fs_golf', side_effect=lambda c, mode: self.clicks.append(mode)),
                      mock.patch.object(ScreenMirrorWindow, 'find_window', return_value=1)):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(self.server.close)
        self.client = None
        shutil.rmtree('appdata', ignore_errors=True)

    def open(self, device, calibration=None, old_settings=False):
        # First start creates the settings file, like a new install
        window = new_window()
        window.close()
        path = os.path.join('appdata', 'settings.json')
        with open(path) as f:
            settings = json.load(f)
        settings['device_id'] = device
        settings['port'] = self.server.getsockname()[1]
        if old_settings:
            del settings['mevo_plus']['auto_switch']
        else:
            settings['mevo_plus']['auto_switch']['calibration'] = calibration or {}
        with open(path, 'w') as f:
            json.dump(settings, f)
        self.window = new_window()
        self.window.show()
        self.addCleanup(self.window.close)
        self.panel = self.window.auto_switch
        app.processEvents()

    def connect(self):
        accepted = []
        threading.Thread(target=lambda: accepted.append(self.server.accept()[0]), daemon=True).start()
        self.window.gspro_connection.connect_to_gspro()
        self.assertTrue(wait(lambda: accepted and self.window.gspro_connection.connected))
        self.client = accepted[0]
        self.addCleanup(self.client.close)

    def club(self, club):
        self.client.sendall(json.dumps({'Code': 201, 'Message': 'GSPro Player Information',
                                        'Player': {'Handed': 'RH', 'Club': club}}).encode())
        self.assertTrue(wait(lambda: self.panel.worker.selected_club() == club))

    def test_mevo_full_flow(self):
        self.open(LaunchMonitor.MEVOPLUS, CALIBRATION)
        self.assertTrue(self.panel.group.isVisible())
        self.assertEqual(self.panel.status_label.text(), 'Waiting GSPro')
        self.reading = 150
        wait(lambda: False, 0.3)
        self.assertEqual(self.clicks, [])
        self.connect()
        self.club('I7')
        self.assertTrue(wait(lambda: self.clicks == ['full']))
        self.reading = 15
        self.assertTrue(wait(lambda: self.clicks == ['full', 'chip']))
        self.assertTrue(wait(lambda: self.panel.mode_label.text() == 'Short Game'))
        self.assertEqual(self.panel.distance_label.text(), 'Distance: 15 yds')
        if os.environ.get('SCREENSHOT'):
            self.window.grab().save(os.environ['SCREENSHOT'])
        self.club('PT')
        self.reading = 200
        wait(lambda: False, 0.4)
        self.assertEqual(self.clicks, ['full', 'chip'])
        self.club('DR')
        self.assertTrue(wait(lambda: self.clicks == ['full', 'chip', 'full']))
        # Turning it off stops switching and is remembered
        self.panel.toggle_button.click()
        self.reading = 10
        wait(lambda: False, 0.4)
        self.assertEqual(len(self.clicks), 3)
        with open(os.path.join('appdata', 'settings.json')) as f:
            self.assertEqual(json.load(f)['mevo_plus']['auto_switch']['enabled'], 'No')
        self.panel.toggle_button.click()
        self.assertTrue(wait(lambda: self.clicks[3:] == ['chip']))
        self.window.gspro_connection.disconnect_from_gspro()
        self.assertEqual(self.panel.status_label.text(), 'Waiting GSPro')
        self.assertFalse(self.panel.worker.is_running())

    def test_other_launch_monitor_never_switches(self):
        self.open(LaunchMonitor.R50, CALIBRATION)
        self.assertFalse(self.panel.group.isVisible())
        self.reading = 15
        self.connect()
        self.club('I7')
        wait(lambda: False, 0.4)
        self.assertEqual(self.clicks, [])

    def test_settings_from_original_connector(self):
        self.open(LaunchMonitor.MEVOPLUS, old_settings=True)
        self.assertEqual(self.panel.status_label.text(), 'Not Calibrated')
        self.assertEqual(self.window.settings.mevo_plus['offline_mode'], 'No')

    def test_changing_launch_monitor_in_settings(self):
        self.open(LaunchMonitor.R50, CALIBRATION)
        form = self.window.settings_form
        form.show()
        form.launch_monitor_combo.setCurrentText(LaunchMonitor.MEVOPLUS)
        form.save_button.click()
        self.assertTrue(self.panel.group.isVisible())
        self.assertEqual(self.window.settings.mevo_plus['auto_switch']['calibration'], CALIBRATION)
        form.close()

    def test_mlm2pro_bluetooth_does_not_crash(self):
        self.open(LaunchMonitor.MLM2PRO_BT)
        self.window.start_server_button.click()
        self.assertFalse(self.panel.group.isVisible())

    def test_calibration(self):
        self.open(LaunchMonitor.MEVOPLUS)
        self.connect()
        self.panel.settings_button.click()
        form = self.panel.form
        self.assertFalse(form.test_button.isEnabled())
        form.calibrate_button.click()
        points = [CALIBRATION['pin_top_left'],
                  CALIBRATION['pin_top_left'],            # zero-size box: rejected
                  CALIBRATION['pin_bottom_right'],
                  point('GSPro', 300, 300),               # button in the wrong window: rejected
                  CALIBRATION['chip_button'],
                  CALIBRATION['chip_button'],             # same button twice: rejected
                  CALIBRATION['full_button'], CALIBRATION['gspro_focus']]
        self.reading = 12
        with mock.patch.object(form_module, 'record_point', side_effect=points):
            steps = []
            for _ in points:
                QTest.keyClick(form.instructions, Qt.Key_Return)
                steps.append(form.step)
        self.assertEqual(steps, [1, 1, 2, 2, 3, 3, 4, None])
        self.assertIn('12 yards, which uses Short Game', form.instructions.text())
        self.assertEqual(self.panel.status_label.text(), 'Paused')
        form.threshold.setValue(30)
        with open(os.path.join('appdata', 'settings.json')) as f:
            saved = json.load(f)['mevo_plus']['auto_switch']
        self.assertEqual((saved['calibration'], saved['threshold_yards']), (CALIBRATION, 30))
        # Escape cancels calibration without closing or losing the saved one
        form.calibrate_button.click()
        QTest.keyClick(form.instructions, Qt.Key_Escape)
        self.assertTrue(form.isVisible())
        self.assertEqual(self.panel.settings['calibration'], CALIBRATION)
        form.close_button.click()
        self.assertFalse(form.isVisible())
        self.assertTrue(wait(lambda: self.clicks == ['chip']))


if __name__ == '__main__':
    try:
        unittest.main()
    finally:
        os.chdir(ROOT)
