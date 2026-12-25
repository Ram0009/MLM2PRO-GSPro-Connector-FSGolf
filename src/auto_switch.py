from PySide6.QtCore import QObject, QThread
from PySide6.QtWidgets import QGroupBox, QLabel, QPushButton, QVBoxLayout

from src.AutoSwitchForm import AutoSwitchForm
from src.fsgolf_autoswitch import MODE_NAMES, PUTT, WorkerFSGolfAutoSwitch, is_calibrated
from src.log_message import LogMessageSystems, LogMessageTypes
from src.settings import LaunchMonitor


class AutoSwitch(QObject):
    """Main window panel and control of the FS Golf auto-switch. It is only shown,
    and only runs, when the selected launch monitor is the MEVO+."""

    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.__setup_ui()
        self.form = AutoSwitchForm(main_window)
        self.worker = WorkerFSGolfAutoSwitch(main_window.settings)
        self.thread = QThread()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.distance.connect(self.__distance)
        self.worker.switched.connect(self.__switched)
        self.worker.problem.connect(self.__problem)
        self.form.finished.connect(self.refresh)
        main_window.gspro_connection.connected_to_gspro.connect(self.refresh)
        main_window.gspro_connection.disconnected_from_gspro.connect(self.refresh)
        main_window.gspro_connection.club_selected.connect(self.__club_selected)
        self.thread.start()
        self.refresh()

    def __setup_ui(self):
        self.group = QGroupBox('FS Golf Auto-Switch', self.main_window.connector_tab)
        layout = QVBoxLayout(self.group)
        self.toggle_button = QPushButton()
        self.settings_button = QPushButton('Setup')
        self.status_label = QLabel()
        self.distance_label = QLabel()
        self.mode_label = QLabel()
        for label in (self.status_label, self.distance_label, self.mode_label):
            label.setFont(self.main_window.club_selection.font())
            label.setAlignment(self.main_window.club_selection.alignment())
            label.setMargin(5)
            label.setMinimumWidth(150)
        for widget in (self.toggle_button, self.status_label, self.distance_label, self.mode_label, self.settings_button):
            layout.addWidget(widget)
        layout.addStretch()
        # Between the putting and launch monitor panels
        row = self.main_window.horizontalLayout_8
        row.insertWidget(row.indexOf(self.main_window.launch_monitor_groupbox), self.group)
        self.toggle_button.clicked.connect(self.__toggle)
        self.settings_button.clicked.connect(self.__setup)

    @property
    def settings(self):
        return self.main_window.settings.mevo_plus['auto_switch']

    def refresh(self):
        """Run or stop to match the launch monitor, the settings and the GSPro connection."""
        is_mevo = self.main_window.settings.device_id == LaunchMonitor.MEVOPLUS
        enabled = self.settings['enabled'] == 'Yes'
        self.group.setVisible(is_mevo)
        self.toggle_button.setText('Turn Off' if enabled else 'Turn On')
        run = False
        if not enabled:
            self.__status('Off', 'red')
        elif self.form.isVisible():
            self.__status('Paused', 'orange')
        elif not is_calibrated(self.settings):
            self.__status('Not Calibrated', 'orange')
        elif not self.main_window.gspro_connection.connected:
            self.__status('Waiting GSPro', 'red')
        else:
            self.__status('Running', 'green')
            run = is_mevo
        if run != self.worker.is_running():
            self.__label(self.distance_label, 'Distance: -', 'gray')
            self.__label(self.mode_label, 'Mode: -', 'gray')
            if run:
                self.worker.club_selected(self.main_window.gspro_connection.current_club)
                self.worker.start()
            else:
                self.worker.stop()

    def shutdown(self):
        self.worker.shutdown()
        self.thread.quit()
        self.thread.wait()

    def __toggle(self):
        self.settings['enabled'] = 'No' if self.settings['enabled'] == 'Yes' else 'Yes'
        self.main_window.settings.save()
        self.refresh()

    def __setup(self):
        self.form.show()
        self.refresh()

    def __club_selected(self, club_data):
        self.worker.club_selected(club_data['Player']['Club'])

    def __distance(self, reading):
        if not self.worker.is_running():
            return
        self.__status('Running', 'green')
        if reading is None:
            self.__label(self.distance_label, 'Distance: ?', 'orange')
        elif reading == PUTT:
            self.__label(self.distance_label, 'Putting', 'green')
        else:
            self.__label(self.distance_label, f'Distance: {reading} yds', 'green')

    def __switched(self, mode, reading):
        self.__label(self.mode_label, MODE_NAMES[mode], 'blue')
        self.__log(f'Switched FS Golf to {MODE_NAMES[mode]} at {reading} yards')

    def __problem(self, message):
        self.__status('Check Log', 'red')
        self.status_label.setToolTip(message)
        self.__log(message)

    def __log(self, message):
        self.main_window.log_message(LogMessageTypes.ALL, LogMessageSystems.AUTO_SWITCH, message)

    def __status(self, text, color):
        self.status_label.setToolTip('')
        self.__label(self.status_label, text, color)

    @staticmethod
    def __label(label, text, color):
        label.setText(text)
        label.setStyleSheet(f'QLabel {{ background-color : {color}; color : white; }}')
