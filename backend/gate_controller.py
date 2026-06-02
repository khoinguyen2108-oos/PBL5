"""
gate_controller.py – Mô phỏng điều khiển cổng bãi giữ xe.
"""
import asyncio
import time
from enum import Enum
from typing import Optional, Callable


class GateState(str, Enum):
    CLOSED  = "closed"
    OPENING = "opening"
    OPEN    = "open"
    CLOSING = "closing"


class GateController:
    """
    Mô phỏng cổng tự động: CLOSED → OPENING → OPEN → CLOSING → CLOSED.

    Khi nhận diện biển số hợp lệ → mở cổng → tự đóng sau auto_close_sec giây.
    """

    def __init__(
        self,
        auto_close_sec: int = 8,
        open_duration_ms: int = 1500,
        on_state_change: Optional[Callable] = None,
    ):
        self.state = GateState.CLOSED
        self.auto_close_sec = auto_close_sec
        self.open_duration_ms = open_duration_ms
        self.on_state_change = on_state_change
        self._close_task: Optional[asyncio.Task] = None
        self.last_plate: str = ""
        self.last_open_time: float = 0.0

    def _set_state(self, new_state: GateState):
        self.state = new_state
        if self.on_state_change:
            self.on_state_change(new_state)

    async def open(self, plate: str = ""):
        """Mở cổng cho xe có biển số `plate`."""
        if self.state in (GateState.OPENING, GateState.OPEN):
            # Cổng đang mở → reset timer tự đóng
            if self._close_task:
                self._close_task.cancel()
            self._schedule_close()
            return

        self.last_plate = plate
        self.last_open_time = time.time()

        self._set_state(GateState.OPENING)
        await asyncio.sleep(self.open_duration_ms / 1000)
        self._set_state(GateState.OPEN)

        self._schedule_close()

    def _schedule_close(self):
        """Lên lịch tự đóng cổng sau auto_close_sec giây."""
        loop = asyncio.get_event_loop()
        self._close_task = loop.create_task(self._auto_close())

    async def _auto_close(self):
        await asyncio.sleep(self.auto_close_sec)
        await self.close()

    async def close(self):
        """Đóng cổng thủ công."""
        if self.state == GateState.CLOSED:
            return
        self._set_state(GateState.CLOSING)
        await asyncio.sleep(self.open_duration_ms / 1000)
        self._set_state(GateState.CLOSED)

    def to_dict(self) -> dict:
        return {
            "state":      self.state.value,
            "last_plate": self.last_plate,
            "last_open":  self.last_open_time,
        }


# Singleton gate instance
gate = GateController(auto_close_sec=8)
