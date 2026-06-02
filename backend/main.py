"""
main.py – FastAPI server cho hệ thống bãi giữ xe thông minh.

Logic tự động vào/ra:
  POST /api/scan   – Quét biển số:
                     • Nếu xe CHƯA có trong bãi  → ghi vào (entry)
                     • Nếu xe ĐÃ trong bãi        → cho ra + tính phí (exit)

Endpoints khác:
  POST /api/recognize   – Chỉ nhận diện (không ghi DB)
  GET  /api/history     – Lịch sử xe
  GET  /api/inside      – Xe đang trong bãi
  GET  /api/stats       – Thống kê hôm nay
  GET  /api/rates       – Biểu phí
  POST /api/gate/open   – Mở cổng thủ công
  POST /api/gate/close  – Đóng cổng thủ công
  GET  /api/gate/status – Trạng thái cổng
"""

import base64
import logging
import os
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import db
import fee_calculator
import lpr_pipeline
from gate_controller import gate

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Smart Parking - Bai Giu Xe Thong Minh",
    version="2.0.0",
    description="Quet bien so tu dong: xe chua vao -> vao, xe dang trong bai -> ra + tinh phi.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend tinh
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR, html=True), name="static")

@app.get("/", include_in_schema=False)
async def root():
    """Redirect root -> login page."""
    return FileResponse(os.path.join(FRONTEND_DIR, "login.html"))

@app.get("/login", include_in_schema=False)
async def login_page():
    return FileResponse(os.path.join(FRONTEND_DIR, "login.html"))




# ── Helpers ───────────────────────────────────────────────────
def _img_to_b64(img_bytes: bytes) -> str:
    return base64.b64encode(img_bytes).decode()


async def _read_and_recognize(file: UploadFile) -> tuple:
    """Đọc file upload và chạy nhận diện. Trả về (result, raw_bytes)."""
    content = await file.read()
    result = lpr_pipeline.recognize(content)
    return result, content


# ═══════════════════════════════════════════════════════════════
# ENDPOINT CHÍNH: Quét biển số tự động vào/ra
# ═══════════════════════════════════════════════════════════════
@app.post("/api/scan", tags=["Parking"])
async def scan_vehicle(
    file: UploadFile = File(...),
    vehicle_type: str = Query("motorbike", description="motorbike | car"),
):
    """
    Quét biển số tự động:
      - Xe CHƯA trong bãi  → ghi vào (entry), mở cổng
      - Xe ĐÃ trong bãi    → cho ra, tính phí, mở cổng

    Logic:
      1. Nhận diện biển số từ ảnh (YOLOv8n + EasyOCR)
      2. Kiểm tra DB: xe có đang 'inside' không?
      3. Nếu không → vehicle_entry()
         Nếu có    → calculate_fee() + vehicle_exit()
      4. Mở cổng tự động
    """
    import asyncio

    # Bước 1: Nhận diện biển số
    result, raw_bytes = await _read_and_recognize(file)

    if not result.found or not result.best:
        return JSONResponse({
            "success": False,
            "action":  None,
            "message": "Không nhận diện được biển số. Hãy đưa biển số vào đúng khung quét.",
        })

    plate = result.best.plate_number

    if not result.best.is_valid_format:
        return JSONResponse({
            "success": False,
            "action":  None,
            "plate":   plate,
            "message": f"'{plate}' không đúng định dạng biển số VN.",
        })

    img_b64 = _img_to_b64(raw_bytes)

    # Bước 2: Kiểm tra xe có đang trong bãi không
    inside_record = db.get_vehicle_if_inside(plate)

    # ── Xe CHƯA trong bãi → VÀO ──────────────────────────────
    if inside_record is None:
        # Kiem tra gioi han cho (5 xe may + 5 o to)
        CAPACITY = {"motorbike": 5, "car": 5}
        current = db.count_inside_by_type(vehicle_type)
        cap_limit = CAPACITY.get(vehicle_type, 5)
        if current >= cap_limit:
            type_label = "xe may" if vehicle_type == "motorbike" else "o to"
            return JSONResponse({
                "success": False,
                "action":  None,
                "plate":   plate,
                "message": f"Bai da day cho {type_label}! ({current}/{cap_limit} cho). Vui long cho xe ra truoc.",
            })

        record_id = db.vehicle_entry(plate, vehicle_type, img_b64)
        asyncio.create_task(gate.open(plate))
        logger.info(f"[ENTRY] {plate} | ID={record_id} | type={vehicle_type}")
        return {
            "success":      True,
            "action":       "entry",
            "plate":        plate,
            "confidence":   result.best.confidence,
            "record_id":    record_id,
            "vehicle_type": vehicle_type,
            "gate":         gate.to_dict(),
            "message":      f"✅ Xe {plate} vào bãi. Cổng đang mở!",
        }

    # ── Xe ĐÃ trong bãi → RA ─────────────────────────────────
    vtype      = inside_record.get("vehicle_type", vehicle_type)
    entry_dt   = datetime.fromisoformat(inside_record["entry_time"])
    exit_dt    = datetime.now()
    fee_result = fee_calculator.calculate_fee(entry_dt, exit_dt, vtype)

    db.vehicle_exit(
        plate        = plate,
        fee          = fee_result.fee_vnd,
        duration_min = fee_result.duration_minutes,
        image_b64    = img_b64,
    )

    asyncio.create_task(gate.open(plate))
    invoice = fee_result.to_dict()
    logger.info(f"[EXIT] {plate} | {fee_result.duration_minutes}ph | {fee_result.fee_vnd:,}đ")

    return {
        "success":    True,
        "action":     "exit",
        "plate":      plate,
        "confidence": result.best.confidence,
        "gate":       gate.to_dict(),
        "invoice":    invoice,
        "message":    f"🚗 Xe {plate} ra bãi. Phí: {invoice['fee_display']}",
    }


