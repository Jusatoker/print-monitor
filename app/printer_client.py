"""
SDCP WebSocket Client for Elegoo Centauri Carbon
Handles all communication with the printer via the SDCP v3 protocol.
"""

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Callable, Optional

import websockets
import aiohttp
import cv2
import numpy as np

logger = logging.getLogger("PrintMonitor.PrinterClient")

# SDCP Command IDs
CMD_STATUS = 0
CMD_START_PRINT = 128
CMD_PAUSE_PRINT = 129
CMD_STOP_PRINT = 130
CMD_RESUME_PRINT = 131
CMD_FILE_LIST = 258
CMD_DELETE_FILES = 259
CMD_TASK_DETAILS = 321
CMD_CAMERA_STREAM = 386


class PrinterStatus:
    """Holds the current state of the printer."""

    def __init__(self):
        self.connected: bool = False
        self.printing: bool = False
        self.paused: bool = False
        self.progress: float = 0.0
        self.current_layer: int = 0
        self.total_layers: int = 0
        self.filename: str = ""
        self.filepath: str = ""
        self.hotend_temp: float = 0.0
        self.hotend_target: float = 0.0
        self.bed_temp: float = 0.0
        self.bed_target: float = 0.0
        self.print_time_elapsed: int = 0
        self.print_time_remaining: int = 0
        self.machine_status: int = 0  # 0=idle,1=printing,2=paused,etc
        self.error_code: int = 0
        self.thumbnail_url: str = ""
        self.camera_stream_url: str = ""
        self.mainboard_id: str = ""
        self.last_update: float = 0.0
        self.last_printed_file: str = ""

    def to_dict(self) -> dict:
        return {
            "connected": self.connected,
            "printing": self.printing,
            "paused": self.paused,
            "progress": self.progress,
            "current_layer": self.current_layer,
            "total_layers": self.total_layers,
            "filename": self.filename,
            "filepath": self.filepath,
            "hotend_temp": self.hotend_temp,
            "hotend_target": self.hotend_target,
            "bed_temp": self.bed_temp,
            "bed_target": self.bed_target,
            "print_time_elapsed": self.print_time_elapsed,
            "print_time_remaining": self.print_time_remaining,
            "machine_status": self.machine_status,
            "error_code": self.error_code,
            "thumbnail_url": self.thumbnail_url,
            "camera_stream_url": self.camera_stream_url,
            "last_update": self.last_update,
            "last_printed_file": self.last_printed_file,
        }

    @property
    def status_text(self) -> str:
        if not self.connected:
            return "Disconnected"
        if self.paused:
            return "Paused"
        if self.printing:
            return "Printing"
        return "Idle"

    @property
    def eta_str(self) -> str:
        if self.print_time_remaining <= 0:
            return "N/A"
        hours = self.print_time_remaining // 3600
        minutes = (self.print_time_remaining % 3600) // 60
        if hours > 0:
            return f"{hours}h {minutes}m"
        return f"{minutes}m"


