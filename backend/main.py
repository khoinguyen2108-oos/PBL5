"""
main.py – FastAPI server cho hệ thống bãi giữ xe thông minh.

FLOW:
  ESP32-CAM chụp ảnh
       ↓
  POST /api/scan  (multipart/form-data: file + vehicle_type)
       ↓
  Server xử lý YOLO + OCR  (lpr_pipeline.py)
       ↓
  Server gửi Serial tới Arduino (COM7): GATE:1/0, LCD, BEEP
       ↓
  Arduino điều khiển: barrier (servo) / LCD / buzzer
"""

import base64
import logging
import os
from datetime import datetime

import httpx
from fastapi import FastAPI, File, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

import db
import fee_calculator
import lpr_pipeline

import gate_controller
from gate_controller import gate, send_dashboard


import asyncio

# ======================
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Smart Parking – ESP32 Flow")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Lưu IP ESP32-CAM (cập nhật khi ESP32 đăng ký)
# ── Cấu hình IP ESP32-CAM mặc định ──────────────────────────────────────────
ESP32_DEFAULT_IP  = "172.20.10.4"
ESP32_STREAM_URL  = f"http://{ESP32_DEFAULT_IP}:81/stream"

_esp32_info: dict = {
    "ip":         ESP32_DEFAULT_IP,
    "stream_url": ESP32_STREAM_URL,
    "last_seen":  None,
}

# Lưu frame JPEG mới nhất từ ESP32 để dashboard hiển thị
_last_frame: bytes = b""

# Lưu kết quả scan cuối cùng (kể cả not_found) – để dashboard poll
_last_scan: dict = {}

# Loại xe hiện tại (dashboard cập nhật, ESP32 scan dùng giá trị này)
_current_vehicle_type: str = "motorbike"

# Thoi gian mo cong truoc khi tu dong dong (giay)
GATE_OPEN_SECONDS = 5

async def open_gate_then_close(lcd_msg: str = "", beep: int = 1):
    """Mo barrier, hien LCD, coi, roi tu dong dong sau GATE_OPEN_SECONDS giay."""
    serial = gate_controller.get_serial()
    await serial.send(b"GATE:1\n")
    if lcd_msg:
        await serial.send(f"LCD:{lcd_msg}\n".encode())
    if beep > 0:
        await serial.send(f"BEEP:{beep}\n".encode())
    # Doi roi dong cong
    await asyncio.sleep(GATE_OPEN_SECONDS)
    await serial.send(b"GATE:0\n")
    logger.info(f"[GATE] Auto-closed after {GATE_OPEN_SECONDS}s")


# ======================
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR, html=True), name="static")


@app.get("/")
def root():
    return FileResponse(os.path.join(FRONTEND_DIR, "login.html"))


# ======================
# HELPERS
# ======================
def img_to_b64(img: bytes) -> str:
    return base64.b64encode(img).decode()


async def read_and_recognize(file: UploadFile):
    """Đọc ảnh từ upload, chạy pipeline YOLO+OCR. Trả (result, raw_bytes)."""
    content = await file.read()
    result = lpr_pipeline.recognize(content)
    return result, content


def _make_display(action: str, plate: str, fee: int = 0) -> str:
    """
    Tạo chuỗi hiển thị LCD 16 ký tự (2 dòng ghép bằng '|').
    Dòng 1 tối đa 16 ký tự, dòng 2 tối đa 16 ký tự.
    Ví dụ: "VAO|51A-12345   "
    """
    if action == "entry":
        line1 = "XE VAO          "[:16]
        line2 = f"{plate:<16}"[:16]
    elif action == "exit":
        fee_str = f"{fee:,}d".replace(",", ".")
        line1 = f"XE RA {fee_str}"[:16]
        line2 = f"{plate:<16}"[:16]
    elif action == "full":
        line1 = "BAI DA DAY      "[:16]
        line2 = "Xin loi!        "[:16]
    else:
        line1 = "KHONG NHAN DIEN "[:16]
        line2 = "Thu lai...      "[:16]
    return f"{line1}|{line2}"


