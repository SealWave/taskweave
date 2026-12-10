# Contributing to TaskWeave (PCOS)

Welcome! This guide will help you set up TaskWeave for development and collaboration.

## Prerequisites

### Required Software
- **Python 3.14+** (3.14.10 recommended)
- **Node.js 26.14+** (26.14.0 recommended)
- **npm** (comes with Node.js)
- **Git**

### Optional (for recording on Linux)
- **LM Studio** or any OpenAI-compatible LLM server
- **X11 session** (for input recording on Linux, or see Wayland notes)

## Quick Start

### 1. Clone the Repository
```bash
git clone https://github.com/SealWave/taskweave.git
cd taskweave
```

### 2. Backend Setup (Python)
```bash
# Create virtual environment
python3 -m venv .venv

# Activate virtual environment
source .venv/bin/activate  # Linux/Mac
# OR
.venv\Scripts\activate     # Windows

# Install dependencies
pip install -r backend/requirements.txt

# Install Playwright browsers (for web automation)
playwright install
```

### 3. Frontend Setup (Node.js/Electron)
```bash
# Install dependencies
npm install

# Build frontend
npm run build
```

### 4. Build Electron App (Optional)
```bash
# For Linux
npm run dist:linux

# For Windows
npm run dist:win

# For macOS
npm run dist:mac
```

### 5. Run the Application

**Option A: Run from AppImage (Linux)**
```bash
./dist-electron/PCOS-0.1.0.AppImage
```

**Option B: Run from source**
```bash
# Launch script (if available)
./launch.sh

# Or manually:
# Terminal 1 - Backend
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 5555

# Terminal 2 - Frontend (dev mode)
npm run dev
```

## Project Structure

```
taskweave/
├── backend/                    # Python FastAPI backend
│   ├── app/
│   │   ├── ai/                # LLM integration & optimizations
│   │   │   ├── llm_client.py
│   │   │   ├── model_capabilities.py    # NEW: Model detection
│   │   │   ├── performance_tracker.py   # NEW: Adaptive timeouts
│   │   │   ├── context_chunker.py       # NEW: Token management
│   │   │   └── pipeline_annotator.py
│   │   ├── processing/        # Event processing
│   │   │   ├── pipeline_ingestion.py
│   │   │   └── screenshot_selector.py   # NEW: Smart screenshots
│   │   ├── collectors/        # Data collection
│   │   ├── agents/            # Bot creation
│   │   └── db/                # Database operations
│   └── requirements.txt       # Python dependencies
├── frontend/                   # Angular frontend
│   ├── src/
│   └── package.json
├── electron/                   # Electron main process
├── dist-electron/             # Built Electron app
│   └── PCOS-0.1.0.AppImage   # Linux binary (kept in repo)
├── test_optimizations.py      # Test suite for new features
├── package.json               # Node.js dependencies
└── README.md
```

## Key Dependencies

### Backend (Python)
- **fastapi** - Web framework
- **uvicorn** - ASGI server
- **openai** - LLM API client
- **tiktoken** - Token counting (NEW)
- **openadapt** - Desktop recording
- **evdev** - Linux input capture
- **pynput** - Cross-platform input
- **pillow** - Image processing
- **playwright** - Browser automation

### Frontend (Node.js)
- **Angular** - Frontend framework
- **Electron** - Desktop app wrapper
- **TypeScript** - Type safety

## Running Tests

```bash
# Run optimization tests
python test_optimizations.py

# Expected output:
# 🎉 All tests passed! Ready to process sessions.
```

## Development Workflow

### 1. Backend Development
```bash
# Activate venv
source .venv/bin/activate

# Run backend with auto-reload
cd backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 5555
```

### 2. Frontend Development
```bash
# Run Angular dev server
npm run dev
# App will be at http://localhost:4200
```

### 3. Test Your Changes
```bash
# Run optimization tests
python test_optimizations.py

# Test backend endpoints
curl http://localhost:5555/api/health

# Check LLM integration
curl http://localhost:5555/api/system/platform
```

## Configuration

### LM Studio Setup (Local LLM)
1. Download and install [LM Studio](https://lmstudio.ai/)
2. Load a model (recommended: llama-3.1-8b or similar)
3. Start the local server (port 1234)
4. PCOS will auto-detect at `http://127.0.0.1:1234`

### Configuration File
Located at: `~/.pcos/lm_config.json`

```json
{
  "provider": "lm_studio",
  "base_url": "http://127.0.0.1:1234/v1",
  "model": "your-model-name",
  "context_length": 4096
}
```

## New Features (v1)

### 1. Model Capability Detection
Automatically detects:
- Vision support (can process images)
- Context window size
- JSON output support

**File**: `backend/app/ai/model_capabilities.py`

### 2. Performance Tracking
Tracks model response times and adjusts timeouts:
- Fast models: 10-30s timeout
- Slow models: 60-300s timeout

**File**: `backend/app/ai/performance_tracker.py`

### 3. Smart Screenshot Selection
Reduces screenshots by 85-90%:
- Detects major events only (clicks, Enter, etc.)
- Configurable max screenshots (default: 10)

**File**: `backend/app/processing/screenshot_selector.py`

### 4. Context-Aware Chunking
Handles large sessions:
- Token estimation with tiktoken
- Automatic splitting for large inputs
- Preserves semantic boundaries

**File**: `backend/app/ai/context_chunker.py`

## Platform-Specific Notes

### Linux
- **X11**: Recording works out of the box
- **Wayland**: Limited support (see WAYLAND_SOLUTION.md)
- **Input group**: Add user to input group for evdev access
  ```bash
  sudo usermod -a -G input $USER
  # Log out and back in
  ```

### Windows
- Uses pynput for input capture
- Run as administrator for some features

### macOS
- May require accessibility permissions
- System Preferences > Security & Privacy > Accessibility

## Common Issues

### "No module named 'tiktoken'"
```bash
source .venv/bin/activate
pip install tiktoken==0.14.0
```

### "LM Studio annotation request failed"
- Check LM Studio is running: `curl http://127.0.0.1:1234/v1/models`
- Verify model is loaded in LM Studio UI
- Check firewall not blocking port 1234

### "Cannot access input devices" (Linux)
- Add user to input group: `sudo usermod -a -G input $USER`
- Log out and back in
- If still fails, switch to X11 session

### Build fails on Linux
```bash
# Install required dependencies
sudo apt-get install python3-dev python3-venv
sudo apt-get install libevdev-dev  # For evdev
```

## Git Workflow

### Creating a Feature Branch
```bash
git checkout -b feature/my-new-feature
# Make changes
git add .
git commit -m "feat: Add new feature"
git push origin feature/my-new-feature
# Create PR on GitHub
```

### Commit Message Convention
- `feat:` New feature
- `fix:` Bug fix
- `docs:` Documentation changes
- `test:` Test updates
- `refactor:` Code refactoring
- `perf:` Performance improvements

## Documentation

- **START_HERE.md** - Quick start guide
- **READY_TO_USE.md** - User guide
- **IMPLEMENTATION_COMPLETE_GUIDE.md** - Technical details
- **ADVANCED_LLM_OPTIMIZATION.md** - LLM optimization deep dive
- **WAYLAND_SOLUTION.md** - Linux Wayland notes

## Getting Help

- **Issues**: https://github.com/SealWave/taskweave/issues
- **Discussions**: https://github.com/SealWave/taskweave/discussions
- **Documentation**: See docs/ folder

## License

[Add license information here]

## Contributors

- [@SealWave](https://github.com/SealWave) - Creator & Maintainer

---

**Ready to contribute?** Fork the repo, make your changes, and submit a PR! 🚀
