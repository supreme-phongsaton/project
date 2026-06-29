# -*- coding: utf-8 -*-
import sys
import time
from datetime import datetime

from PySide6.QtWidgets import QApplication, QMainWindow
from PySide6.QtCore    import QTimer, Qt

from driver_Copy_ui import Ui_MainWindow
from driver_logic   import DriverLogic, MIN_SPEED, REST_TIME, save_state, load_state, STATE_FILE
from gps_worker     import GpsWorker

GPS_PORT = "/dev/ttyAMA0"
GPS_BAUD = 9600

_C = {
    "DRIVING":      ("#00FF7F", "rgba(0,255,127,20)"),
    "WARN":         ("#FFD700", "rgba(255,215,0,20)"),
    "OVER":         ("#FF3333", "rgba(255,51,51,20)"),
    "REST":         ("#00BFFF", "rgba(0,191,255,20)"),
    "WAIT_NEW_DAY": ("#FF8C00", "rgba(255,140,0,20)"),
}
_STATUS_TEXT = {
    "DRIVING":      "DRIVING",
    "WARN":         "Warning",
    "OVER":         "OVER TIME",
    "REST":         "REST",
    "WAIT_NEW_DAY": "WAIT NEW DAY",
}

GPS_CHECK_INTERVAL = 5


def _fmt(seconds: float) -> str:
    s = max(0, int(seconds))
    h, r = divmod(s, 3600)
    m, sc = divmod(r, 60)
    return f"{h:02d}:{m:02d}:{sc:02d}"


class DriverApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.ui    = Ui_MainWindow()
        self.ui.setupUi(self)
        self.logic = DriverLogic()
        load_state(self.logic)   # โหลด state จากครั้งก่อน

        self._gps_fixed   = False
        self._last_gps_t  = time.time()
        self._last_tick_t = time.time()

        self.worker = GpsWorker(port=GPS_PORT, baud=GPS_BAUD)
        self.worker.data_ready.connect(self._on_gps_data)
        self.worker.no_fix.connect(self._on_no_fix)
        self.worker.no_gps.connect(self._on_no_gps)
        self.worker.start()

        self._fix_timer = QTimer()
        self._fix_timer.setInterval(GPS_CHECK_INTERVAL * 1000)
        self._fix_timer.timeout.connect(self._check_fix_timeout)
        self._fix_timer.start()

        self._clock = QTimer()
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._update_clock)
        self._clock.start()

        self._set_no_gps()
        self._update_clock()

    # ─── center widgets after render ─────────────────────────
    def _center_widgets(self):
        for widget, frame in [
            (self.ui.Driving_Val,    self.ui.frame_2),
            (self.ui.Speed,          self.ui.frame_3),
            (self.ui.Driving_Status, self.ui.Status_frame),
        ]:
            widget.adjustSize()
            new_x = (frame.width() - widget.width()) // 2
            widget.move(new_x, widget.y())

    def _center_status(self):
        """เรียกหลัง setText เพื่อ center Driving_Status ใหม่"""
        w = self.ui.Driving_Status
        w.adjustSize()
        new_x = (self.ui.Status_frame.width() - w.width()) // 2
        w.move(new_x, w.y())

    # ─── keyboard (sim only) ─────────────────────────────────
    def keyPressEvent(self, event):
        from GPS_Module import IS_RPI
        if not IS_RPI and event.key() == Qt.Key.Key_S:
            self.worker.force_stop = not self.worker.force_stop
            state = "STOP" if self.worker.force_stop else "DRIVE"
            print(f"[SIM] S → {state}")
        if not IS_RPI and event.key() == Qt.Key.Key_R:
            import os
            if os.path.exists(STATE_FILE):
                os.remove(STATE_FILE)
            self.logic.__init__()   # reset หลังลบไฟล์ ป้องกัน load_state โหลดกลับ
            print("[SIM] R → RESET")
        super().keyPressEvent(event)

    # ─── GPS callbacks ───────────────────────────────────────
    def _on_gps_data(self, lat, lon, raw_speed, t_str, d_str):
        now   = time.time()
        delta = now - self._last_tick_t
        self._last_tick_t = now
        self._last_gps_t  = now

        speed = self.logic.smooth_speed(raw_speed)
        self.logic.tick(delta, speed)
        save_state(self.logic)

        if not self._gps_fixed:
            self._gps_fixed = True
            self._set_fixed()

        self._refresh_ui(lat, lon, speed)

    def _on_no_fix(self):
        """เจอ GPS แต่ยังหาตำแหน่งไม่ได้"""
        self.logic.smooth_speed(0)
        self._last_gps_t  = time.time()
        self._gps_fixed   = False
        self.ui.GPS_Status.setText("NO FIX")
        self.ui.GPS_Status.setStyleSheet("color: #FFD700; font: 12pt 'Segoe UI';")
        self.ui.Latitude.setText("None")
        self.ui.Longtitude.setText("None")

    def _on_no_gps(self):
        """ไม่ได้รับข้อมูลจาก GPS เลย"""
        # ไม่ reset _last_gps_t เพราะยังไม่เจออุปกรณ์
        pass   # ให้ _check_fix_timeout จัดการแทน

    # ─── GPS status display ──────────────────────────────────
    def _set_no_gps(self):
        """ไม่พบ GPS"""
        self._gps_fixed = False
        self.ui.GPS_Status.setText("NO GPS")
        self.ui.GPS_Status.setStyleSheet("color: #FF3333; font: 12pt 'Segoe UI';")
        self.ui.Latitude.setText("None")
        self.ui.Longtitude.setText("None")

    def _set_fixed(self):
        """GPS fix สมบูรณ์"""
        self.ui.GPS_Status.setText("GPS FIXED")
        self.ui.GPS_Status.setStyleSheet("color: #00FF7F; font: 12pt 'Segoe UI';")

    def _check_fix_timeout(self):
        """ถ้าไม่ได้รับข้อมูลนานเกิน GPS_CHECK_INTERVAL → NO GPS"""
        if time.time() - self._last_gps_t > GPS_CHECK_INTERVAL:
            self._set_no_gps()

    # ─── Clock ───────────────────────────────────────────────
    def _update_clock(self):
        now = datetime.now()
        self.ui.Time.setText(now.strftime("%H:%M:%S"))
        self.ui.Date.setText(now.strftime("%d/%m/%Y"))

    # ─── UI refresh ──────────────────────────────────────────
    def _refresh_ui(self, lat, lon, speed):
        ui = self.ui
        lg = self.logic

        ui.Speed.setText(f"{speed:.1f}")
        ui.Latitude.setText(f"{lat:.5f}")
        ui.Longtitude.setText(f"{lon:.5f}")

        ui.Driving_Val.setText(_fmt(lg.elapsed_time))
        ui.Rest_val.setText(_fmt(min(lg.stop_duration, REST_TIME)))

        rt = lg.round_times + [0.0] * 3   # ป้องกัน index error
        ui.Drive_R1_Val.setText(_fmt(rt[0]))
        ui.Drive_R2_val.setText(_fmt(rt[1]))
        ui.Drive_R3_Val.setText(_fmt(rt[2]))
        ui.Drive_total.setText(_fmt(lg.drive_total))

        remaining = lg.rest_remaining
        if remaining >= 0:
            ui.Rest_Next.setText(_fmt(remaining))
        else:
            ui.Rest_Next.setText("--:--:--")

        # แสดงเวลาพักสะสมระหว่างรอวันใหม่
        if lg.end_of_day:
            ui.Rest_val.setText(_fmt(lg.new_day_waited))

        self._apply_status(lg.status)

    def _apply_status(self, status: str):
        ui        = self.ui
        col, tint = _C[status]
        txt       = _STATUS_TEXT[status]

        ui.Driving_Status.setText(txt)
        ui.Driving_Status.setStyleSheet(f"color: {col}; font: 24pt 'Segoe UI';")
        self._center_status()

        frame_style = (f"background-color: {tint}; "
                       f"border: 1px solid {col}; border-radius: 4px;")
        ui.frame_2.setStyleSheet(f"QFrame#frame_2 {{ {frame_style} }}")
        ui.Status_frame.setStyleSheet(f"QFrame#Status_frame {{ {frame_style} }}")

    # ─── cleanup ─────────────────────────────────────────────
    def closeEvent(self, event):
        self.worker.stop()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DriverApp()
    window.show()
    QTimer.singleShot(0, window._center_widgets)
    sys.exit(app.exec())