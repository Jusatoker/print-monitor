"""
Flask Web Dashboard for Print Monitor
Live camera feed, side-by-side comparison, printer controls, and G-code upload.
"""

import io
import logging
import os
import time
from typing import Optional

import cv2
from flask import Flask, Response, jsonify, render_template, request
from flask_socketio import SocketIO

logger = logging.getLogger("PrintMonitor.WebServer")


# Global reference to the main asyncio event loop (set by main.py)
_main_loop = None


def set_event_loop(loop):
    """Store the main asyncio event loop for cross-thread calls."""
    global _main_loop
    _main_loop = loop


def create_app(config: dict, printer_client, monitor, gcode_ref_holder: dict):
    """Create and configure the Flask application."""

    template_dir = os.path.join(os.path.dirname(__file__), "templates")
    static_dir = os.path.join(os.path.dirname(__file__), "static")

    app = Flask(__name__,
                template_folder=template_dir,
                static_folder=static_dir)
    app.config["SECRET_KEY"] = "print-monitor-secret"

    socketio = SocketIO(app, async_mode="eventlet", cors_allowed_origins="*")

    # ==================== Routes ====================

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/status")
    def api_status():
        status = printer_client.status.to_dict()
        status["ssim_score"] = monitor.latest_ssim_score
        status["alerts_enabled"] = monitor._alerts_enabled
        status["sensitivity"] = monitor._sensitivity_level
        status["has_reference"] = monitor._gcode_ref is not None
        return jsonify(status)

    @app.route("/api/alerts")
    def api_alerts():
        alerts = []
        for alert in monitor.alert_history:
            alerts.append({
                "message": alert.message,
                "severity": alert.severity.value,
                "timestamp": alert.timestamp,
                "alert_type": alert.alert_type,
                "ssim_score": alert.ssim_score,
            })
        return jsonify(alerts)

    @app.route("/api/detections")
    def api_detections():
        detections = []
        for det in monitor.detection_history:
            detections.append({
                "class_name": det.class_name,
                "confidence": det.confidence,
                "severity": det.severity.value,
                "timestamp": det.timestamp,
            })
        return jsonify(detections)

    @app.route("/api/frame")
    def api_frame():
        """Get latest annotated frame as JPEG."""
        frame_bytes = monitor.get_frame_jpeg(annotated=True)
        if frame_bytes:
            return Response(frame_bytes, mimetype="image/jpeg")
        # Return a placeholder image
        return _placeholder_image("No camera feed")

    @app.route("/api/frame/raw")
    def api_frame_raw():
        """Get latest raw frame as JPEG."""
        frame_bytes = monitor.get_frame_jpeg(annotated=False)
        if frame_bytes:
            return Response(frame_bytes, mimetype="image/jpeg")
        return _placeholder_image("No camera feed")

    @app.route("/api/reference")
    def api_reference():
        """Get latest reference image as JPEG."""
        ref_bytes = monitor.get_reference_jpeg()
        if ref_bytes:
            return Response(ref_bytes, mimetype="image/jpeg")
        return _placeholder_image("No reference")

    @app.route("/api/stream")
    def api_stream():
        """MJPEG stream of annotated frames."""
        def generate():
            while True:
                frame_bytes = monitor.get_frame_jpeg(annotated=True)
                if frame_bytes:
                    yield (b"--frame\r\n"
                           b"Content-Type: image/jpeg\r\n\r\n"
                           + frame_bytes + b"\r\n")
                else:
                    # Send placeholder
                    placeholder = _create_placeholder("Waiting for camera...")
                    yield (b"--frame\r\n"
                           b"Content-Type: image/jpeg\r\n\r\n"
                           + placeholder + b"\r\n")
                time.sleep(0.5)  # ~2 FPS for the stream

        return Response(generate(),
                        mimetype="multipart/x-mixed-replace; boundary=frame")

    def _run_async(coro):
        """Run an async coroutine from the Flask thread via the main event loop."""
        import asyncio
        if _main_loop and _main_loop.is_running():
            future = asyncio.run_coroutine_threadsafe(coro, _main_loop)
            return future.result(timeout=15)
        else:
            return asyncio.run(coro)

    @app.route("/api/control/pause", methods=["POST"])
    def api_pause():
        try:
            result = _run_async(printer_client.pause_print())
            return jsonify({"success": result is not None})
        except Exception as e:
            return jsonify({"success": False, "error": str(e)})

    @app.route("/api/control/resume", methods=["POST"])
    def api_resume():
        try:
            result = _run_async(printer_client.resume_print())
            return jsonify({"success": result is not None})
        except Exception as e:
            return jsonify({"success": False, "error": str(e)})

    @app.route("/api/control/stop", methods=["POST"])
    def api_stop():
        try:
            result = _run_async(printer_client.stop_print())
            return jsonify({"success": result is not None})
        except Exception as e:
            return jsonify({"success": False, "error": str(e)})

    @app.route("/api/upload/gcode", methods=["POST"])
    def api_upload_gcode():
        """Upload a G-code file for reference comparison."""
        if "file" not in request.files:
            return jsonify({"success": False, "error": "No file provided"}), 400

        file = request.files["file"]
        if not file.filename:
            return jsonify({"success": False, "error": "No filename"}), 400

        try:
            from app.gcode_parser import parse_gcode_bytes

            content = file.read()
            ref = parse_gcode_bytes(content, file.filename)
            if ref:
                monitor.set_gcode_reference(ref)
                gcode_ref_holder["ref"] = ref
                return jsonify({
                    "success": True,
                    "layers": ref.total_layers,
                    "has_thumbnail": ref.thumbnail is not None,
                    "filename": file.filename
                })
            else:
                return jsonify({
                    "success": False,
                    "error": "Failed to parse G-code"
                }), 400

        except Exception as e:
            logger.error(f"G-code upload error: {e}")
            return jsonify({"success": False, "error": str(e)}), 500

    @app.route("/api/settings/alerts", methods=["POST"])
    def api_set_alerts():
        data = request.get_json()
        enabled = data.get("enabled", True)
        monitor.set_alerts_enabled(enabled)
        return jsonify({"success": True, "enabled": enabled})

    @app.route("/api/settings/sensitivity", methods=["POST"])
    def api_set_sensitivity():
        data = request.get_json()
        level = data.get("level", "medium")
        monitor.set_sensitivity(level)
        return jsonify({
            "success": True,
            "level": level,
            "threshold": monitor.confidence_threshold
        })

    # ==================== Helper Functions ====================

    def _placeholder_image(text: str) -> Response:
        placeholder = _create_placeholder(text)
        return Response(placeholder, mimetype="image/jpeg")

    def _create_placeholder(text: str) -> bytes:
        import numpy as np
        img = np.zeros((480, 640, 3), dtype=np.uint8)
        img[:] = (30, 30, 30)
        cv2.putText(img, text, (120, 250),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (100, 100, 100), 2)
        _, buffer = cv2.imencode('.jpg', img)
        return buffer.tobytes()

    # ==================== SocketIO Events ====================

    @socketio.on("connect")
    def on_connect():
        logger.debug("Web client connected")

    @socketio.on("request_status")
    def on_request_status():
        status = printer_client.status.to_dict()
        status["ssim_score"] = monitor.latest_ssim_score
        socketio.emit("status_update", status)

    return app, socketio