class SDCPClient:
    """WebSocket client for the SDCP protocol used by Elegoo Centauri Carbon."""

    def __init__(self, printer_ip: str, printer_port: int = 3030,
                 mainboard_id: str = ""):
        self.printer_ip = printer_ip
        self.printer_port = printer_port
        self.ws_url = f"ws://{printer_ip}:{printer_port}"
        self.http_base = f"http://{printer_ip}:{printer_port}"
        self.mainboard_id = mainboard_id
        self.ws: Optional[websockets.WebSocketClientProtocol] = None
        self.status = PrinterStatus()
        self._status_callbacks: list[Callable] = []
        self._running = False
        self._reconnect_delay = 5
        self._max_reconnect_delay = 60
        self._pending_requests: dict[str, asyncio.Future] = {}
        self._listen_task: Optional[asyncio.Task] = None

    def on_status_update(self, callback: Callable):
        """Register a callback for status updates."""
        self._status_callbacks.append(callback)

    def _build_message(self, cmd: int, data: Optional[dict] = None) -> tuple:
        """Build an SDCP WebSocket message."""
        request_id = uuid.uuid4().hex
        msg = {
            "Id": self.mainboard_id,
            "Data": {
                "Cmd": cmd,
                "Data": data or {},
                "RequestID": request_id,
                "MainboardID": self.mainboard_id,
                "TimeStamp": int(time.time() * 1000),
                "From": 1
            }
        }
        return json.dumps(msg), request_id

    async def connect(self):
        """Connect to the printer WebSocket."""
        delay = self._reconnect_delay
        self._running = True

        while self._running:
            try:
                logger.info(f"Connecting to printer at {self.ws_url}...")
                self.ws = await websockets.connect(
                    self.ws_url,
                    ping_interval=20,
                    ping_timeout=10,
                    close_timeout=5,
                    max_size=10 * 1024 * 1024  # 10MB max message
                )
                self.status.connected = True
                delay = self._reconnect_delay
                logger.info("Connected to printer successfully!")

                # Request initial status
                await self.request_status()

                # Start listening for messages
                await self._listen()

            except websockets.exceptions.ConnectionClosed as e:
                logger.warning(f"Connection closed: {e}")
            except (ConnectionRefusedError, OSError) as e:
                logger.warning(f"Connection failed: {e}")
            except Exception as e:
                logger.error(f"Unexpected connection error: {e}", exc_info=True)

            self.status.connected = False
            self._notify_status()

            if self._running:
                logger.info(f"Reconnecting in {delay}s...")
                await asyncio.sleep(delay)
                delay = min(delay * 2, self._max_reconnect_delay)

    async def _listen(self):
        """Listen for incoming WebSocket messages."""
        try:
            async for message in self.ws:
                try:
                    data = json.loads(message)
                    await self._handle_message(data)
                except json.JSONDecodeError:
                    logger.warning(f"Received non-JSON message: {message[:100]}")
                except Exception as e:
                    logger.error(f"Error handling message: {e}", exc_info=True)
        except websockets.exceptions.ConnectionClosed:
            logger.warning("WebSocket connection closed during listen")

    async def _handle_message(self, data: dict):
        """Process an incoming SDCP message."""
        msg_data = data.get("Data", {})
        cmd = msg_data.get("Cmd", -1)
        request_id = msg_data.get("RequestID", "")
        inner_data = msg_data.get("Data", {})

        # Resolve pending request futures
        if request_id in self._pending_requests:
            future = self._pending_requests.pop(request_id)
            if not future.done():
                future.set_result(inner_data)

        # Auto-discover mainboard ID
        mainboard = msg_data.get("MainboardID", "")
        if mainboard and not self.mainboard_id:
            self.mainboard_id = mainboard
            self.status.mainboard_id = mainboard
            logger.info(f"Discovered MainboardID: {mainboard}")

        # Handle status updates (broadcast messages from printer)
        if cmd == CMD_STATUS or "Status" in inner_data or "CurrentStatus" in inner_data:
            self._parse_status(inner_data)
            self._notify_status()

        # Handle camera stream response
        if cmd == CMD_CAMERA_STREAM:
            video_url = inner_data.get("VideoUrl", "")
            if video_url:
                self.status.camera_stream_url = video_url
                logger.info(f"Camera stream URL: {video_url}")

        # Handle file list response (handled via pending_requests)
        # Handle task details response (handled via pending_requests)

    def _parse_status(self, data: dict):
        """Parse printer status data from SDCP response."""
        status = data.get("Status", data.get("CurrentStatus", data))

        if isinstance(status, dict):
            self.status.machine_status = status.get("MachineStatus",
                                                     self.status.machine_status)
            self.status.printing = self.status.machine_status == 1
            self.status.paused = self.status.machine_status == 2
            self.status.error_code = status.get("ErrorNumber",
                                                 self.status.error_code)

        # Print info
        print_info = data.get("PrintInfo", data)
        if isinstance(print_info, dict):
            self.status.progress = print_info.get("Progress",
                                                   self.status.progress)
            self.status.current_layer = print_info.get("CurrentLayer",
                                                        self.status.current_layer)
            self.status.total_layers = print_info.get("TotalLayers",
                                                       self.status.total_layers)
            self.status.print_time_elapsed = print_info.get("PrintTimeElapsed",
                                                             self.status.print_time_elapsed)
            self.status.print_time_remaining = print_info.get("PrintTimeRemaining",
                                                               self.status.print_time_remaining)

            filename = print_info.get("Filename", "")
            if filename:
                self.status.filename = filename
            filepath = print_info.get("Filepath", "")
            if filepath:
                self.status.filepath = filepath

        # Temperature info
        temp_info = data.get("TempInfo", data)
        if isinstance(temp_info, dict):
            self.status.hotend_temp = temp_info.get("HotendTemp",
                                                     self.status.hotend_temp)
            self.status.hotend_target = temp_info.get("HotendTargetTemp",
                                                       self.status.hotend_target)
            self.status.bed_temp = temp_info.get("BedTemp",
                                                  self.status.bed_temp)
            self.status.bed_target = temp_info.get("BedTargetTemp",
                                                    self.status.bed_target)

        # Thumbnail
        thumbnail = data.get("Thumbnail", "")
        if thumbnail:
            self.status.thumbnail_url = thumbnail

        self.status.last_update = time.time()

    def _notify_status(self):
        """Notify all registered status callbacks."""
        for callback in self._status_callbacks:
            try:
                result = callback(self.status)
                if asyncio.iscoroutine(result):
                    asyncio.ensure_future(result)
            except Exception as e:
                logger.error(f"Status callback error: {e}")

    async def _send_command(self, cmd: int, data: Optional[dict] = None,
                            timeout: float = 10.0) -> Optional[dict]:
        """Send a command and wait for response."""
        if not self.ws or not self.status.connected:
            logger.error("Cannot send command: not connected")
            return None

        message, request_id = self._build_message(cmd, data)

        # Create a future for the response
        loop = asyncio.get_event_loop()
        future = loop.create_future()
        self._pending_requests[request_id] = future

        try:
            await self.ws.send(message)
            logger.debug(f"Sent Cmd {cmd}, RequestID: {request_id}")

            result = await asyncio.wait_for(future, timeout=timeout)
            return result
        except asyncio.TimeoutError:
            self._pending_requests.pop(request_id, None)
            logger.warning(f"Command {cmd} timed out after {timeout}s")
            return None
        except Exception as e:
            self._pending_requests.pop(request_id, None)
            logger.error(f"Error sending command {cmd}: {e}")
            return None

    # ==================== Public API ====================

    async def request_status(self) -> Optional[dict]:
        """Request current printer status."""
        return await self._send_command(CMD_STATUS)

    async def start_print(self, filepath: str) -> Optional[dict]:
        """Start printing a file."""
        result = await self._send_command(CMD_START_PRINT, {
            "Filename": filepath
        })
        if result:
            self.status.last_printed_file = filepath
            logger.info(f"Started print: {filepath}")
        return result

    async def pause_print(self) -> Optional[dict]:
        """Pause the current print."""
        result = await self._send_command(CMD_PAUSE_PRINT)
        if result is not None:
            logger.info("Print paused")
        return result

    async def resume_print(self) -> Optional[dict]:
        """Resume a paused print."""
        result = await self._send_command(CMD_RESUME_PRINT)
        if result is not None:
            logger.info("Print resumed")
        return result

    async def stop_print(self) -> Optional[dict]:
        """Stop/cancel the current print."""
        result = await self._send_command(CMD_STOP_PRINT)
        if result is not None:
            logger.info("Print stopped")
        return result

    async def enable_camera(self) -> Optional[str]:
        """Enable the camera stream and return the video URL."""
        result = await self._send_command(CMD_CAMERA_STREAM, {"Enable": 1})
        if result:
            url = result.get("VideoUrl", "")
            if url:
                self.status.camera_stream_url = url
                return url
        # Return cached URL if available
        return self.status.camera_stream_url or None

    async def disable_camera(self) -> Optional[dict]:
        """Disable the camera stream."""
        return await self._send_command(CMD_CAMERA_STREAM, {"Enable": 0})

    async def list_files(self, path: str = "/local/") -> list[dict]:
        """List files on the printer storage."""
        result = await self._send_command(CMD_FILE_LIST, {"Url": path},
                                          timeout=15.0)
        if result and "FileList" in result:
            return result["FileList"]
        return []

    async def get_task_details(self, task_id: str = "") -> Optional[dict]:
        """Get details of a print task (including thumbnail URL)."""
        data = {}
        if task_id:
            data["TaskID"] = task_id
        return await self._send_command(CMD_TASK_DETAILS, data)

    async def reprint_last(self) -> Optional[dict]:
        """Reprint the last printed file."""
        if self.status.last_printed_file:
            return await self.start_print(self.status.last_printed_file)
        elif self.status.filepath:
            return await self.start_print(self.status.filepath)
        else:
            logger.warning("No last printed file to reprint")
            return None

    async def grab_camera_frame(self) -> Optional[np.ndarray]:
        """Grab a single frame from the camera MJPEG stream."""
        stream_url = self.status.camera_stream_url
        if not stream_url:
            # Try enabling camera first
            stream_url = await self.enable_camera()
            if not stream_url:
                logger.warning("No camera stream URL available")
                return None

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(stream_url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        # If MJPEG, extract the first frame
                        if b'\xff\xd8' in data and b'\xff\xd9' in data:
                            start = data.find(b'\xff\xd8')
                            end = data.find(b'\xff\xd9', start) + 2
                            jpg_data = data[start:end]
                        else:
                            jpg_data = data

                        nparr = np.frombuffer(jpg_data, np.uint8)
                        frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                        return frame
                    else:
                        logger.warning(f"Camera HTTP {resp.status}")
                        return None
        except asyncio.TimeoutError:
            logger.warning("Camera frame grab timed out")
            return None
        except Exception as e:
            logger.error(f"Error grabbing camera frame: {e}")
            return None

    async def grab_frame_opencv(self) -> Optional[np.ndarray]:
        """Fallback: grab frame using OpenCV VideoCapture (synchronous)."""
        stream_url = self.status.camera_stream_url
        if not stream_url:
            stream_url = await self.enable_camera()
            if not stream_url:
                return None

        try:
            cap = cv2.VideoCapture(stream_url)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            ret, frame = cap.read()
            cap.release()
            if ret:
                return frame
            return None
        except Exception as e:
            logger.error(f"OpenCV frame grab error: {e}")
            return None

    async def try_download_gcode(self, filepath: str) -> Optional[bytes]:
        """Try to download a G-code file from the printer via HTTP."""
        # Try several potential download URL patterns
        urls_to_try = [
            f"{self.http_base}/downloadFile?file={filepath}",
            f"{self.http_base}/download?path={filepath}",
            f"{self.http_base}/files{filepath}",
            f"{self.http_base}{filepath}",
        ]

        async with aiohttp.ClientSession() as session:
            for url in urls_to_try:
                try:
                    async with session.get(
                        url,
                        timeout=aiohttp.ClientTimeout(total=30)
                    ) as resp:
                        if resp.status == 200:
                            content = await resp.read()
                            # Verify it looks like G-code
                            text_start = content[:500].decode('utf-8',
                                                               errors='ignore')
                            if 'G' in text_start or ';' in text_start:
                                logger.info(f"Downloaded G-code from: {url}")
                                return content
                except Exception:
                    continue

        logger.info("Could not download G-code from printer (no HTTP endpoint)")
        return None

    async def disconnect(self):
        """Disconnect from the printer."""
        self._running = False
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
        self.status.connected = False
        logger.info("Disconnected from printer")
