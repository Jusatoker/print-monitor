"""
Elegoo Centauri Carbon Print Monitor — Main Entrypoint
Starts all services: printer client, AI monitor, Telegram bot, web dashboard.
"""

import asyncio
import logging
import os
import signal
import sys
import threading
from pathlib import Path

import yaml

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("PrintMonitor")


def load_config() -> dict:
    """Load configuration from config.yml."""
    config_paths = [
        Path("/app/config.yml"),
        Path(os.path.dirname(os.path.dirname(__file__))) / "config.yml",
        Path("config.yml"),
    ]

    for config_path in config_paths:
        if config_path.exists():
            logger.info(f"Loading config from: {config_path}")
            with open(config_path, "r") as f:
                return yaml.safe_load(f)

    # Check for example config
    for config_path in config_paths:
        example = config_path.with_suffix(".example.yml")
        if example.exists():
            logger.error(
                f"Config file not found! Copy the example:\n"
                f"  cp {example} {config_path}"
            )

    logger.error("No config.yml found. Please create one from config.example.yml")
    sys.exit(1)


def validate_config(config: dict):
    """Validate that required config fields are present."""
    printer_ip = config.get("printer", {}).get("ip", "")
    if not printer_ip or printer_ip == "192.168.1.XXX":
        logger.error("❌ Printer IP not configured!")
        logger.error("   Edit config.yml and set printer.ip to your printer's IP address")
        sys.exit(1)

    tg = config.get("telegram", {})
    if not tg.get("bot_token") or tg["bot_token"] == "YOUR_BOT_TOKEN_HERE":
        logger.warning("⚠️  Telegram bot not configured — bot features disabled")
        logger.warning("   Set telegram.bot_token and telegram.chat_id in config.yml")