# ======================
# SCAN ENDPOINT – ESP32-CAM gọi vào đây
# ======================
@app.post("/api/scan")
async def scan(
    request: Request,
    file: UploadFile = File(...),
    vehicle_type: str = Query("", description="motorbike | car – bỏ trống để dùng cài đặt dashboard"),
):
    """
    Nhận ảnh từ ESP32-CAM, chạy YOLO+OCR, trả JSON để ESP32 điều khiển Arduino.

    Response fields:
      success   (bool)   – xử lý thành công/thất bại
      action    (str)    – 'entry' | 'exit' | 'full' | 'not_found'
      plate     (str)    – biển số nhận diện được (nếu có)
      display   (str)    – chuỗi 2 dòng LCD, dòng 1|dòng 2 (mỗi dòng ≤16 ký tự)
      gate      (str)    – 'open' | 'closed'  → ESP32 điều khiển barrier
      beep      (int)    – số lần còi: 1=vào, 2=ra, 3=lỗi/đầy, 0=không còi
      fee       (int)    – phí VNĐ khi ra xe (chỉ có khi action='exit')
      duration_min (int) – thời gian gửi xe (phút), khi action='exit'
      elapsed_ms (float) – thời gian xử lý AI (ms)
    """
    result, raw = await read_and_recognize(file)

    # Tự động đăng ký IP + lưu frame mới nhất
    client_ip = request.client.host if request.client else None
    if client_ip and client_ip not in ("127.0.0.1", "::1"):
        if _esp32_info["ip"] != client_ip:
            _esp32_info["ip"]         = client_ip
            _esp32_info["stream_url"] = f"http://{client_ip}:81/stream"
            logger.info(f"[ESP32] Auto-detected IP: {client_ip}")
        _esp32_info["last_seen"] = datetime.now().isoformat()

    # Lưu frame JPEG gần nhất để /api/esp32/snapshot
    global _last_frame, _last_scan
    _last_frame = raw

    # Dùng loại xe từ dashboard nếu ESP32 không gửi hoặc gửi "motorbike" mặc định
    effective_type = vehicle_type if vehicle_type in ("motorbike", "car") else _current_vehicle_type
    logger.info(f"[SCAN] vehicle_type param='{vehicle_type}' → effective='{effective_type}'")

    # ─── Không nhận diện được biển số ────────────────────────────
    if not result.found:
        _last_scan = {
            "action":     "not_found",
            "plate":      "",
            "success":    False,
            "scanned_at": datetime.now().isoformat(),
            "elapsed_ms": round(result.elapsed_ms, 1),
        }
        return {
            "success":    False,
            "action":     "not_found",
            "plate":      "",
            "display":    _make_display("not_found", ""),
            "gate":       "closed",
            "elapsed_ms": round(result.elapsed_ms, 1),
        }

    plate = result.best.plate_number
    img_b64 = img_to_b64(raw)
    inside = db.get_vehicle_if_inside(plate)

    # ─── XE VÀO ──────────────────────────────────────────────────────────
    if inside is None:
        # Kiểm tra sức chứa theo loại xe đang chọn trên dashboard
        if db.count_inside_by_type(effective_type) >= 5:
            logger.info(f"[FULL] Bãi đầy loại {effective_type}")
            return {
                "success":    False,
                "action":     "full",
                "plate":      plate,
                "display":    _make_display("full", plate),
                "gate":       "closed",
                "elapsed_ms": round(result.elapsed_ms, 1),
            }

        db.vehicle_entry(plate, effective_type, img_b64)
        logger.info(f"[ENTRY] {plate} ({effective_type})")

        # Mo cong + LCD + coi, tu dong dong sau 5s
        asyncio.create_task(open_gate_then_close(
            lcd_msg=f"{plate} vao|{effective_type}",
            beep=1
        ))
        logger.info(f"[GATE] Scheduled open+close for ENTRY {plate}")

        _last_scan = {
            "action":     "entry",
            "plate":      plate,
            "success":    True,
            "scanned_at": datetime.now().isoformat(),
            "elapsed_ms": round(result.elapsed_ms, 1),
        }
        return {
            "success":    True,
            "action":     "entry",
            "plate":      plate,
            "display":    display_str,
            "gate":       "open",
            "elapsed_ms": round(result.elapsed_ms, 1),
        }

    # ─── XE RA ───────────────────────────────────────────────────
    vtype  = inside["vehicle_type"]
    entry  = datetime.fromisoformat(inside["entry_time"])
    exit_t = datetime.now()
    fee    = fee_calculator.calculate_fee(entry, exit_t, vtype)

    db.vehicle_exit(
        plate=plate,
        fee=fee.fee_vnd,
        duration_min=fee.duration_minutes,
        image_b64=img_b64,
    )
    logger.info(f"[EXIT] {plate} – {fee.duration_minutes} phút – {fee.fee_vnd:,} VNĐ")

    _last_scan = {
        "action":     "exit",
        "plate":      plate,
        "success":    True,
        "fee":        int(fee.fee_vnd),
        "scanned_at": datetime.now().isoformat(),
        "elapsed_ms": round(result.elapsed_ms, 1),
    }

    # Mo cong + LCD + coi, tu dong dong sau 5s
    display_str = _make_display("exit", plate, int(fee.fee_vnd))
    asyncio.create_task(open_gate_then_close(
        lcd_msg=f"{plate} ra|{int(fee.fee_vnd)}d",
        beep=2
    ))
    logger.info(f"[GATE] Scheduled open+close for EXIT {plate}")

    return {
        "success":      True,
        "action":       "exit",
        "plate":        plate,
        "display":      display_str,
        "gate":         "open",
        "fee":          int(fee.fee_vnd),
        "duration_min": fee.duration_minutes,
        "fee_detail":   fee.to_dict(),
        "elapsed_ms":   round(result.elapsed_ms, 1),
    }


