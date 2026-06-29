# -*- coding: utf-8 -*-
"""
driver_logic.py
Pure driving-time state machine – no Qt, no GPS I/O.
"""

from datetime import datetime, timedelta

# ═══════════════════════ CONFIG ═══════════════════════════════
MAX_TIME        = 240        # วิ – ขับต่อเนื่องสูงสุดต่อรอบ
ALMOST_TIME     = 210        # วิ – เตือนก่อนถึง MAX_TIME
REST_TIME       = 30         # วิ – หยุดนานเท่านี้ → บันทึกเวลาขับ
END_WORK_REST   = 7200       # วิ – หยุดนานเท่านี้ → จบวัน (2 ชม.)
NEW_DAY_WAIT    = 720        # วิ – ต้องพักต่อเนื่อง 12 นาที ก่อนเริ่มวันใหม่
DAY_TOTAL_MAX   = 600        # วิ – ขับรวมสูงสุดต่อวัน
MIN_SPEED       = 1.5        # km/h
SPEED_SAMPLES   = 5


class DriverLogic:
    def __init__(self):
        self.elapsed_time     = 0.0
        self.stop_duration    = 0.0   # นับต่อเรื่อย ๆ ไม่ reset จนกว่าจะขับใหม่
        self.rest_start       = None  # เวลาเริ่มหยุด
        self.new_day_waited   = 0.0
        self.drive_start      = None
        self.max_logged       = False
        self._round_committed = False  # กันบันทึกซ้ำในรอบพักเดียวกัน

        self.round_times   = [0.0, 0.0, 0.0]
        self.current_round = 0
        self.end_of_day    = False

        self._speed_buffer = []
        self.speed         = 0.0

    # ═══ properties ══════════════════════════════════════════
    @property
    def drive_total(self):
        return sum(self.round_times)

    @property
    def rest_remaining(self):
        if self.end_of_day:
            return max(0.0, NEW_DAY_WAIT - self.new_day_waited)
        return -1.0

    @property
    def status(self):
        if self.end_of_day:
            return "WAIT_NEW_DAY"
        if self.speed < MIN_SPEED:
            return "REST"
        if self.drive_total >= DAY_TOTAL_MAX or self.elapsed_time >= MAX_TIME:
            return "OVER"
        if self.elapsed_time >= ALMOST_TIME:
            return "WARN"
        return "DRIVING"

    # ═══ tick ════════════════════════════════════════════════
    def smooth_speed(self, raw: float) -> float:
        self._speed_buffer.append(raw)
        if len(self._speed_buffer) > SPEED_SAMPLES:
            self._speed_buffer.pop(0)
        self.speed = sum(self._speed_buffer) / len(self._speed_buffer)
        return self.speed

    def tick(self, delta: float, speed: float):
        self.speed = speed

        # ── รอวันใหม่ ────────────────────────────────────────
        if self.end_of_day:
            if speed < MIN_SPEED:
                self.new_day_waited += delta
                if self.new_day_waited >= NEW_DAY_WAIT:
                    self._start_new_day()
            else:
                self.new_day_waited = 0.0
            return

        # ── ขับ ──────────────────────────────────────────────
        if speed >= MIN_SPEED:
            if self.current_round >= 3:
                return   # ครบ 3 รอบแล้ว ไม่นับเพิ่ม รอพักจบวัน
            if self.drive_total >= DAY_TOTAL_MAX:
                self._end_of_work("DAY TOTAL MAX")
                return

            # กลับมาขับ → บันทึกเวลาพักที่ผ่านมา แล้ว reset
            if self.rest_start is not None:
                self._write_rest_log()
                self.rest_start       = None
                self._round_committed = False
                # หยุดน้อยกว่า REST_TIME → รวมเข้าเวลาขับ
                if self.stop_duration < REST_TIME:
                    self.elapsed_time += self.stop_duration
                self.stop_duration = 0.0

            if self.drive_start is None:
                self.drive_start = datetime.now()

            self.elapsed_time += delta

        # ── หยุด ─────────────────────────────────────────────
        else:
            if self.drive_start is not None or self.elapsed_time > 0:

                if self.rest_start is None:
                    self.rest_start = datetime.now()

                self.stop_duration += delta

                # ถึง REST_TIME → บันทึกเวลาขับครั้งเดียว นับพักต่อ
                if self.stop_duration >= REST_TIME and self.elapsed_time > 0 and not self._round_committed and not (self.max_logged and self._round_committed):
                    reason = "MAX TIME" if self.max_logged else "REST"
                    self._commit_round(reason)
                    self.elapsed_time     = 0.0
                    self.max_logged       = False
                    self._round_committed = True

                # ถึง END_WORK_REST (2 ชม.) → จบวัน
                if self.stop_duration >= END_WORK_REST:
                    self._end_of_work("END OF WORK")

        # ── MAX_TIME ต่อรอบ: แค่ตั้ง flag รอพัก 30 วิก่อน ──────
        if self.elapsed_time >= MAX_TIME and not self.max_logged:
            self.max_logged = True   # จำไว้ว่าเกิน แต่ยังไม่ commit

    # ═══ internal ════════════════════════════════════════════
    def _commit_round(self, reason: str):
        if self.elapsed_time <= 0:
            return
        self.last_committed_drive = self.elapsed_time   # เก็บไว้ส่ง DB
        if self.current_round < 3:
            self.round_times[self.current_round] = self.elapsed_time
            self.current_round += 1
        self._write_log(reason)
        self.drive_start = None

    def _end_of_work(self, reason: str = "END OF WORK"):
        if self.rest_start is not None:
            self._write_rest_log()
            self.rest_start = None
        if self.elapsed_time > 0 and not self.max_logged:
            self._commit_round(reason)
        self._write_end_of_day()
        self.elapsed_time     = 0.0
        self.stop_duration    = 0.0
        self.max_logged       = False
        self._round_committed = False
        self.end_of_day       = True
        self.new_day_waited   = 0.0

    def _start_new_day(self):
        self.round_times      = [0.0, 0.0, 0.0]  # reset 3 slots
        self.current_round    = 0
        self.end_of_day       = False
        self.new_day_waited   = 0.0
        self._round_committed = False
        print("[NEW DAY] เริ่มนับวันใหม่")

    def _write_rest_log(self):
        if self.rest_start is None:
            return
        end      = datetime.now()
        duration = (end - self.rest_start).total_seconds()
        line = (f"[REST] {self.rest_start.strftime('%Y-%m-%d %H:%M:%S')} → "
                f"{end.strftime('%H:%M:%S')} | "
                f"{duration:.0f}s ({duration/60:.1f} min)\n")
        print(line.strip())
        with open("drive_log.txt", "a", encoding="utf-8") as f:
            f.write(line)

    def _write_log(self, reason: str):
        if self.drive_start is None:
            return
        end  = datetime.now()
        line = (f"[DRIVE] {self.drive_start.strftime('%Y-%m-%d %H:%M:%S')} → "
                f"{end.strftime('%H:%M:%S')} | "
                f"{self.elapsed_time:.1f}s | {reason}\n")
        print(line.strip())
        with open("drive_log.txt", "a", encoding="utf-8") as f:
            f.write(line)

    @staticmethod
    def _write_end_of_day():
        text = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        print("[END OF DAY]", text)
        with open("end_of_day_log.txt", "a", encoding="utf-8") as f:
            f.write(text + "\n")