async def main():
    """Main async entrypoint."""
    logger.info("=" * 60)
    logger.info("🖨️  Elegoo Centauri Carbon Print Monitor")
    logger.info("=" * 60)

    # Load and validate config
    config = load_config()
    validate_config(config)

    printer_cfg = config.get("printer", {})
    web_cfg = config.get("web", {})

    # Import components
    from app.printer_client import SDCPClient
    from app.monitor import PrintMonitor
    from app.telegram_bot import PrinterTelegramBot
    from app.web_server import create_app, set_event_loop
    from app.gcode_parser import parse_gcode_bytes

    # Initialize printer client
    printer = SDCPClient(
        printer_ip=printer_cfg.get("ip", "192.168.1.100"),
        printer_port=printer_cfg.get("port", 3030),
        mainboard_id=printer_cfg.get("mainboard_id", ""),
    )

    # Initialize monitor
    monitor = PrintMonitor(config)

    # Initialize Telegram bot
    telegram_bot = PrinterTelegramBot(config, printer, monitor)

    # G-code reference holder (shared between web and monitor)
    gcode_ref_holder = {"ref": None}

    # ==================== Wire up callbacks ====================

    # Monitor alert → Telegram + auto-stop logic
    async def on_alert(alert):
        """Handle monitor alerts — send to Telegram and auto-stop if needed."""
        from app.monitor import AlertSeverity

        logger.warning(f"ALERT [{alert.severity.value}]: {alert.message}")

        # Send to Telegram
        await telegram_bot.send_alert(alert)

        # Auto-stop on critical spaghetti detection
        if (alert.severity == AlertSeverity.CRITICAL and
                monitor.auto_stop_spaghetti and
                alert.alert_type in ("yolo", "ssim")):
            # Check if any detection is spaghetti or critical SSIM
            should_stop = False
            for det in alert.detections:
                if det.class_name.lower() in ("spaghetti", "layer_shift"):
                    should_stop = True
                    break
            if alert.alert_type == "ssim" and alert.ssim_score is not None:
                if alert.ssim_score < monitor.ssim_threshold:
                    should_stop = True

            if should_stop and printer.status.printing:
                logger.critical("🛑 AUTO-STOPPING PRINT due to critical failure!")
                await printer.stop_print()
                await telegram_bot.send_message(
                    "🛑 *Print automatically stopped* due to critical failure detection!",
                    parse_mode="Markdown"
                )

        # Auto-pause on warping
        if (alert.severity == AlertSeverity.WARNING and
                monitor.auto_pause_warping):
            for det in alert.detections:
                if det.class_name.lower() == "warping":
                    if printer.status.printing:
                        logger.warning("⏸️ AUTO-PAUSING PRINT due to warping detection")
                        await printer.pause_print()
                        await telegram_bot.send_message(
                            "⏸️ *Print automatically paused* — warping detected.\n"
                            "Use /resume to continue or /stop to cancel.",
                            parse_mode="Markdown"
                        )
                    break

    monitor.on_alert(on_alert)

    # Printer status → attempt to auto-load G-code reference
    _gcode_attempted = set()

    def on_printer_status(status):
        """Try to auto-fetch G-code for reference when a print starts."""
        if status.printing and status.filepath and status.filepath not in _gcode_attempted:
            _gcode_attempted.add(status.filepath)
            asyncio.ensure_future(_try_auto_load_gcode(status.filepath))

    async def _try_auto_load_gcode(filepath: str):
        """Try to download G-code from printer for reference comparison."""
        logger.info(f"Attempting to auto-load G-code reference: {filepath}")
        gcode_bytes = await printer.try_download_gcode(filepath)
        if gcode_bytes:
            ref = parse_gcode_bytes(gcode_bytes, filepath)
            if ref:
                monitor.set_gcode_reference(ref)
                gcode_ref_holder["ref"] = ref
                logger.info(f"Auto-loaded G-code reference: {ref.total_layers} layers")
                await telegram_bot.send_message(
                    f"📐 G-code reference auto-loaded: {ref.total_layers} layers",
                )
            else:
                logger.warning("Downloaded G-code but failed to parse it")
        else:
            logger.info("Could not auto-download G-code — upload manually via web UI or Telegram")

    printer.on_status_update(on_printer_status)

    # ==================== Start services ====================

    # Start web server in a separate thread
    web_host = web_cfg.get("host", "0.0.0.0")
    web_port = web_cfg.get("port", 5000)

    # Store the event loop so Flask thread can schedule async work
    set_event_loop(asyncio.get_event_loop())

    flask_app, socketio = create_app(config, printer, monitor, gcode_ref_holder)

    def run_web():
        """Run the Flask web server in a thread."""
        try:
            logger.info(f"🌐 Web dashboard starting on http://{web_host}:{web_port}")
            socketio.run(flask_app, host=web_host, port=web_port,
                         debug=False, use_reloader=False, log_output=False)
        except Exception as e:
            logger.error(f"Web server error: {e}", exc_info=True)

    web_thread = threading.Thread(target=run_web, daemon=True)
    web_thread.start()

    # Start Telegram bot
    await telegram_bot.start()

    # Start printer connection and monitor in parallel
    async def run_printer():
        await printer.connect()

    async def run_monitor():
        # Wait a bit for printer to connect
        await asyncio.sleep(5)
        await monitor.run_detection_loop(
            grab_frame_func=printer.grab_camera_frame,
            printer_status_func=lambda: printer.status,
        )

    # Periodic status request to keep data fresh
    async def status_poller():
        while True:
            try:
                if printer.status.connected:
                    await printer.request_status()
            except Exception:
                pass
            await asyncio.sleep(10)

    logger.info("🚀 All services starting...")
    logger.info(f"🌐 Web dashboard: http://localhost:{web_port}")

    # Graceful shutdown
    shutdown_event = asyncio.Event()

    def signal_handler():
        logger.info("Shutdown signal received...")
        shutdown_event.set()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, signal_handler)
        except NotImplementedError:
            # Windows doesn't support add_signal_handler
            pass

    # Run all tasks
    tasks = [
        asyncio.create_task(run_printer()),
        asyncio.create_task(run_monitor()),
        asyncio.create_task(status_poller()),
    ]

    # Wait for shutdown
    await shutdown_event.wait()

    logger.info("Shutting down...")
    monitor.stop()
    await telegram_bot.stop()
    await printer.disconnect()

    for task in tasks:
        task.cancel()

    logger.info("👋 Print Monitor stopped. Goodbye!")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    except Exception as e:
        logger.critical(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)