# ======================
# ESP32 Registration
# ======================
@app.post("/api/esp32/register")
async def esp32_register(data: dict):
    """
    ESP32-CAM gọi khi khởi động để báo IP của nó.
    Body: { "ip": "172.20.10.5" }
    """
    ip = data.get("ip", "")
    if ip:
        _esp32_info["ip"]         = ip
        _esp32_info["stream_url"] = f"http://{ip}:81/stream"
        _esp32_info["last_seen"]  = datetime.now().isoformat()
        logger.info(f"[ESP32] Đã đăng ký – IP: {ip}, Stream: {_esp32_info['stream_url']}")
    return {"ok": True, "stream_url": _esp32_info["stream_url"]}


@app.get("/api/esp32/info")
def esp32_info():
    """Dashboard lấy thông tin ESP32 (IP + stream URL)."""
    return _esp32_info


@app.get("/api/esp32/last_scan")
def esp32_last_scan():
    """Dashboard poll kết quả scan cuối – kể cả not_found. Real-time feedback."""
    return _last_scan


@app.get("/api/config/vehicle_type")
def get_vehicle_type():
    """Lấy loại xe đang được chọn trên dashboard."""
    return {"vehicle_type": _current_vehicle_type}


@app.put("/api/config/vehicle_type")
async def set_vehicle_type(data: dict):
    """
    Dashboard gọi khi user thay đổi loại xe.
    Body: { "vehicle_type": "motorbike" | "car" }
    """
    global _current_vehicle_type
    vt = data.get("vehicle_type", "")
    if vt not in ("motorbike", "car"):
        return {"ok": False, "error": "Loại xe không hợp lệ"}
    _current_vehicle_type = vt
    logger.info(f"[CONFIG] vehicle_type → {vt}")
    return {"ok": True, "vehicle_type": vt}


@app.get("/api/esp32/stream")
async def esp32_stream_proxy():
    """
    Proxy MJPEG stream từ ESP32-CAM về browser (fallback nếu direct load bị block).
    Dashboard nên dùng direct URL trước: http://<esp32_ip>:81/stream
    """
    stream_url = _esp32_info.get("stream_url") or ESP32_STREAM_URL
    async def _iter():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("GET", stream_url) as resp:
                    async for chunk in resp.aiter_bytes(4096):
                        yield chunk
        except asyncio.CancelledError:
            pass  # Client ngắt kết nối – bình thường, không crash
        except Exception as e:
            logger.warning(f"[STREAM PROXY] Lỗi: {e}")
    return StreamingResponse(
        _iter(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/api/inside")
def inside():
    return {"vehicles": db.get_inside_vehicles()}


@app.get("/api/stats")
def stats():
    return db.get_stats()


@app.get("/api/history")
def history(limit: int = Query(100)):
    return {"history": db.get_history(limit)}


@app.delete("/api/history")
def delete_history():
    deleted = db.clear_all_history()
    return {"success": True, "deleted": deleted}


@app.delete("/api/inside")
def clear_inside_vehicles():
    """Xóa tất cả xe đang trong bãi (set status=exited). Dùng để reset khi test."""
    from datetime import datetime as dt
    with db.get_conn() as conn:
        now = dt.now().isoformat()
        cur = conn.execute(
            "UPDATE vehicles SET exit_time=?, fee=0, duration_min=0, status='exited' WHERE status='inside'",
            (now,)
        )
        conn.commit()
        count = cur.rowcount
    logger.info(f"[RESET] Cleared {count} inside vehicles")
    return {"success": True, "cleared": count}


@app.get("/api/revenue/daily")
def daily_revenue(days: int = Query(30)):
    return {"daily_revenue": db.get_daily_revenue(days)}


# ======================
# MANUAL GATE – từ web dashboard (vẫn dùng Serial COM)
# ======================
@app.post("/api/gate/open")
async def open_gate():
    """
    Mở barrier thủ công từ web dashboard.
    Server gửi lệnh Serial '1\\n' tới Arduino (bypass ESP32).
    """
    asyncio.create_task(gate.open("MANUAL"))
    asyncio.create_task(send_dashboard("MANUAL"))
    return {"state": gate.state, "msg": "Mở barrier thủ công"}


@app.post("/api/gate/close")
async def close_gate():
    """
    Đóng barrier thủ công từ web dashboard.
    Server gửi lệnh Serial '0\\n' tới Arduino (bypass ESP32).
    """
    asyncio.create_task(gate.close())
    return {"state": gate.state, "msg": "Đóng barrier thủ công"}


@app.get("/api/gate/status")
def gate_status():
    return {"state": gate.state}


@app.on_event("startup")
async def on_startup():
    """Pre-connect Arduino khi server khoi dong - tranh delay 2s lan dau scan."""
    import threading
    def _pre_connect():
        gate_controller.get_serial()._sync_send(b"LCD:SMART PARKING |  Ready...   \n")
    threading.Thread(target=_pre_connect, daemon=True).start()
    logger.info("[STARTUP] Pre-connecting Arduino Serial on COM7...")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)