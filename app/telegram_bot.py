"""
Telegram Bot for Print Monitor
Full printer control, status monitoring, and alert notifications.
"""

import asyncio
import io
import logging
import time
from typing import Optional

import cv2
import numpy as np
from telegram import (
    Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
)
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler,
    ContextTypes, MessageHandler, filters
)

logger = logging.getLogger("PrintMonitor.TelegramBot")


class PrinterTelegramBot:
    """Telegram bot for monitoring and controlling the Elegoo Centauri Carbon."""

    def __init__(self, config: dict, printer_client, monitor):
        self.config = config
        self.printer = printer_client
        self.monitor = monitor

        tg_cfg = config.get("telegram", {})
        self.bot_token = tg_cfg.get("bot_token", "")
        self.chat_id = str(tg_cfg.get("chat_id", ""))

        self._app: Optional[Application] = None
        self._bot: Optional[Bot] = None

    def is_configured(self) -> bool:
        """Check if Telegram bot is properly configured."""
        return (self.bot_token and self.bot_token != "YOUR_BOT_TOKEN_HERE"
                and self.chat_id and self.chat_id != "YOUR_CHAT_ID_HERE")

    async def start(self):
        """Start the Telegram bot."""
        if not self.is_configured():
            logger.warning("Telegram bot not configured — skipping")
            logger.warning("Set bot_token and chat_id in config.yml")
            return

        try:
            self._app = (
                Application.builder()
                .token(self.bot_token)
                .build()
            )

            # Register command handlers
            self._register_handlers()

            # Initialize and start polling
            await self._app.initialize()
            await self._app.start()
            await self._app.updater.start_polling(drop_pending_updates=True)

            self._bot = self._app.bot
            logger.info("Telegram bot started successfully")

            # Send startup message
            await self.send_message("🖨️ *Print Monitor Online!*\n\n"
                                     "Type /help to see available commands.",
                                     parse_mode="Markdown")

        except Exception as e:
            logger.error(f"Failed to start Telegram bot: {e}", exc_info=True)

    def _register_handlers(self):
        """Register all command and callback handlers."""
        handlers = [
            CommandHandler("start", self._cmd_start),
            CommandHandler("help", self._cmd_help),
            CommandHandler("status", self._cmd_status),
            CommandHandler("photo", self._cmd_photo),
            CommandHandler("temps", self._cmd_temps),
            CommandHandler("progress", self._cmd_progress),
            CommandHandler("pause", self._cmd_pause),
            CommandHandler("resume", self._cmd_resume),
            CommandHandler("stop", self._cmd_stop),
            CommandHandler("reprint", self._cmd_reprint),
            CommandHandler("files", self._cmd_files),
            CommandHandler("currentfile", self._cmd_currentfile),
            CommandHandler("compare", self._cmd_compare),
            CommandHandler("similarity", self._cmd_similarity),
            CommandHandler("alerts", self._cmd_alerts),
            CommandHandler("sensitivity", self._cmd_sensitivity),
            CommandHandler("milestones", self._cmd_milestones),
            CallbackQueryHandler(self._callback_handler),
        ]
        for handler in handlers:
            self._app.add_handler(handler)

    def _is_authorized(self, update: Update) -> bool:
        """Check if the message is from the authorized chat."""
        chat_id = str(update.effective_chat.id)
        if chat_id != self.chat_id:
            logger.warning(f"Unauthorized access from chat_id: {chat_id}")
            return False
        return True

    # ==================== Command Handlers ====================

    async def _cmd_start(self, update: Update,
                          context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            await update.message.reply_text("⛔ Unauthorized. Check your chat_id in config.")
            return
        await update.message.reply_text(
            "🖨️ *Elegoo Centauri Carbon Print Monitor*\n\n"
            "I'll watch your prints and alert you if anything goes wrong!\n\n"
            f"Your Chat ID: `{update.effective_chat.id}`\n\n"
            "Type /help to see all commands.",
            parse_mode="Markdown"
        )

    async def _cmd_help(self, update: Update,
                         context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        help_text = (
            "📋 *Available Commands*\n\n"
            "*📊 Monitoring*\n"
            "/status — Full printer status\n"
            "/photo — Live camera snapshot\n"
            "/temps — Current temperatures\n"
            "/progress — Print progress bar\n"
            "/compare — Side-by-side comparison\n"
            "/similarity — Current SSIM score\n"
            "/currentfile — Current print file info\n\n"
            "*🎮 Printer Control*\n"
            "/pause — Pause the print\n"
            "/resume — Resume paused print\n"
            "/stop — Stop/cancel the print\n"
            "/reprint — Reprint the last file\n"
            "/files — List files on printer\n\n"
            "*⚙️ Settings*\n"
            "/alerts on/off — Toggle failure alerts\n"
            "/sensitivity low/med/high — Detection sensitivity\n"
            "/milestones on/off — Progress notifications\n"
        )
        await update.message.reply_text(help_text, parse_mode="Markdown")

    async def _cmd_status(self, update: Update,
                           context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        s = self.printer.status

        # Build progress bar
        bar_length = 20
        filled = int(s.progress / 100 * bar_length)
        bar = "█" * filled + "░" * (bar_length - filled)

        status_icon = {"Printing": "🟢", "Paused": "🟡",
                        "Idle": "⚪", "Disconnected": "🔴"}.get(s.status_text, "❓")

        text = (
            f"🖨️ *Printer Status*\n\n"
            f"Status: {status_icon} {s.status_text}\n"
        )

        if s.printing or s.paused:
            text += (
                f"File: `{s.filename}`\n"
                f"Progress: {s.progress:.1f}%\n"
                f"[{bar}]\n"
                f"Layer: {s.current_layer} / {s.total_layers}\n"
                f"ETA: {s.eta_str}\n"
            )

        text += (
            f"\n🌡️ *Temperatures*\n"
            f"Hotend: {s.hotend_temp:.1f}°C → {s.hotend_target:.1f}°C\n"
            f"Bed: {s.bed_temp:.1f}°C → {s.bed_target:.1f}°C\n"
        )

        ssim_score = self.monitor.latest_ssim_score
        if ssim_score is not None:
            text += f"\n📐 SSIM: {ssim_score:.2f}\n"

        text += f"\n🔗 Connected: {'✅' if s.connected else '❌'}"

        await update.message.reply_text(text, parse_mode="Markdown")

    async def _cmd_photo(self, update: Update,
                          context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        await update.message.reply_text("📸 Grabbing snapshot...")

        frame_bytes = self.monitor.get_frame_jpeg(annotated=True)
        if frame_bytes:
            await update.message.reply_photo(
                photo=io.BytesIO(frame_bytes),
                caption=f"🖨️ Live view — {self.printer.status.status_text} "
                        f"({self.printer.status.progress:.1f}%)"
            )
        else:
            # Try grabbing directly
            frame = await self.printer.grab_camera_frame()
            if frame is not None:
                success, buffer = cv2.imencode('.jpg', frame)
                if success:
                    await update.message.reply_photo(
                        photo=io.BytesIO(buffer.tobytes()),
                        caption="📸 Direct camera snapshot"
                    )
                    return
            await update.message.reply_text("❌ Could not grab camera frame")

    async def _cmd_temps(self, update: Update,
                          context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        s = self.printer.status
        text = (
            f"🌡️ *Temperatures*\n\n"
            f"Hotend: {s.hotend_temp:.1f}°C → {s.hotend_target:.1f}°C\n"
            f"Bed: {s.bed_temp:.1f}°C → {s.bed_target:.1f}°C"
        )
        await update.message.reply_text(text, parse_mode="Markdown")

    async def _cmd_progress(self, update: Update,
                              context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        s = self.printer.status
        if not s.printing and not s.paused:
            await update.message.reply_text("⚪ No active print")
            return

        bar_length = 30
        filled = int(s.progress / 100 * bar_length)
        bar = "█" * filled + "░" * (bar_length - filled)

        text = (
            f"📊 *Print Progress*\n\n"
            f"`[{bar}]`\n"
            f"*{s.progress:.1f}%*\n\n"
            f"File: `{s.filename}`\n"
            f"Layer: {s.current_layer} / {s.total_layers}\n"
            f"ETA: {s.eta_str}"
        )
        await update.message.reply_text(text, parse_mode="Markdown")

    async def _cmd_pause(self, update: Update,
                          context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        if not self.printer.status.printing:
            await update.message.reply_text("⚪ No active print to pause")
            return
        result = await self.printer.pause_print()
        if result is not None:
            await update.message.reply_text("⏸️ Print paused!")
        else:
            await update.message.reply_text("❌ Failed to pause print")

    async def _cmd_resume(self, update: Update,
                           context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        if not self.printer.status.paused:
            await update.message.reply_text("⚪ Print is not paused")
            return
        result = await self.printer.resume_print()
        if result is not None:
            await update.message.reply_text("▶️ Print resumed!")
        else:
            await update.message.reply_text("❌ Failed to resume print")

    async def _cmd_stop(self, update: Update,
                         context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        if not self.printer.status.printing and not self.printer.status.paused:
            await update.message.reply_text("⚪ No active print to stop")
            return

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Yes, Stop It", callback_data="confirm_stop"),
                InlineKeyboardButton("❌ Cancel", callback_data="cancel_stop"),
            ]
        ])
        await update.message.reply_text(
            f"⚠️ Are you sure you want to *STOP* the print?\n\n"
            f"File: `{self.printer.status.filename}`\n"
            f"Progress: {self.printer.status.progress:.1f}%",
            reply_markup=keyboard,
            parse_mode="Markdown"
        )

    async def _cmd_reprint(self, update: Update,
                            context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        last_file = (self.printer.status.last_printed_file or
                     self.printer.status.filepath)
        if not last_file:
            await update.message.reply_text("❌ No previous print file found")
            return

        if self.printer.status.printing:
            await update.message.reply_text("⚠️ A print is already running. "
                                             "Stop it first with /stop")
            return

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Yes, Reprint", callback_data="confirm_reprint"),
                InlineKeyboardButton("❌ Cancel", callback_data="cancel_reprint"),
            ]
        ])
        await update.message.reply_text(
            f"🔄 Reprint last file?\n\n"
            f"File: `{last_file}`",
            reply_markup=keyboard,
            parse_mode="Markdown"
        )

    async def _cmd_files(self, update: Update,
                          context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        await update.message.reply_text("📂 Fetching file list...")

        files = await self.printer.list_files("/local/")
        usb_files = await self.printer.list_files("/usb/")
        files.extend(usb_files)

        if not files:
            await update.message.reply_text("📂 No files found on printer")
            return

        text = "📂 *Files on Printer*\n\n"
        for f in files[:30]:  # Limit to 30
            name = f.get("name", "unknown")
            ftype = "📁" if f.get("type", 0) == 0 else "📄"
            size = f.get("usedSize", 0)
            size_str = f"{size / 1024:.0f}KB" if size > 0 else ""
            text += f"{ftype} `{name}` {size_str}\n"

        if len(files) > 30:
            text += f"\n... and {len(files) - 30} more files"

        await update.message.reply_text(text, parse_mode="Markdown")

    async def _cmd_currentfile(self, update: Update,
                                context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        s = self.printer.status
        if not s.filename:
            await update.message.reply_text("⚪ No file currently loaded")
            return

        text = (
            f"📄 *Current File*\n\n"
            f"Name: `{s.filename}`\n"
            f"Path: `{s.filepath}`\n"
        )

        # Send thumbnail if available
        if s.thumbnail_url:
            text += f"\nThumbnail available"
            try:
                await update.message.reply_photo(
                    photo=s.thumbnail_url,
                    caption=text,
                    parse_mode="Markdown"
                )
                return
            except Exception:
                pass

        await update.message.reply_text(text, parse_mode="Markdown")

    async def _cmd_compare(self, update: Update,
                            context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return

        frame_bytes = self.monitor.get_frame_jpeg(annotated=False)
        ref_bytes = self.monitor.get_reference_jpeg()

        if frame_bytes and ref_bytes:
            # Send both images
            await update.message.reply_photo(
                photo=io.BytesIO(ref_bytes),
                caption="📐 Reference (G-code)"
            )
            ssim_score = self.monitor.latest_ssim_score
            caption = f"📸 Live camera"
            if ssim_score is not None:
                caption += f" — SSIM: {ssim_score:.2f}"
            await update.message.reply_photo(
                photo=io.BytesIO(frame_bytes),
                caption=caption
            )
        elif frame_bytes:
            await update.message.reply_photo(
                photo=io.BytesIO(frame_bytes),
                caption="📸 No G-code reference loaded for comparison"
            )
        else:
            await update.message.reply_text(
                "❌ No frames available. Is the camera on?"
            )

    async def _cmd_similarity(self, update: Update,
                               context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        score = self.monitor.latest_ssim_score
        if score is None:
            await update.message.reply_text(
                "📐 No SSIM score available\n"
                "(Upload G-code or wait for print to pass 15%)"
            )
            return

        emoji = "✅" if score > 0.75 else "⚠️" if score > 0.60 else "🚨"
        bar_length = 20
        filled = int(score * bar_length)
        bar = "█" * filled + "░" * (bar_length - filled)

        await update.message.reply_text(
            f"📐 *Similarity Score*\n\n"
            f"{emoji} SSIM: *{score:.3f}*\n"
            f"`[{bar}]`\n\n"
            f"Threshold: {self.monitor.ssim_threshold} (critical)\n"
            f"Warning: {self.monitor.ssim_warning_threshold}",
            parse_mode="Markdown"
        )

    async def _cmd_alerts(self, update: Update,
                           context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        args = context.args
        if not args:
            status = "ON ✅" if self.monitor._alerts_enabled else "OFF ❌"
            await update.message.reply_text(
                f"🔔 Alerts are currently: *{status}*\n\n"
                f"Usage: /alerts on | /alerts off",
                parse_mode="Markdown"
            )
            return

        setting = args[0].lower()
        if setting == "on":
            self.monitor.set_alerts_enabled(True)
            await update.message.reply_text("🔔 Alerts enabled!")
        elif setting == "off":
            self.monitor.set_alerts_enabled(False)
            await update.message.reply_text("🔕 Alerts disabled")
        else:
            await update.message.reply_text("Usage: /alerts on | /alerts off")

    async def _cmd_sensitivity(self, update: Update,
                                context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        args = context.args
        if not args:
            await update.message.reply_text(
                f"🎯 Current sensitivity: *{self.monitor._sensitivity_level}*\n"
                f"Confidence threshold: {self.monitor.confidence_threshold}\n\n"
                f"Usage: /sensitivity low | med | high",
                parse_mode="Markdown"
            )
            return

        level = args[0].lower()
        level_map = {"low": "low", "med": "medium", "medium": "medium",
                     "high": "high"}
        if level not in level_map:
            await update.message.reply_text("Usage: /sensitivity low | med | high")
            return

        self.monitor.set_sensitivity(level_map[level])
        await update.message.reply_text(
            f"🎯 Sensitivity set to *{level_map[level]}*\n"
            f"Confidence threshold: {self.monitor.confidence_threshold}",
            parse_mode="Markdown"
        )

    async def _cmd_milestones(self, update: Update,
                               context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        args = context.args
        if not args:
            status = "ON ✅" if self.monitor.milestone_notifications else "OFF ❌"
            await update.message.reply_text(
                f"📊 Milestone notifications: *{status}*\n\n"
                f"Usage: /milestones on | /milestones off",
                parse_mode="Markdown"
            )
            return

        setting = args[0].lower()
        if setting == "on":
            self.monitor.milestone_notifications = True
            await update.message.reply_text("📊 Milestone notifications enabled!")
        elif setting == "off":
            self.monitor.milestone_notifications = False
            await update.message.reply_text("📊 Milestone notifications disabled")
        else:
            await update.message.reply_text("Usage: /milestones on | /milestones off")

    # ==================== Callback Query Handler ====================

    async def _callback_handler(self, update: Update,
                                 context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()

        chat_id = str(query.message.chat.id)
        if chat_id != self.chat_id:
            return

        data = query.data

        if data == "confirm_stop":
            result = await self.printer.stop_print()
            if result is not None:
                await query.edit_message_text("🛑 Print stopped!")
            else:
                await query.edit_message_text("❌ Failed to stop print")

        elif data == "cancel_stop":
            await query.edit_message_text("✅ Stop cancelled — print continues")

        elif data == "confirm_reprint":
            result = await self.printer.reprint_last()
            if result is not None:
                await query.edit_message_text("🔄 Reprint started!")
            else:
                await query.edit_message_text("❌ Failed to start reprint")

        elif data == "cancel_reprint":
            await query.edit_message_text("✅ Reprint cancelled")

    # ==================== Alert Sending ====================

    async def send_alert(self, alert):
        """Send a monitor alert to Telegram."""
        if not self.is_configured() or not self._bot:
            return

        try:
            # Send photo with alert if available
            if alert.annotated_frame is not None:
                success, buffer = cv2.imencode('.jpg', alert.annotated_frame)
                if success:
                    await self._bot.send_photo(
                        chat_id=self.chat_id,
                        photo=io.BytesIO(buffer.tobytes()),
                        caption=alert.message,
                        parse_mode="Markdown"
                    )
                    return

            # Text-only alert
            await self._bot.send_message(
                chat_id=self.chat_id,
                text=alert.message,
                parse_mode="Markdown"
            )

        except Exception as e:
            logger.error(f"Failed to send Telegram alert: {e}")

    async def send_message(self, text: str, parse_mode: str = None):
        """Send a plain text message."""
        if not self.is_configured() or not self._bot:
            return

        try:
            await self._bot.send_message(
                chat_id=self.chat_id,
                text=text,
                parse_mode=parse_mode
            )
        except Exception as e:
            logger.error(f"Failed to send Telegram message: {e}")

    async def send_photo(self, photo_bytes: bytes, caption: str = ""):
        """Send a photo."""
        if not self.is_configured() or not self._bot:
            return

        try:
            await self._bot.send_photo(
                chat_id=self.chat_id,
                photo=io.BytesIO(photo_bytes),
                caption=caption
            )
        except Exception as e:
            logger.error(f"Failed to send Telegram photo: {e}")

    async def stop(self):
        """Stop the Telegram bot."""
        if self._app:
            try:
                if self._app.updater and self._app.updater.running:
                    await self._app.updater.stop()
                if self._app.running:
                    await self._app.stop()
                await self._app.shutdown()
                logger.info("Telegram bot stopped")
            except Exception as e:
                logger.error(f"Error stopping Telegram bot: {e}")
