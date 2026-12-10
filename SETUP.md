# TaskWeave (PCOS) Setup Guide

## Quick Install for Collaborators

### Prerequisites
```bash
# Check versions
python3 --version  # Need 3.14+ (3.14.10 recommended)
node --version     # Need 26.14+ (26.14.0 recommended)
npm --version
```

### 1. Clone Repository
```bash
git clone https://github.com/SealWave/taskweave.git
cd taskweave
```

### 2. Backend Setup
```bash
# Create virtual environment
python3 -m venv .venv

# Activate it
source .venv/bin/activate  # Linux/Mac
# OR
.venv\Scripts\activate     # Windows

# Install Python dependencies
pip install -r backend/requirements.txt

# Install Playwright browsers
playwright install chromium
```

### 3. Frontend Setup
```bash
# Install Node.js dependencies
npm install

# Build frontend
npm run build
```

### 4. LM Studio Setup (Optional - for local LLM)
1. Download [LM Studio](https://lmstudio.ai/)
2. Load a model (e.g., llama-3.1-8b-instruct)
3. Start local server (port 1234)

### 5. Run the Application

**Option A: Use pre-built AppImage (Linux only)**
```bash
./dist-electron/PCOS-0.1.0.AppImage
```

**Option B: Run from source**
```bash
# Terminal 1 - Start backend
cd backend
source ../.venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 5555

# Terminal 2 - Start frontend (in development mode)
npm run dev
```

**Option C: Build your own**
```bash
# Build Electron app for your platform
npm run dist:linux   # Linux
npm run dist:win     # Windows
npm run dist:mac     # macOS
```

### 6. Verify Installation
```bash
# Run test suite
python test_optimizations.py

# Expected: 🎉 All tests passed!
```

## Configuration

### LLM Configuration
Create `~/.pcos/lm_config.json`:
```json
{
  "provider": "lm_studio",
  "base_url": "http://127.0.0.1:1234/v1",
  "model": "your-model-name",
  "context_length": 4096
}
```

**Supported Providers:**
- `lm_studio` - Local LM Studio server
- `gemini` - Google Gemini (needs GEMINI_API_KEY env var)
- `openai` - OpenAI API (needs OPENAI_API_KEY env var)
- `ollama` - Local Ollama server

## Platform-Specific Notes

### Linux
**Input Capture:**
```bash
# Add user to input group (for evdev)
sudo usermod -a -G input $USER
# Log out and back in for changes to take effect
```

**Display Server:**
- X11: Full support ✓
- Wayland: Limited support (see WAYLAND_SOLUTION.md)

### Windows
- Some features may require administrator privileges
- Input capture uses pynput (works out of the box)

### macOS
- May need accessibility permissions
- Go to: System Preferences > Security & Privacy > Accessibility
- Add Terminal or your IDE to allowed apps

## Project Structure
```
taskweave/
├── backend/              # Python FastAPI backend
│   ├── app/
│   │   ├── ai/          # LLM integration (NEW optimizations)
│   │   ├── processing/  # Event processing
│   │   ├── agents/      # Bot creation
│   │   └── db/          # Database
│   └── requirements.txt # Python dependencies
├── frontend/            # Angular frontend
├── electron/            # Electron wrapper
├── test_optimizations.py # Test suite
└── package.json         # Node.js dependencies
```

## Development Workflow

### Make Changes
```bash
# Create feature branch
git checkout -b feature/my-feature

# Make changes...

# Test changes
python test_optimizations.py

# Commit
git add .
git commit -m "feat: Add my feature"

# Push
git push origin feature/my-feature
```

### Hot Reload (Development)
```bash
# Backend (auto-reloads on file changes)
cd backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 5555

# Frontend (auto-reloads on file changes)
npm run dev
```

## Common Issues

### ImportError: No module named 'tiktoken'
```bash
source .venv/bin/activate
pip install tiktoken==0.14.0
```

### Cannot connect to LM Studio
```bash
# Check if LM Studio is running
curl http://127.0.0.1:1234/v1/models

# Should return JSON with model list
```

### Permission denied on Linux
```bash
# Add to input group
sudo usermod -a -G input $USER
# Log out and back in
```

### Playwright install fails
```bash
# Install system dependencies first (Ubuntu/Debian)
sudo apt-get install libnss3 libatk1.0-0 libatk-bridge2.0-0 \
  libcups2 libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 \
  libxfixes3 libxrandr2 libgbm1 libasound2

# Then install Playwright
playwright install chromium
```

## Testing

### Run All Tests
```bash
python test_optimizations.py
```

### Run Backend Tests
```bash
cd backend
pytest
```

### Test Individual Features
```python
# Model capabilities
python -c "from backend.app.ai.model_capabilities import print_model_capabilities; print_model_capabilities('gpt-4o')"

# Performance tracking
python -c "from backend.app.ai.performance_tracker import print_all_stats; print_all_stats()"
```

## Documentation

- **START_HERE.md** - Quick start guide
- **CONTRIBUTING.md** - Full development guide
- **READY_TO_USE.md** - User guide
- **IMPLEMENTATION_COMPLETE_GUIDE.md** - Technical details
- **ADVANCED_LLM_OPTIMIZATION.md** - LLM optimizations

## Need Help?

1. Check documentation in the repo
2. Run tests: `python test_optimizations.py`
3. Create an issue: https://github.com/SealWave/taskweave/issues

## Quick Reference

```bash
# Activate venv
source .venv/bin/activate

# Start backend
cd backend && uvicorn app.main:app --reload --port 5555

# Start frontend dev
npm run dev

# Run tests
python test_optimizations.py

# Build for production
npm run dist:linux  # or dist:win, dist:mac
```

---

**Ready to contribute?** See [CONTRIBUTING.md](CONTRIBUTING.md) for details! 🚀
