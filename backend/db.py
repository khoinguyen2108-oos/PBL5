"""
db.py – Quản lý cơ sở dữ liệu SQLite cho hệ thống bãi giữ xe.

Bảng `vehicles`:
  id          INTEGER PRIMARY KEY AUTOINCREMENT
  plate       TEXT     – biển số xe (đã chuẩn hóa)
  entry_time  TEXT     – ISO8601, thời điểm vào
  exit_time   TEXT     – ISO8601, thời điểm ra (NULL nếu xe vẫn trong bãi)
  vehicle_type TEXT    – 'motorbike' | 'car'
  fee         REAL     – phí tính bằng VNĐ (NULL nếu chưa ra)
  duration_min INTEGER – số phút gửi xe
  entry_image TEXT     – base64 JPEG ảnh khi vào
  exit_image  TEXT     – base64 JPEG ảnh khi ra
  status      TEXT     – 'inside' | 'exited'
"""

import sqlite3
import os
from datetime import datetime
from typing import Optional, List, Dict, Any

DB_PATH = os.path.join(os.path.dirname(__file__), "parking.db")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Khởi tạo database và bảng nếu chưa có."""
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vehicles (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                plate        TEXT    NOT NULL,
                entry_time   TEXT    NOT NULL,
                exit_time    TEXT,
                vehicle_type TEXT    NOT NULL DEFAULT 'motorbike',
                fee          REAL,
                duration_min INTEGER,
                entry_image  TEXT,
                exit_image   TEXT,
                status       TEXT    NOT NULL DEFAULT 'inside'
            )
        """)
        conn.commit()


def vehicle_entry(plate: str, vehicle_type: str = "motorbike", image_b64: str = "") -> int:
    """Ghi nhận xe vào bãi. Trả về ID bản ghi."""
    now = datetime.now().isoformat()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO vehicles (plate, entry_time, vehicle_type, entry_image, status)
               VALUES (?, ?, ?, ?, 'inside')""",
            (plate, now, vehicle_type, image_b64),
        )
        conn.commit()
        return cur.lastrowid


def vehicle_exit(plate: str, fee: float, duration_min: int, image_b64: str = "") -> Optional[Dict]:
    """
    Ghi nhận xe ra bãi. Cập nhật phí và thời gian ra.
    Trả về bản ghi xe nếu tìm thấy, None nếu không có xe trong bãi.
    """
    now = datetime.now().isoformat()
    with get_conn() as conn:
        # Tìm xe đang ở trong bãi (status = 'inside'), mới nhất
        row = conn.execute(
            "SELECT * FROM vehicles WHERE plate=? AND status='inside' ORDER BY entry_time DESC LIMIT 1",
            (plate,)
        ).fetchone()

        if not row:
            return None

        conn.execute(
            """UPDATE vehicles
               SET exit_time=?, fee=?, duration_min=?, exit_image=?, status='exited'
               WHERE id=?""",
            (now, fee, duration_min, image_b64, row["id"]),
        )
        conn.commit()

        return {**dict(row), **{
            "exit_time": now,
            "fee": fee,
            "duration_min": duration_min,
            "status": "exited",
        }}


def get_history(limit: int = 50) -> List[Dict]:
    """Lấy lịch sử xe, mới nhất trước."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM vehicles ORDER BY entry_time DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_inside_vehicles() -> List[Dict]:
    """Lấy danh sách xe đang trong bãi."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM vehicles WHERE status='inside' ORDER BY entry_time DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_vehicle_if_inside(plate: str) -> Optional[Dict]:
    """
    Kiểm tra xe có đang trong bãi không.
    Trả về bản ghi mới nhất nếu xe đang 'inside', None nếu không có.
    """
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM vehicles WHERE plate=? AND status='inside' ORDER BY entry_time DESC LIMIT 1",
            (plate,)
        ).fetchone()
        return dict(row) if row else None


def get_stats() -> Dict[str, Any]:
    """Thống kê tổng hợp: số xe hôm nay, doanh thu, xe đang trong bãi."""
    today = datetime.now().strftime("%Y-%m-%d")
    with get_conn() as conn:
        total_today = conn.execute(
            "SELECT COUNT(*) FROM vehicles WHERE entry_time LIKE ?", (f"{today}%",)
        ).fetchone()[0]

        revenue_today = conn.execute(
            "SELECT COALESCE(SUM(fee), 0) FROM vehicles WHERE exit_time LIKE ? AND status='exited'",
            (f"{today}%",)
        ).fetchone()[0]

        inside_count = conn.execute(
            "SELECT COUNT(*) FROM vehicles WHERE status='inside'"
        ).fetchone()[0]

    return {
        "total_today": total_today,
        "revenue_today": int(revenue_today),
        "inside_count": inside_count,
    }


def count_inside_by_type(vehicle_type: str) -> int:
    """Dem so xe dang trong bai theo loai (motorbike | car)."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM vehicles WHERE status='inside' AND vehicle_type=?",
            (vehicle_type,)
        ).fetchone()
        return row[0] if row else 0


def clear_all_history() -> int:
    """Xoa toan bo lich su xe (ca inside lan exited). Tra ve so ban ghi da xoa."""
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
        conn.execute("DELETE FROM vehicles")
        conn.commit()
        return count


def get_daily_revenue(days: int = 30) -> List[Dict]:
    """
    Lay doanh thu theo tung ngay trong N ngay gan nhat.
    Tra ve list[{date, revenue, count_exit, count_entry}] sap xep moi nhat truoc.
    """
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                DATE(exit_time)          AS date,
                COALESCE(SUM(fee), 0)    AS revenue,
                COUNT(*)                 AS count_exit
            FROM vehicles
            WHERE status='exited' AND exit_time IS NOT NULL
            GROUP BY DATE(exit_time)
            ORDER BY date DESC
            LIMIT ?
            """,
            (days,)
        ).fetchall()
        return [dict(r) for r in rows]


# Khoi tao DB khi import module
init_db()
