# 🏎️ F1 Telemetry Studio

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Qt6 PySide6](https://img.shields.io/badge/GUI-PySide6%20(Qt6)-41CD52?logo=qt&logoColor=white)
![PyQtGraph](https://img.shields.io/badge/Charts-PyQtGraph%2060%20FPS-E10600)
![Data Engine](https://img.shields.io/badge/Data-FastF1%20%2B%20OpenF1-FF8000)
![Tests](https://img.shields.io/badge/Tests-pytest%20%2B%20pytest--qt-22C55E)

**F1 Telemetry Studio** is a high-performance native desktop telemetry & race-engineering suite built in **100% Python** (`PySide6` + `PyQtGraph` + `FastF1` / `OpenF1`). Inspired by professional motorsport pitwall tools (*MoTeC i2* / *F1 Pitwall*), it lets you inspect single-driver laps or compare up to **3 drivers / laps simultaneously** across 7 synchronized telemetry channels, an interactive 2D circuit map, and a tyre-stint & sector analysis dashboard.

---

## 📸 Screenshots

### Head-to-Head & Multi-Driver Telemetry (`2024 Italian GP — Qualifying: Norris vs Piastri`)
![Monza 2024 Qualifying Telemetry Comparison](docs/screenshots/monza_2024_qualifying.png)

### Single-Driver Mode with Automatic Speed Heatmap
![Single Driver Analysis Mode](docs/screenshots/single_driver_heatmap.png)

### Session Pace Evolution, Pirelli Stint Strategy & Purple Sectors
![Session Pace, Stints and Purple Sectors](docs/screenshots/pace_stints_sectors.png)

---

## ✨ Key Features

### 1. Flexible 1, 2, or 3 Driver / Lap Modes
- **1-Driver Mode (Single-Lap Engineering)**: Automatically hides redundant $\Delta t$ traces to maximize vertical space for driving inputs and switches the 2D circuit map to **Speed Heatmap** mode.
- **2-Driver Mode (Head-to-Head)**: Computes millisecond-accurate **$\Delta$ Time ($\Delta t$)** over a shared 2,000-point spatial distance grid and enables **25 Mini-Sector Dominance** on the track map.
- **3-Driver Mode (Multi-Car Overlay)**: Overlays a third driver or lap across all telemetry strip-charts, live HUD columns, mini-sectors, and race-pace charts.
- **Same-Driver & Teammate Disambiguation**: Compare two different laps from the *same* driver (e.g., `LEC Lap 14` vs `LEC Lap 22` on different tyre compounds) or teammates sharing a constructor color—secondary traces automatically adopt high-contrast accents and dashed/dotted line styles.

### 2. 7 Synchronized 60 FPS Telemetry Channels
All channels are pixel-aligned and X-axis-linked over **Track Distance `[m]`**:
1. **$\Delta$ Time `[s]`** — Cumulative time gain/loss relative to the reference driver (`P1`), with zero-reference guide.
2. **Speed `[km/h]`** — Overlaid with official circuit corner markers (`T1`, `T2`, …, `Tn`).
3. **Throttle `[%]`** — Pedal application (`0–100%`).
4. **Brake `[%]`** — Braking zones and pressure profile.
5. **Gear (`1–8`)** — Stepped transmission trace.
6. **RPM** — Engine revs across upshifts and braking downshifts.
7. **DRS (`ON/OFF`)** — Drag Reduction System activation zones.

- **Magnetic Crosshair**: Hovering anywhere on any chart moves a synchronized cursor across all 7 channels at **60 FPS**, updates the live numeric HUD, and animates each car's live position marker around the 2D circuit.
- **Per-Channel Visibility Toggles & Linked Zoom**: Toggle any channel or corner guide on/off; zoom into a single braking zone with the mouse wheel or drag-pan and reset anytime with **Reset Zoom**.

### 3. Interactive 2D Vector Circuit Map & Live Pitwall HUD
- **Official Track Geometry & Rotation**: Uses `FastF1` / MultiViewer circuit metadata to rotate `(X, Y)` coordinates to broadcast orientation and place official corner numbers (`1..n`) and the Start/Finish (`S/F`) marker.
- **3 Switchable Track Overlays**:
  - **Mini-Sectors**: Splits the lap into 25 equal spatial micro-sectors colored by the fastest driver in each segment.
  - **Speed**: Smooth multi-stop engineering heatmap from slow hairpins (blue) to top speed (crimson).
  - **Braking**: Highlights full-throttle sections (emerald), partial-throttle/apex coasting (amber), and heavy braking zones (red).
- **Bi-Directional Navigation**: Click anywhere on the 2D circuit map to snap the telemetry crosshair directly to that corner across all 7 charts.

### 4. Session Pace, Pirelli Tyre Stints & Purple Sectors
- **Lap-Time Evolution Chart**: Plots lap times formatted as `M:SS.s` with individual scatter points colored by official **Pirelli compound** (`SOFT`, `MEDIUM`, `HARD`, `INTERMEDIATE`, `WET`) and hover tooltips showing lap number, time, compound, and tyre age.
- **Smart Anomaly Filter**: One-click `107% / Pit In-Out` toggle filters out Safety Car laps, pit stops, and cooldown laps so true race/stint degradation stands out clearly.
- **Stint Strategy Gantt Chart**: Horizontal bars per driver showing compound sequence, stint length, and clean average stint pace.
- **Best Sectors & Theoretical Ideal Lap Table**: Compares `Best S1`, `Best S2`, `Best S3`, `Ideal Lap` (sum of personal best sectors), `Actual Best`, remaining theoretical margin, and `Speed Trap`, highlighting overall benchmark values in **F1 Purple (`#C084FC`)**.

### 5. Hybrid `FastF1 + OpenF1` Data Engine (Zero Account Needed!)
Formula 1 recently restricted anonymous access to `livetiming.formula1.com` (`HTTP 401`), requiring an active F1 TV token in `FastF1 v3.9+`. **F1 Telemetry Studio** solves this transparently with a dual-provider architecture:
- **Free Out-of-the-Box Mode (`2023 – Present`)**: Automatically combines **OpenF1** (`3.7 Hz` car telemetry, GPS location, laps, stints, and weather) with **FastF1 MultiViewer** circuit geometry/corners. Fetches telemetry lazily *per selected lap* and caches JSON locally on disk—initial loads take only a few seconds and cached reloads complete in **~1–2 seconds** with **zero login or subscription**.
- **Optional `🔑 F1 TV` Native Login (`2018 – 2022` Historical Archive)**: Built-in Qt6 login dialog lets F1 TV subscribers authenticate directly from the header bar (without ever touching a CLI prompt) to unlock historical `2018–2022` seasons via `FastF1`.

### 6. High-Resolution Exports
- **📷 PNG Export**: Saves a crisp `1920px` Full-HD snapshot of the active telemetry comparison stack.
- **📄 CSV Export**: Exports the aligned 2,000-point spatial telemetry matrix (`Distance_m`, `Speed`, `Throttle`, `Brake`, `Gear`, `RPM`, `DRS`, `Time_s`, `Delta_s` for all active traces) with `UTF-8-BOM` encoding for immediate use in Excel, MATLAB, or Python notebooks.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    subgraph UI["UI Layer — PySide6 (Qt6 Pitwall Dark Theme)"]
        SB["SessionSelectorBar\nSeason • GP • Session • 1/2/3 Driver Slots"]
        TC["TelemetryCanvas (PyQtGraph)\n7 X-Linked Channels + 60 FPS Crosshair"]
        TM["TrackMapWidget (PyQtGraph)\n2D Circuit • 3 Modes • Live HUD"]
        SP["StintPaceWidget\nLap Pace • Pirelli Stints • Purple Sectors"]
        AD["F1LoginDialog\nOptional F1 TV Token Sign-In"]
    end

    subgraph Async["Concurrency Layer"]
        WK["TaskWorker (QRunnable / QThreadPool)\nNon-blocking I/O + Progress Signals"]
    end

    subgraph Core["Core Engine — Python / NumPy / Pandas"]
        SM["SessionManager\nCalendar • Driver Metadata • Color Disambiguation"]
        OF["OpenF1Provider (2023–Present)\nZero-Account Per-Lap Telemetry + Disk Cache"]
        FF["FastF1 + MultiViewer API\nOfficial Circuit Corners • F1 TV 2018–Present"]
        TP["TelemetryProcessor\n2,000-pt Spatial Interpolation • Δt • Mini-Sectors"]
        CM["CacheManager\nLocal AppData Binary & JSON Cache"]
    end

    SB -->|Async Request| WK
    AD --> FF
    WK --> SM
    SM --> OF
    SM --> FF
    OF --> CM
    FF --> CM
    SM --> TP
    TP -->|Zero-Copy NumPy Arrays| TC
    TP -->|Rotated XY & 25 Mini-Sectors| TM
    TP -->|Stints & Sector Bests| SP
    TC <-->|Bi-directional 60 FPS Cursor Sync| TM
```

### Why 100% Native Python (`PySide6` + `PyQtGraph`)?
- **Zero-Copy Rendering**: `FastF1` and `OpenF1` pipelines operate on `NumPy` arrays and `Pandas` DataFrames. Passing `NumPy` buffers directly in memory to `PyQtGraph`'s Qt6 `QGraphicsScene` eliminates the JSON serialization overhead required by Electron/web-bridge architectures and sustains smooth 60 FPS crosshair tracking across 14,000+ plotted data points.
- **Lightweight & Non-Blocking**: Runs in a native OS window using a fraction of Chromium/Electron's memory footprint, while `QThreadPool` workers keep UI interactions responsive during network downloads.

---

## 📂 Project Structure

```text
F1 Telemetry/
├── main.py                          # Application entry point (High-DPI, cache init, Qt6 QSS)
├── requirements.txt                 # Python dependencies
├── Avvia F1 Telemetry.bat           # One-click Windows launcher
├── docs/
│   └── screenshots/                 # Rendered UI previews
├── src/
│   ├── core/
│   │   ├── cache_manager.py         # Local disk cache setup, size tracking & cleanup
│   │   ├── f1_auth.py               # Non-blocking F1 TV token status & OAuth PKCE login wrapper
│   │   ├── models.py                # Dataclasses for sessions, aligned traces, corners & stints
│   │   ├── openf1_provider.py       # Free zero-account OpenF1 + MultiViewer hybrid session engine
│   │   ├── session_manager.py       # Season schedule, session loader & teammate style disambiguation
│   │   ├── telemetry_processor.py   # 2,000-pt spatial interpolation, Δt, XY rotation & pace builder
│   │   └── workers.py               # Qt QRunnable background worker & signal definitions
│   └── ui/
│       ├── main_window.py           # Main window orchestration, worker lifecycle & PNG/CSV exports
│       ├── theme.py                 # Pitwall Dark QSS stylesheet, Pirelli palette & pen helpers
│       └── widgets/
│           ├── f1_login_dialog.py   # Optional GUI dialog for F1 TV authentication
│           ├── session_bar.py       # Top control bar with 1 / 2 / 3 driver mode pills & lap pickers
│           ├── stint_pace_widget.py # Session pace chart, Pirelli stint Gantt & purple sectors table
│           ├── telemetry_canvas.py  # 7-channel X-linked PyQtGraph strip-chart stack
│           └── track_map_widget.py  # 2D vector circuit map, lap summary cards & live cursor HUD
└── tests/
    ├── conftest.py                  # Deterministic synthetic FastF1 session & telemetry fixtures
    ├── test_telemetry_processor.py  # Unit tests for interpolation, Δt sign, XY rotation & stints
    └── test_ui_widgets.py           # GUI tests (pytest-qt) for 1/2/3 driver modes, sync & exports
```

---

## 🚀 Installation & Quick Start

### Prerequisites
- **Python 3.10+** (tested on **Python 3.12**)
- Windows, macOS, or Linux

### 1. Clone the Repository
```bash
git clone https://github.com/<your-username>/F1-Telemetry-Analysis.git
cd F1-Telemetry-Analysis
```

### 2. Create a Virtual Environment & Install Dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Launch the Application
```bash
python main.py
```
*(On Windows, you can also double-click `Avvia F1 Telemetry.bat`).*

---

## 🧭 Usage Guide

1. **Select an Event**: Choose a **Season** (`2023–present` works immediately without any account; `2018–2022` with optional F1 TV login), pick a **Grand Prix**, select a **Session** (`FP1`, `FP2`, `FP3`, `Sprint Qualifying`, `Sprint`, `Qualifying`, `Race`), and click **`CARICA SESSIONE`**.
2. **Choose Analysis Mode**:
   - Click **`1 Pilota`**, **`2 Piloti`**, or **`3 Piloti`** in the top bar.
   - Pick any driver and either keep **`⚡ Giro Veloce`** (automatic personal best) or choose any specific lap number from the dropdown—even selecting the **same driver in two slots** to compare tyre degradation or setup changes across stints.
3. **Explore Telemetry & Track Map**:
   - Move your cursor across any telemetry plot to inspect real-time metrics in the bottom-right HUD and watch the cars move along the circuit.
   - Scroll the mouse wheel over a chart to zoom into braking zones; drag horizontally to pan along the lap; click **`🔍 Reset Zoom`** to restore the full lap.
   - Click **`Mini-Settori`**, **`Velocità`**, or **`Frenata`** above the track map to switch circuit visualizations, or click directly on a corner on the map to jump the telemetry crosshair there.
4. **Analyze Race Pace & Sectors**:
   - Switch to the **`🛞 Passo Sessione, Stint & Settori`** tab to inspect lap-by-lap pace degradation, Pirelli compound history, and purple sector benchmarks.
5. **Export & Cache**:
   - Use **`📷 PNG`** or **`📄 CSV`** in the header bar to export charts or raw aligned telemetry matrices into `./exports/`.
   - Local cache files are stored automatically in `%LOCALAPPDATA%\F1TelemetryStudio\cache` (outside cloud-synced Desktop folders like OneDrive) and can be cleared anytime from the bottom-right status bar.

---

## 🧪 Running Automated Tests

The test suite validates both the vectorized numerical engine and the Qt6 graphical interface offline (using deterministic synthetic circuit & telemetry fixtures via `pytest` and `pytest-qt`):

```bash
pytest tests -v
```

For headless CI environments:
```bash
QT_QPA_PLATFORM=offscreen pytest tests -v
```

---

## ⚖️ Disclaimer

This project is an unofficial, open-source engineering and data-visualization tool and is **not** associated in any way with the Formula 1 companies, FIA, or any Formula 1 team. *F1*, *FORMULA ONE*, *FORMULA 1*, *FIA FORMULA ONE WORLD CHAMPIONSHIP*, *GRAND PRIX*, and related marks are trade marks of Formula One Licensing B.V.
