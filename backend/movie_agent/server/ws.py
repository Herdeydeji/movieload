"""WebSocket manager and remote Human-in-the-Loop (HITL) verification bridge."""

from __future__ import annotations
import asyncio
import json
from typing import Any, Dict, List, Optional
from fastapi import WebSocket


class WebSocketManager:
    def __init__(self) -> None:
        self.active_connections: List[WebSocket] = []
        # Store active verification sessions: session_id -> dict
        self.verification_sessions: Dict[str, Any] = {}

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        """Broadcast a JSON message to all connected clients."""
        text = json.dumps(message)
        dead = []
        for connection in self.active_connections:
            try:
                await connection.send_text(text)
            except Exception:
                dead.append(connection)
        for d in dead:
            self.disconnect(d)

    async def send_to(self, websocket: WebSocket, message: Dict[str, Any]) -> None:
        """Send a JSON message to a specific connection."""
        try:
            await websocket.send_text(json.dumps(message))
        except Exception:
            self.disconnect(websocket)

    # --- Remote Human-in-the-Loop (HITL) Stream Protocol ---

    def register_verification_session(
        self,
        session_id: str,
        page: Any,
        target_url: str,
        title: str = "Verification Required"
    ) -> None:
        self.verification_sessions[session_id] = {
            "page": page,
            "target_url": target_url,
            "title": title,
            "resolved": False,
            "resolved_url": None,
        }

    def unregister_verification_session(self, session_id: str) -> None:
        self.verification_sessions.pop(session_id, None)

    async def broadcast_verification_required(
        self,
        session_id: str,
        target_url: str,
        title: str,
        screenshot_base64: str = ""
    ) -> None:
        """Alert all connected clients that a human verification challenge is active."""
        await self.broadcast({
            "type": "verification_required",
            "session_id": session_id,
            "target_url": target_url,
            "title": title,
            "screenshot": screenshot_base64,
        })

    async def broadcast_verification_frame(
        self,
        session_id: str,
        screenshot_base64: str,
        current_url: str
    ) -> None:
        """Stream an updated screenshot frame of the verification browser."""
        await self.broadcast({
            "type": "verification_frame",
            "session_id": session_id,
            "screenshot": screenshot_base64,
            "current_url": current_url,
        })

    async def broadcast_verification_completed(
        self,
        session_id: str,
        resolved_url: str
    ) -> None:
        """Notify clients that verification succeeded and the pipeline is resuming."""
        await self.broadcast({
            "type": "verification_completed",
            "session_id": session_id,
            "resolved_url": resolved_url,
        })

    async def forward_user_click(
        self,
        session_id: str,
        x_pct: float,
        y_pct: float
    ) -> bool:
        """
        Forward a touch/click from mobile or desktop to the headless Playwright page.
        x_pct and y_pct are relative coordinates (0.0 to 1.0).
        """
        sess = self.verification_sessions.get(session_id)
        if not sess or not sess.get("page"):
            return False
        page = sess["page"]
        try:
            viewport = page.viewport_size or {"width": 1280, "height": 800}
            target_x = int(viewport["width"] * x_pct)
            target_y = int(viewport["height"] * y_pct)
            await page.mouse.click(target_x, target_y)
            return True
        except Exception:
            return False


ws_manager = WebSocketManager()
