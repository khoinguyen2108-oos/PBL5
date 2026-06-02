import base64
import logging
import os
from datetime import datetime

from fastapi import FastAPI, File, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import db
import fee_calculator
import lpr_pipeline

from gate_controller import gate, send_dashboard

import asyncio

# ======================
app = FastAPI(title="Smart Parking")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ======================
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR, html=True), name="static")


@app.get("/")
def root():
    return FileResponse(os.path.join(FRONTEND_DIR, "login.html"))


# ======================
def img_to_b64(img):
    return base64.b64encode(img).decode()


async def read(file):
    content = await file.read()
    return lpr_pipeline.recognize(content), content


# ======================
@app.post("/api/scan")
async def scan(file: UploadFile = File(...), vehicle_type: str = Query("motorbike")):

    result, raw = await read(file)

    if not result.found:
        return {"success": False}

    plate = result.best.plate_number
    img = img_to_b64(raw)

    inside = db.get_vehicle_if_inside(plate)

    # ================= ENTRY =================
    if inside is None:

        if db.count_inside_by_type(vehicle_type) >= 5:
            return {"success": False, "msg": "FULL"}

        db.vehicle_entry(plate, vehicle_type, img)

        await asyncio.sleep(0.05)

        asyncio.create_task(gate.open(plate))
        asyncio.create_task(send_dashboard(plate))

        return {
            "success": True,
            "action": "entry",
            "plate": plate
        }

    # ================= EXIT =================
    vtype = inside["vehicle_type"]

    entry = datetime.fromisoformat(inside["entry_time"])
    exit = datetime.now()

    fee = fee_calculator.calculate_fee(entry, exit, vtype)

    db.vehicle_exit(
        plate=plate,
        fee=fee.fee_vnd,
        duration_min=fee.duration_minutes,
        image_b64=img
    )

    await asyncio.sleep(0.05)

    asyncio.create_task(gate.open(plate))
    asyncio.create_task(send_dashboard(plate))

    return {
        "success": True,
        "action": "exit",
        "plate": plate,
        "fee": fee.to_dict()
    }


# ======================
@app.get("/api/inside")
def inside():
    return {"vehicles": db.get_inside_vehicles()}


@app.get("/api/stats")
def stats():
    return db.get_stats()


@app.post("/api/gate/open")
async def open_gate():
    asyncio.create_task(gate.open("MANUAL"))
    return {"state": gate.state}


@app.post("/api/gate/close")
async def close_gate():
    asyncio.create_task(gate.close())
    return {"state": gate.state}


@app.get("/api/gate/status")
def status():
    return {"state": gate.state}


# ======================
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)