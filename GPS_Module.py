# -*- coding: utf-8 -*-
import time


def _is_rpi():
    try:
        with open("/proc/device-tree/model", "r") as f:
            return "Raspberry Pi" in f.read()
    except Exception:
        return False

IS_RPI = _is_rpi()


class GPS:
    def __init__(self, port="/dev/ttyAMA0", baud=9600):
        if IS_RPI:
            import serial                                   # import เฉพาะบน RPi
            self.ser  = serial.Serial(port, baud, timeout=1)
            self._sim = False
        else:
            print("[GPS] Simulation mode (not on RPi)")
            self.ser  = None
            self._sim = True
            self._step = 0

    def read(self):
        if self._sim:
            return self._sim_read()
        line = self.ser.readline()
        return line if b'$GPRMC' in line else None

    # ── NMEA simulator ──────────────────────────────────────
    def _sim_read(self):
        time.sleep(1)
        self._step += 1
        cycle = self._step % 270   # 220 ขับ + 50 หยุด

        # ขับ 220 วิ (ใกล้ ALMOST_TIME=210) → หยุด 50 วิ → วนใหม่
        speed_knots = ((20 + (cycle % 5)) / 1.852) if cycle < 220 else 0.0
        status      = "A"   # sim มี fix ตลอด speed=0 คือหยุด ไม่ใช่ไม่มีสัญญาณ

        lat_dd  = 14.0 + self._step * 0.0001
        lon_dd  = 100.0 + self._step * 0.0001

        now = time.strftime("%H%M%S")
        day = time.strftime("%d%m%y")

        sentence = (f"$GPRMC,{now},{status},"
                    f"{self._dd_to_nmea(lat_dd, 2)},N,"
                    f"{self._dd_to_nmea(lon_dd, 3)},E,"
                    f"{speed_knots:.2f},0.00,{day},,")
        cs   = self._checksum(sentence[1:])
        return f"{sentence}*{cs}\r\n".encode()

    @staticmethod
    def _dd_to_nmea(dd: float, digits: int) -> str:
        deg = int(dd)
        return f"{deg:0{digits}d}{(dd - deg) * 60:07.4f}"

    @staticmethod
    def _checksum(data: str) -> str:
        cs = 0
        for c in data:
            cs ^= ord(c)
        return f"{cs:02X}"