"""Synthetic Instantel-style recordings for unit tests (no real engineering data).

``Recording`` generates a small deterministic waveform whose component peaks occur at
DIFFERENT samples, and can render it as a full-header CSV, a stripped CSV and an
Instantel-layout PDF whose reported values are computed from the same samples.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from conftest import make_pdf_bytes


@dataclass
class Recording:
    serial: str = "TEST001"
    rate: int = 100
    pre: float = 0.5
    rec: float = 2.0
    stem: str = "TEST001_20260101120000"
    peaks: dict = field(default_factory=lambda: {"Tran": (80, 0.0701), "Vert": (90, 0.0642), "Long": (70, -0.0583)})
    mic_peak: tuple = (150, 0.00173)
    header_time: str = "12:00:00"
    pdf_time: str = "12:00:00"

    @property
    def n(self) -> int:
        return round(self.rate * (self.pre + self.rec))

    @property
    def trigger_idx(self) -> int:
        return round(self.pre * self.rate)

    def samples(self) -> np.ndarray:
        t = np.arange(self.n)
        arr = np.zeros((self.n, 4))
        for c, name in enumerate(["Tran", "Vert", "Long"]):
            idx, val = self.peaks[name]
            arr[:, c] = np.round(0.03 * np.sin(t / (4.0 + c)) * np.exp(-np.abs(t - idx) / 60.0), 4)
            arr[idx, c] = val
            arr[idx - 1, c] = round(np.sign(val) * 0.5 * abs(val), 4)
            arr[idx + 1, c] = round(np.sign(val) * 0.5 * abs(val), 4)
        idx, val = self.mic_peak
        arr[:, 3] = np.round(0.0004 * np.sin(t / 7.0), 5)
        arr[idx, 3] = val
        return arr

    # ---- derived "truth" used to write consistent reports --------------------------------
    def truth(self):
        a = self.samples()
        absmax = np.abs(a).max(axis=0)
        mag = np.sqrt((a[:, :3] ** 2).sum(axis=1))
        return a, absmax, mag

    def csv_stripped(self, trailing_blank=False) -> str:
        a = self.samples()
        rows = ["Tran,Vert,Long,MicL"] + [f"{r[0]:.4f},{r[1]:.4f},{r[2]:.4f},{r[3]:.5f}" for r in a]
        return "\r\n".join(rows) + ("\r\n\r\n" if trailing_blank else "\r\n")

    def csv_full(self, drop=(), extra=None, record_time=None, file_name=None, event_time=None) -> str:
        a, absmax, mag = self.truth()
        rec = record_time if record_time is not None else self.rec
        kv = [("EventType", "Full Waveform"), ("SampleRate", f"{self.rate} sps"), ("Channel", "Tran"),
              ("Channel", "Vert"), ("Channel", "Long"), ("Channel", "Mic"), ("Units", "in/s and psi"),
              ("EventTime", event_time or self.header_time), ("EventDate", "2026-01-01"),
              ("Pre-triggerLength", f"{self.pre:.2f} sec"), ("RecordTime", f"{rec:.2f} sec"),
              ("Trigger", "Long"), ("GeoTriggerLevel", "0.0100 in/s"), ("SerialNumber", self.serial),
              ("Version", "Minimate Pro 4 10.75"), ("FileName", file_name or f"{self.stem}.IDFW"),
              ("Calibration", "October 7, 2026 by Instantel"), ("GpsDistance", "0.0 f"),
              ("TranPPV", f"{absmax[0]:.4f} in/s"), ("VertPPV", f"{absmax[1]:.4f} in/s"),
              ("LongPPV", f"{absmax[2]:.4f} in/s"),
              ("TranTimeofPeak", f"{(np.abs(a[:, 0]).argmax() - self.trigger_idx) / self.rate:.3f} sec"),
              ("PeakVectorSum", f"{mag.max():.4f} in/s"),
              ("PeakVectorSumTimeSum", f"{(mag.argmax() - self.trigger_idx) / self.rate:.3f} sec"),
              ("MicPSPL", f"{absmax[3]:.5f} psi"), ("MicTimeofPeak", f"{(np.abs(a[:, 3]).argmax() - self.trigger_idx) / self.rate:.3f} sec")]
        kv = [p for p in kv if p[0] not in drop] + list(extra or [])
        lines = [f'"{k}","{v}"' for k, v in kv] + ['"Tran","Vert","Long","MicL"']
        lines += [f'"{r[0]:.4f}","{r[1]:.4f}","{r[2]:.4f}","{r[3]:.5f}"' for r in a]
        return "\r\n".join(lines) + "\r\n"

    def pdf(self, ppv_scale=1.0, serial=None, rate=None, vector_time=None) -> bytes:
        a, absmax, mag = self.truth()
        tr = lambda i: (int(np.abs(a[:, i]).argmax()) - self.trigger_idx) / self.rate  # noqa: E731
        v = [absmax[i] * ppv_scale for i in range(3)]
        p1 = [
            "Event Report",
            f"Waveform Trigger Source Long at January 1, 2026 {self.pdf_time} Serial Number {serial or self.serial}",
            "Trigger Level(s) Geo 0.0100 in/s Model Number Minimate Pro 4 10.75",
            "Trigger Level (Mic) Mic 0.00290 psi, 120 dB(L) Battery Level 4.0 volts",
            f"Pre-Trigger/Record Time {self.pre:.2f} sec/{self.rec:.2f} sec (Fixed) Unit Calibration October 7, 2026 by Instantel",
            f"Sample Rate {rate or self.rate} sps Geophone Calibration SE1, October 7, 2026 by Instantel",
            "Setup File Name X.nsb Microphone Calibration SL1, October 7, 2026 by Instantel",
            f"Operator Op Event File Name {self.stem}.IDFW",
            "Job Number 1",
            "GPS Location Latitude Longitude",
            "Notes Source Location 000 0.000 000 0.000",
            "Location: Somewhere Sensor Location",
            "Client: Client Distance 0.0 f",
            "User Name: A User",
            "General: Vibrations",
            "Extended Notes Bank",
            "Post Event Notes No text to be displayed.",
            "ISEE Triaxial Geophone Tran Vert Long USBM RI8507 And OSMRE",
            f"Peak Particle Velocity {v[0]:.4f} in/s {v[1]:.4f} in/s {v[2]:.4f} in/s Velocity versus Frequency (Zero Crossing)",
            "Zero Crossing Frequency 7.1 Hz 7.8 Hz 16.3 Hz",
            f"Time (Relative to Trigger) {tr(0):.3f} sec {tr(1):.3f} sec {tr(2):.3f} sec",
            "Peak Acceleration 0.016 g 0.016 g 0.026 g 10",
            "Peak Displacement 0.002 in 0.002 in 0.002 in",
            "Sensor Check Passed Passed Passed",
            "Frequency 7.4 Hz 7.2 Hz 7.3 Hz 5",
            "Overswing Ratio 4.3 4.5 4.4",
            f"Peak Vector Sum {mag.max():.4f} in/s at {(vector_time if vector_time is not None else (int(mag.argmax()) - self.trigger_idx) / self.rate):.3f} sec",
            "ISEE Linear Microphone",
            f"Peak Sound Pressure Level {absmax[3]:.6f} psi",
            f"Time (Relative to Trigger) {tr(3):.3f} sec",
            "Zero Crossing Frequency 4.9 Hz",
        ]
        p2 = ["FFT Report",
              "Tran - Dominant Frequency 8.8 Hz, Amplitude 0.0014 in/s (Peak Particle Velocity: 0.0701 in/s)",
              "Vert - Dominant Frequency 7.2 Hz, Amplitude 0.0015 in/s (Peak Particle Velocity: 0.0642 in/s)",
              "Long - Dominant Frequency 4.7 Hz, Amplitude 0.0018 in/s (Peak Particle Velocity: 0.0583 in/s)",
              "MicL - Dominant Frequency 3.9 Hz, Amplitude 0.00002 psi (Peak Sound Pressure Level: 0.001311 psi)"]
        return make_pdf_bytes(pages=[p1, p2])
