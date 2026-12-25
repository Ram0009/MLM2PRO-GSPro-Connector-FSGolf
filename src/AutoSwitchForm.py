import win32api
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout

from src.fsgolf_autoswitch import (CALIBRATION_KEYS, MODE_NAMES, CHIP, FULL, PUTT, is_calibrated,
                                   read_distance, record_point)

MIN_BOX_SIZE = 8

STEPS = {
    'pin_top_left': "the TOP-LEFT corner of the 'Distance to Pin' box in GSPro\n(include the number and YDS/FT)",
    'pin_bottom_right': "the BOTTOM-RIGHT corner of the 'Distance to Pin' box in GSPro\n(include the number and YDS/FT)",
    'chip_button': "the 'Short Game / Chipping' button in FS Golf",
    'full_button': "the 'Full Swing' button in FS Golf",
    'gspro_focus': "an empty spot in GSPro\n(clicked after each switch to return to GSPro)"
}


class AutoSwitchForm(QDialog):
    """Settings and calibration for the FS Golf auto-switch."""

    def __init__(self, main_window):
        super().__init__(main_window)
        self.settings = main_window.settings
        self.step = None
        self.points = {}
        self.setWindowTitle('FS Golf Auto-Switch')
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        self.instructions = QLabel()
        self.instructions.setWordWrap(True)
        self.instructions.setMinimumHeight(110)
        self.instructions.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.instructions)
        row = QHBoxLayout()
        row.addWidget(QLabel('Use Short Game mode when closer than (yards):'))
        self.threshold = QSpinBox()
        self.threshold.setRange(2, 150)
        self.threshold.valueChanged.connect(self.__save_threshold)
        row.addWidget(self.threshold)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.calibrate_button = QPushButton('Calibrate')
        self.test_button = QPushButton('Test reading')
        self.close_button = QPushButton('Close')
        for button in (self.calibrate_button, self.test_button, self.close_button):
            button.setAutoDefault(False)
            row.addWidget(button)
        layout.addLayout(row)
        self.calibrate_button.clicked.connect(self.start_calibration)
        self.test_button.clicked.connect(self.test_reading)
        self.close_button.clicked.connect(self.reject)

    @property
    def auto_switch(self):
        return self.settings.mevo_plus['auto_switch']

    def showEvent(self, event):
        super().showEvent(event)
        self.threshold.setValue(self.auto_switch['threshold_yards'])
        self.__end_calibration()
        if is_calibrated(self.auto_switch):
            self.instructions.setText('Calibrated. Calibrate again if GSPro or FS Golf changes size.')
        else:
            self.instructions.setText('Not calibrated yet.\n\nSelect your device in the connector first, then open GSPro on a hole '
                                      'and FS Golf in its usual position, and press Calibrate.')

    def reject(self):
        # Escape, Close and X cancel a calibration first, then close the window
        if self.step is not None:
            self.__end_calibration()
            self.instructions.setText('Calibration cancelled. Nothing was changed.')
        else:
            super().reject()

    def start_calibration(self):
        self.step = 0
        self.points = {}
        self.calibrate_button.setEnabled(False)
        self.test_button.setEnabled(False)
        self.threshold.setEnabled(False)
        self.instructions.setFocus()
        self.__show_step()

    def __end_calibration(self):
        self.step = None
        self.calibrate_button.setEnabled(True)
        self.threshold.setEnabled(True)
        self.test_button.setEnabled(is_calibrated(self.auto_switch))

    def __show_step(self, error=''):
        text = (f'Step {self.step + 1} of {len(CALIBRATION_KEYS)}\n\nHover the mouse over '
                f'{STEPS[CALIBRATION_KEYS[self.step]]},\nthen press ENTER without clicking. Escape cancels.')
        self.instructions.setText(f'{error}\n\n{text}' if error else text)

    def keyPressEvent(self, event):
        if self.step is not None and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                self.record(*win32api.GetCursorPos())
            return
        super().keyPressEvent(event)

    def record(self, x, y):
        key = CALIBRATION_KEYS[self.step]
        try:
            point = record_point(x, y)
            self.__check(key, point)
        except Exception as e:
            self.__show_step(f'{e} Please try again.')
            return
        self.points[key] = point
        self.step += 1
        if self.step < len(CALIBRATION_KEYS):
            self.__show_step()
            return
        self.auto_switch['calibration'] = self.points
        self.settings.save()
        self.__end_calibration()
        self.test_reading()

    def __check(self, key, point):
        if point['window'] in (self.windowTitle(), self.parent().windowTitle()):
            raise ValueError('That is the connector, not GSPro or FS Golf.')
        first = self.points.get('pin_top_left')
        if key == 'pin_bottom_right':
            if point['window'] != first['window']:
                raise ValueError('Both corners must be in the GSPro window.')
            if point['x'] - first['x'] < MIN_BOX_SIZE or point['y'] - first['y'] < MIN_BOX_SIZE:
                raise ValueError('This must be below and to the right of the first corner.')
        elif key in ('chip_button', 'full_button') and point['window'] == first['window']:
            raise ValueError('That is GSPro, not FS Golf.')
        elif key == 'gspro_focus' and point['window'] != first['window']:
            raise ValueError('That is not the GSPro window.')
        if key == 'full_button':
            chip = self.points['chip_button']
            if point['window'] != chip['window']:
                raise ValueError('Both buttons must be in the FS Golf window.')
            if (point['x'], point['y']) == (chip['x'], chip['y']):
                raise ValueError('That is the same spot as the Short Game button.')

    def test_reading(self):
        try:
            reading = read_distance(self.auto_switch['calibration'])
        except Exception as e:
            self.instructions.setText(f'Could not test the reading: {e}')
            return
        if reading is None:
            text = ('Calibration saved, but no distance could be read. Make sure GSPro shows the distance and nothing '
                    'covers it, or calibrate again with a little more space around the number and YDS.')
        elif reading == PUTT:
            text = 'Read: a distance in feet (putting, FS Golf is left alone).'
        else:
            mode = CHIP if reading < self.auto_switch['threshold_yards'] else FULL
            text = f'Read: {reading} yards, which uses {MODE_NAMES[mode]} mode.'
        self.instructions.setText(text)

    def __save_threshold(self, value):
        if value != self.auto_switch['threshold_yards']:
            self.auto_switch['threshold_yards'] = value
            self.settings.save()
