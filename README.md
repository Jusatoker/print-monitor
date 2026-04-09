# 🖨️ Elegoo Centauri Carbon Print Monitor

AI-powered print failure detection and remote monitoring for the Elegoo Centauri Carbon 3D printer. Runs in Docker, connects over WiFi, and notifies you via Telegram.

## ✨ Features

- **🤖 AI Failure Detection** — YOLOv8 detects spaghetti, warping, stringing, layer shifts
- **📐 Reference Comparison** — SSIM compares live camera vs G-code reference layer-by-layer
- **🛑 Auto-Stop** — Automatically stops the print when critical failures are detected
- **📱 Telegram Bot** — Full printer control from your phone (status, pause, stop, resume, reprint)
- **🌐 Web Dashboard** — Live camera feed, side-by-side comparison, controls, alert history
- **📊 Progress Alerts** — Milestone notifications at 25%, 50%, 75% completion
- **🌡️ Temperature Monitoring** — Alerts if hotend or bed temps go out of range
- **📤 G-code Upload** — Upload G-code for layer-by-layer comparison, or auto-fetch from printer

## 🚀 Quick Start

### 1. Clone the repo

```bash
git clone https://github.com/YOUR_USERNAME/print-monitor.git
cd print-monitor
```

### 2. Create your config

```bash
cp config.example.yml config.yml
```

Edit `config.yml` and set:
- **`printer.ip`** — Your printer's IP address (find it in the Elegoo app or your router)
- **`telegram.bot_token`** — Your Telegram bot token (see below)
- **`telegram.chat_id`** — Your Telegram chat ID (see below)

### 3. Run with Docker

```bash
docker compose up -d
```

### 4. Open the dashboard

Go to **http://localhost:5000** in your browser.

### 5. Message your Telegram bot

Send `/help` to see all commands!

## 📱 Telegram Bot Setup

### Get a Bot Token

1. Open Telegram and search for **@BotFather**
2. Send `/newbot`
3. Follow the prompts to name your bot
4. Copy the token (looks like `123456789:ABCdefGHI...`)
5. Paste it in `config.yml` as `telegram.bot_token`

### Get Your Chat ID

1. Search for **@userinfobot** on Telegram
2. Send `/start`
3. It will reply with your Chat ID number
4. Paste it in `config.yml` as `telegram.chat_id`

## 📱 Telegram Commands

### Monitoring
| Command | Description |
|---|---|
| `/status` | Full printer status |
| `/photo` | Live camera snapshot |
| `/temps` | Current temperatures |
| `/progress` | Print progress bar |
| `/compare` | Side-by-side reference comparison |
| `/similarity` | Current SSIM similarity score |
| `/currentfile` | Info about current print file |

### Printer Control
| Command | Description |
|---|---|
| `/pause` | Pause the current print |
| `/resume` | Resume a paused print |
| `/stop` | Stop/cancel print (with confirmation) |
| `/reprint` | Reprint the last file (with confirmation) |
| `/files` | List files on the printer |

### Settings
| Command | Description |
|---|---|
| `/alerts on/off` | Toggle AI failure alerts |
| `/sensitivity low/med/high` | Set detection sensitivity |
| `/milestones on/off` | Toggle progress notifications |

## 🔍 How Detection Works

### Dual Detection System

1. **YOLOv8 AI Detection** — A neural network trained to spot:
   - 🍝 Spaghetti (filament mess) → **Auto-stops print**
   - 📏 Layer shifts → **Auto-stops print**
   - 🔥 Warping → Warning alert (optional auto-pause)
   - 🧵 Stringing → Warning alert
   - 💧 Blobs → Warning alert

2. **SSIM Reference Comparison** — Compares the live camera view against what the G-code *should* look like at the current progress:
   - Score > 0.75 → ✅ Looks good
   - Score 0.60-0.75 → ⚠️ Warning
   - Score < 0.60 → 🚨 Auto-stop

### G-code Reference

For SSIM comparison, the system needs the G-code file. It tries to get it automatically:
1. **Auto-download** from the printer (if HTTP endpoint available)
2. **Thumbnail extraction** from the G-code embedded previews
3. **Manual upload** via the web dashboard drag-and-drop

## 🌐 Web Dashboard

The dashboard at `http://localhost:5000` provides:
- **Live camera feed** with AI detection overlays
- **Side-by-side comparison** (reference vs live)
- **SSIM similarity gauge**
- **Print progress** with layer count and ETA
- **Temperature display** (hotend and bed)
- **Control buttons** (pause, resume, stop)
- **G-code upload** (drag and drop)
- **Alert history** log
- **Settings** (alerts toggle, sensitivity, milestones)

## ⚙️ Configuration

All settings are in `config.yml`. Key options:

```yaml
printer:
  ip: "192.168.1.100"     # Printer IP on your network
  port: 3030              # SDCP port (default, don't change)

telegram:
  bot_token: "..."        # From @BotFather
  chat_id: "..."          # From @userinfobot

detection:
  confidence_threshold: 0.65    # AI detection sensitivity
  check_interval_seconds: 2     # How often to check (seconds)
  auto_stop_on_spaghetti: true  # Auto-stop on critical failure
  ssim_threshold: 0.60          # SSIM critical threshold
```

## 🔧 Troubleshooting

### "Printer IP not configured"
Edit `config.yml` and set `printer.ip` to your printer's actual IP address.

### "Cannot connect to printer"
- Make sure the printer is on and connected to WiFi
- Make sure the Docker host is on the same network as the printer
- Try pinging the printer: `ping 192.168.1.XXX`
- The SDCP port is 3030 — ensure no firewall blocks it

### "Telegram bot not responding"
- Verify your `bot_token` is correct
- Verify your `chat_id` is correct
- Make sure the Docker container has internet access

### "No camera feed"
- The camera stream is enabled via SDCP command 386
- The system automatically requests it — check logs for errors
- Some firmware versions may need updating

### Docker build fails
```bash
docker compose build --no-cache
```

## 🏗️ Architecture

```
┌─────────────────────────────────────────────┐
│             Docker Container                │
│                                             │
│  Printer ←──WebSocket──→ SDCP Client        │
│                              │              │
│                    ┌─────────┴─────────┐    │
│                    │   Monitor Engine   │    │
│                    │  YOLOv8 + SSIM    │    │
│                    └────────┬──────────┘    │
│                     ┌───────┴──────┐        │
│                     │              │        │
│               Telegram Bot    Flask Web     │
│              (commands/alerts) (dashboard)  │
└─────────────────────────────────────────────┘
```

## 📄 License

MIT — Use freely, modify as needed!