# ── Nhận diện đơn thuần (không ghi DB) ────────────────────────
@app.post("/api/recognize", tags=["Recognition"])
async def recognize_only(file: UploadFile = File(...)):
    """Chỉ nhận diện biển số, không ghi DB, không mở cổng."""
    result, _ = await _read_and_recognize(file)
    if not result.found:
        return {"found": False, "plates": [], "elapsed_ms": result.elapsed_ms}
    return {
        "found":      result.found,
        "best_plate": result.best.plate_number if result.best else None,
        "confidence": result.best.confidence   if result.best else 0,
        "is_valid":   result.best.is_valid_format if result.best else False,
        "elapsed_ms": result.elapsed_ms,
        "plates": [
            {
                "plate_number":    p.plate_number,
                "confidence":      p.confidence,
                "raw_ocr":         p.raw_ocr,
                "is_valid_format": p.is_valid_format,
                "method":          p.method,
            }
            for p in result.plates
        ],
    }


# ── Endpoints data ─────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def root():
    return {"status": "ok", "service": "Smart Parking API", "version": "2.0.0"}


@app.get("/api/history", tags=["Data"])
async def get_history(limit: int = Query(50, ge=1, le=200)):
    """Lịch sử xe vào/ra (mới nhất trước)."""
    return {"history": db.get_history(limit)}


@app.get("/api/inside", tags=["Data"])
async def get_inside():
    """Danh sách xe đang trong bãi."""
    return {"vehicles": db.get_inside_vehicles()}


@app.get("/api/stats", tags=["Data"])
async def get_stats():
    """Thống kê: tổng xe hôm nay, doanh thu, xe đang trong bãi."""
    return db.get_stats()


@app.get("/api/rates", tags=["Config"])
async def get_rates():
    """Bieu phi giu xe hien tai."""
    return fee_calculator.get_rate_config()


@app.get("/api/revenue/daily", tags=["Data"])
async def get_daily_revenue(days: int = Query(30, ge=1, le=90)):
    """Doanh thu theo tung ngay (N ngay gan nhat)."""
    return {"daily_revenue": db.get_daily_revenue(days)}


@app.delete("/api/history", tags=["Data"])
async def clear_history():
    """Xoa toan bo lich su xe trong DB."""
    count = db.clear_all_history()
    logger.info(f"[CLEAR] Da xoa {count} ban ghi lich su.")
    return {"success": True, "deleted": count, "message": f"Da xoa {count} ban ghi."}


# ── Gate control ───────────────────────────────────────────────
@app.post("/api/gate/open", tags=["Gate"])
async def manual_open():
    import asyncio
    asyncio.create_task(gate.open("MANUAL"))
    return {"message": "Cổng đang mở.", "state": gate.state}


@app.post("/api/gate/close", tags=["Gate"])
async def manual_close():
    import asyncio
    asyncio.create_task(gate.close())
    return {"message": "Cổng đang đóng.", "state": gate.state}


@app.get("/api/gate/status", tags=["Gate"])
async def gate_status():
    return gate.to_dict()


# ── Entry point ───────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