# ═══════════════════════ PERSISTENCE ══════════════════════════
import json, os

STATE_FILE = "driver_state.json"

def save_state(logic: DriverLogic):
    """บันทึก state ลง JSON ทุกครั้งที่เรียก"""
    state = {
        "elapsed_time"     : logic.elapsed_time,
        "stop_duration"    : logic.stop_duration,
        "new_day_waited"   : logic.new_day_waited,
        "round_times"      : logic.round_times,
        "current_round"    : logic.current_round,
        "end_of_day"       : logic.end_of_day,
        "max_logged"       : logic.max_logged,
        "_round_committed" : logic._round_committed,
        "drive_start"      : logic.drive_start.isoformat()  if logic.drive_start  else None,
        "rest_start"       : logic.rest_start.isoformat()   if logic.rest_start   else None,
        "saved_at"         : datetime.now().isoformat(),
    }
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def load_state(logic: DriverLogic):
    """โหลด state กลับมา และชดเชยเวลาที่หายไปตอนดับเครื่อง"""
    if not os.path.exists(STATE_FILE):
        return

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            s = json.load(f)

        # เวลาที่หายไปตอนดับเครื่อง
        saved_at    = datetime.fromisoformat(s["saved_at"])
        offline_sec = (datetime.now() - saved_at).total_seconds()
        print(f"[STATE] ดับเครื่องไป {offline_sec:.0f} วิ ({offline_sec/60:.1f} นาที)")

        logic.elapsed_time     = s["elapsed_time"]
        logic.round_times      = s["round_times"]
        logic.current_round    = s["current_round"]
        logic.end_of_day       = s["end_of_day"]
        logic.max_logged       = s["max_logged"]
        logic._round_committed = s["_round_committed"]
        logic.drive_start      = datetime.fromisoformat(s["drive_start"]) if s["drive_start"] else None
        logic.rest_start       = datetime.fromisoformat(s["rest_start"])  if s["rest_start"]  else None

        # ── ชดเชยเวลา ───────────────────────────────────────
        if logic.end_of_day:
            # กำลังรอวันใหม่อยู่ → บวกเวลาดับเครื่องเข้า new_day_waited
            logic.new_day_waited = s["new_day_waited"] + offline_sec
            print(f"[STATE] รอวันใหม่สะสม {logic.new_day_waited:.0f} วิ")

        elif s["rest_start"] is not None:
            # กำลังพักอยู่ตอนดับเครื่อง → บวกเวลาดับเข้า stop_duration
            logic.stop_duration = s["stop_duration"] + offline_sec
            print(f"[STATE] พักสะสม {logic.stop_duration:.0f} วิ")

            # ถ้าพักรวมเกิน END_WORK_REST → จบวัน
            if logic.stop_duration >= END_WORK_REST:
                logic._end_of_work("END OF WORK (offline)")
            # ถ้าพักรวมเกิน REST_TIME และยังไม่ได้ commit → commit
            elif logic.stop_duration >= REST_TIME and not logic._round_committed:
                logic._commit_round("REST (offline)")
                logic.elapsed_time    = 0.0
                logic.max_logged      = False
                logic._round_committed = True
        else:
            # ดับเครื่องระหว่างขับ → ถือว่าพักตั้งแต่ตอนดับ
            logic.stop_duration = s["stop_duration"] + offline_sec
            logic.rest_start    = saved_at   # เริ่มพักตั้งแต่ตอนดับ
            logic.drive_start   = None
            logic.new_day_waited = s["new_day_waited"]
            print(f"[STATE] ดับระหว่างขับ นับพักสะสม {logic.stop_duration:.0f} วิ")

            if logic.stop_duration >= END_WORK_REST:
                logic._end_of_work("END OF WORK (offline)")
            elif logic.stop_duration >= REST_TIME and not logic._round_committed:
                logic._commit_round("REST (offline)")
                logic.elapsed_time     = 0.0
                logic.max_logged       = False
                logic._round_committed = True

    except Exception as e:
        print(f"[STATE] โหลด state ไม่ได้: {e}")