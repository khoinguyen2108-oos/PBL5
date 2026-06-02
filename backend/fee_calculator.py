"""
fee_calculator.py – Tính phí giữ xe theo lượt (flat fee).

==============================================================
THUẬT TOÁN TÍNH PHÍ:
==============================================================

Phí cố định theo loại xe (không tính theo giờ):
  - Xe máy  : 5.000 VNĐ / lượt
  - Ô tô    : 10.000 VNĐ / lượt

Đầu vào:
  - entry_time  : datetime – thời điểm xe vào
  - exit_time   : datetime – thời điểm xe ra
  - vehicle_type: str      – 'motorbike' | 'car'

Đầu ra:
  FeeResult(
    duration_minutes : int  – tổng số phút gửi xe
    fee_vnd          : int  – phí tính bằng VNĐ (cố định theo loại)
    fee_display      : str  – hiển thị dạng "5.000 ₫"
  )
==============================================================
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Any


# ── Biểu phí cố định theo lượt ────────────────────────────────
FLAT_FEE: Dict[str, int] = {
    "motorbike": 5_000,   # VNĐ / lượt
    "car":       10_000,  # VNĐ / lượt
}

VEHICLE_LABEL: Dict[str, str] = {
    "motorbike": "Xe máy",
    "car":       "Ô tô",
}


# ── Data class kết quả ─────────────────────────────────────────
@dataclass
class FeeResult:
    """Kết quả tính phí."""
    duration_minutes: int
    vehicle_type:     str
    vehicle_label:    str
    entry_time_str:   str
    exit_time_str:    str
    fee_vnd:          int

    @property
    def fee_display(self) -> str:
        return _format_vnd(self.fee_vnd)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "duration_minutes": self.duration_minutes,
            "vehicle_type":     self.vehicle_type,
            "vehicle_label":    self.vehicle_label,
            "entry_time":       self.entry_time_str,
            "exit_time":        self.exit_time_str,
            "fee_vnd":          self.fee_vnd,
            "fee_display":      self.fee_display,
        }


# ── Hàm tính phí chính ────────────────────────────────────────
def calculate_fee(
    entry_time:   datetime,
    exit_time:    datetime,
    vehicle_type: str = "motorbike",
) -> FeeResult:
    """
    Tính phí giữ xe cố định theo lượt.

    Quy tắc:
      - Xe máy : 5.000 VNĐ / lượt (bất kể thời gian)
      - Ô tô   : 10.000 VNĐ / lượt
    """
    if vehicle_type not in FLAT_FEE:
        vehicle_type = "motorbike"

    delta = exit_time - entry_time
    duration_minutes = max(0, int(delta.total_seconds() / 60))

    return FeeResult(
        duration_minutes = duration_minutes,
        vehicle_type     = vehicle_type,
        vehicle_label    = VEHICLE_LABEL[vehicle_type],
        entry_time_str   = entry_time.strftime("%H:%M %d/%m/%Y"),
        exit_time_str    = exit_time.strftime("%H:%M %d/%m/%Y"),
        fee_vnd          = FLAT_FEE[vehicle_type],
    )


# ── Helpers ────────────────────────────────────────────────────
def _format_vnd(amount: int) -> str:
    """Format số tiền VNĐ: 5000 → '5.000 ₫'"""
    return f"{amount:,.0f} ₫".replace(",", ".")


def get_rate_config() -> Dict[str, Any]:
    """Trả về biểu phí hiện tại (dùng cho API)."""
    return {
        vtype: {
            "label":       VEHICLE_LABEL[vtype],
            "fee_per_trip": FLAT_FEE[vtype],
            "fee_display":  _format_vnd(FLAT_FEE[vtype]),
            "mode":        "flat_fee",
        }
        for vtype in FLAT_FEE
    }
