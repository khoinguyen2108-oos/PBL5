import asyncio
import time
import logging
import db

logger = logging.getLogger(__name__)

SERIAL_PORT = "COM3"
BAUD_RATE = 9600


# ======================
# SERIAL
# ======================
class SerialManager:
    def __init__(self, port, baud):
        self.port = port
        self.baud = baud
        self._ser = None
        self._lock = asyncio.Lock()

    def connect(self):
        if self._ser and self._ser.is_open:
            return True

        try:
            import serial
            self._ser = serial.Serial(self.port, self.baud, timeout=1)
            time.sleep(2)
            return True
        except Exception as e:
            logger.warning(f"Serial error: {e}")
            self._ser = None
            return False

    async def send(self, data: bytes):
        async with self._lock:
            if not self.connect():
                logger.info(f"[SIM] {data}")
                return

            self._ser.write(data)
            self._ser.flush()


_serial = SerialManager(SERIAL_PORT, BAUD_RATE)


def get_serial():
    return _serial


# ======================
# SEND LCD DATA
# ======================
async def send_dashboard(plate: str):
    vehicles = db.get_inside_vehicles()

    car = sum(1 for v in vehicles if v["vehicle_type"] == "car")
    bike = sum(1 for v in vehicles if v["vehicle_type"] == "motorbike")

    msg = f"DATA:{plate},{car},{bike}\n"

    await get_serial().send(msg.encode())


# ======================
# GATE
# ======================
class GateController:
    def __init__(self):
        self.state = "closed"

    async def open(self, plate=""):
        await get_serial().send(b"1\n")
        self.state = "open"

    async def close(self):
        await get_serial().send(b"0\n")
        self.state = "closed"


gate = GateController()