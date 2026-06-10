"""
gate_controller.py -- Dieu khien barrier qua Serial toi Arduino.

GIAO THUC SERIAL (server -> Arduino):
  'GATE:1\\n'              -> mo barrier
  'GATE:0\\n'              -> dong barrier
  'LCD:<line1>|<line2>\\n' -> hien thi LCD
  'BEEP:<n>\\n'            -> coi N lan
"""

import asyncio
import threading
import time
import logging
import db

logger = logging.getLogger(__name__)

# -- Cong Serial ket noi Arduino -------------------------------------------
SERIAL_PORT = "COM7"
BAUD_RATE   = 9600


# =============================================================================
# Serial Manager
# =============================================================================
class SerialManager:
    """
    Quan ly ket noi Serial tu server (Python) toi Arduino.
    Dung threading.Lock + run_in_executor de khong block asyncio event loop.
    """

    def __init__(self, port: str, baud: int):
        self.port  = port
        self.baud  = baud
        self._ser  = None
        self._lock = threading.Lock()

    def _connect(self) -> bool:
        """Ket noi Serial (goi trong thread). Tra True neu thanh cong."""
        if self._ser and self._ser.is_open:
            return True
        try:
            import serial as pyserial
            self._ser = pyserial.Serial(self.port, self.baud, timeout=1)
            time.sleep(2)   # Doi Arduino reset (chay trong thread)
            logger.info(f"[Serial] Ket noi thanh cong: {self.port}@{self.baud}")
            return True
        except Exception as e:
            logger.warning(f"[Serial] Loi ket noi {self.port}: {e} -> SIM mode")
            self._ser = None
            return False

    def _sync_send(self, data: bytes):
        """Gui du lieu dong bo -- goi trong thread executor."""
        with self._lock:
            if self._connect():
                self._ser.write(data)
                self._ser.flush()
                logger.info(f"[SERIAL->Arduino] {data}")
            else:
                logger.warning(f"[SIM Serial] {data}")

    async def send(self, data: bytes):
        """Gui du lieu toi Arduino (non-blocking, chay trong thread)."""
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._sync_send, data)

    def disconnect(self):
        with self._lock:
            if self._ser and self._ser.is_open:
                self._ser.close()
                self._ser = None


# Singleton instance
_serial = SerialManager(SERIAL_PORT, BAUD_RATE)


def get_serial() -> SerialManager:
    return _serial


# =============================================================================
# Gui thong tin bai xe len LCD Arduino
# =============================================================================
async def send_dashboard(plate: str):
    """Gui thong tin bai xe len LCD. Format: DATA:<plate>,<car>,<bike>"""
    vehicles = db.get_inside_vehicles()
    car  = sum(1 for v in vehicles if v["vehicle_type"] == "car")
    bike = sum(1 for v in vehicles if v["vehicle_type"] == "motorbike")
    msg  = f"DATA:{plate},{car},{bike}\n"
    await get_serial().send(msg.encode())
    logger.info(f"[Dashboard] {msg.strip()}")


# =============================================================================
# Gate Controller -- dieu khien barrier tu web dashboard
# =============================================================================
class GateController:
    def __init__(self):
        self.state = "closed"

    async def open(self, plate: str = ""):
        await get_serial().send(b"GATE:1\n")
        self.state = "open"
        logger.info(f"[GATE MANUAL] MO -- plate={plate}")

    async def close(self):
        await get_serial().send(b"GATE:0\n")
        self.state = "closed"
        logger.info("[GATE MANUAL] DONG")


gate = GateController()