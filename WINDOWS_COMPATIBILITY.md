# Windows Compatibility Guide

## ✅ Full Windows Support

TaskWeave (PCOS) **fully supports Windows** with cross-platform dependencies.

---

## Platform Comparison

| Feature | Linux | Windows | macOS |
|---------|-------|---------|-------|
| **Backend (Python)** | ✅ | ✅ | ✅ |
| **Frontend (Electron)** | ✅ | ✅ | ✅ |
| **Input Capture** | evdev | pynput | pynput |
| **LM Studio** | ✅ | ✅ | ✅ |
| **OpenAdapt** | ✅ | ✅ | ✅ |
| **Build System** | npm | npm | npm |

---

## Windows Installation

### Prerequisites
- **Python 3.14+** (download from [python.org](https://www.python.org/downloads/))
- **Node.js 26.14+** (download from [nodejs.org](https://nodejs.org/))
- **Git** (download from [git-scm.com](https://git-scm.com/))

### Installation Steps

```batch
REM 1. Clone repository
git clone https://github.com/SealWave/taskweave.git
cd taskweave

REM 2. Create Python virtual environment
python -m venv .venv

REM 3. Activate virtual environment
.venv\Scripts\activate

REM 4. Install Python dependencies
pip install -r backend\requirements.txt

REM 5. Install Playwright browsers
playwright install chromium

REM 6. Install Node.js dependencies
npm install

REM 7. Build frontend
npm run build
```

### Running on Windows

**Option A: Run from source**
```batch
REM Terminal 1 - Start backend
cd backend
..\venv\Scripts\activate
uvicorn app.main:app --host 0.0.0.0 --port 5555

REM Terminal 2 - Start frontend (dev mode)
npm run dev
```

**Option B: Build Windows executable**
```batch
npm run dist:win
```

This creates `dist-electron\PCOS Setup 0.1.0.exe`

---

## Key Dependencies (Cross-Platform)

### Backend (Python)
All dependencies work on Windows:

- ✅ **fastapi** - Web framework
- ✅ **uvicorn** - ASGI server  
- ✅ **openai** - LLM client
- ✅ **tiktoken** - Token counting
- ✅ **httpx** - HTTP client
- ✅ **pillow** - Image processing
- ✅ **playwright** - Browser automation
- ✅ **openadapt** - Desktop recording
- ✅ **pynput** - Input capture (Windows native)
- ⚠️ **evdev** - Linux-only (not needed on Windows)

**Note**: `evdev` is Linux-specific but won't cause issues on Windows. The code automatically uses `pynput` as fallback.

### Frontend (Node.js)
All dependencies are cross-platform:

- ✅ **Angular** - Frontend framework
- ✅ **Electron** - Desktop wrapper
- ✅ **TypeScript** - Type safety

---

## Platform-Specific Notes

### Input Capture

**Linux**:
- Uses `evdev` for direct hardware access
- Requires user to be in `input` group
- Works with X11 and Wayland (with modifications)

**Windows**:
- Uses `pynput` library (cross-platform)
- No special permissions needed
- Works out of the box

**macOS**:
- Uses `pynput` library
- Requires Accessibility permissions
- System Preferences → Security & Privacy → Accessibility

### Path Handling

The code handles paths cross-platform:

```python
# Backend automatically detects platform
import os
db_path = os.path.expanduser("~/.pcos/model_performance.json")
# Windows: C:\Users\YourName\.pcos\model_performance.json
# Linux: /home/yourname/.pcos/model_performance.json
```

### Virtual Environment

**Linux/macOS**:
```bash
source .venv/bin/activate
```

**Windows**:
```batch
.venv\Scripts\activate
```

---

## LM Studio Configuration (Windows)

1. Download **LM Studio** from [lmstudio.ai](https://lmstudio.ai/)
2. Install and launch
3. Load a model (e.g., Llama 3.1 8B, Mistral, etc.)
4. Click **Start Server** (defaults to `http://127.0.0.1:1234`)
5. PCOS auto-detects the local server

**Configuration file** (Windows):
```
C:\Users\YourName\.pcos\lm_config.json
```

```json
{
  "provider": "lm_studio",
  "base_url": "http://127.0.0.1:1234/v1",
  "model": "your-model-name",
  "context_length": 4096
}
```

---

## Building for Windows

### Create Windows Installer

```batch
npm run dist:win
```

**Output**:
- `dist-electron\PCOS Setup 0.1.0.exe` - Installer
- `dist-electron\win-unpacked\` - Unpacked app

### Portable Build

```batch
npm run dist:win -- --portable
```

Creates a portable `.exe` that doesn't require installation.

---

## Testing on Windows

### Run Test Suite

```batch
REM Activate venv
.venv\Scripts\activate

REM Run Python tests
python test_optimizations.py

REM Expected output:
REM 🎉 All tests passed! Ready to process sessions.
```

### Test Backend API

```batch
REM Start backend
cd backend
..\venv\Scripts\activate
uvicorn app.main:app --host 0.0.0.0 --port 5555

REM In another terminal, test endpoints:
curl http://localhost:5555/api/health
curl http://localhost:5555/api/system/platform
```

---

## Common Windows Issues

### Issue: `python` command not found
**Solution**: Use `python` or `py` instead of `python3`

```batch
py -m venv .venv
py -m pip install -r backend\requirements.txt
```

### Issue: Long path names
**Solution**: Enable long paths in Windows

```batch
REM Run as Administrator
reg add HKLM\SYSTEM\CurrentControlSet\Control\FileSystem /v LongPathsEnabled /t REG_DWORD /d 1 /f
```

### Issue: `playwright install` fails
**Solution**: Run with explicit browser

```batch
playwright install chromium
```

### Issue: Permission denied errors
**Solution**: 
- Run PowerShell/CMD as Administrator
- Or adjust execution policy:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

### Issue: Cannot connect to LM Studio
**Solution**: Check firewall settings

```batch
REM Test connection
curl http://127.0.0.1:1234/v1/models

REM If blocked, add firewall rule for LM Studio
```

---

## Windows vs Linux Feature Comparison

### ✅ Identical Features
- Recording with OpenAdapt
- LLM integration (LM Studio, Gemini, OpenAI)
- Pipeline processing
- Screenshot selection
- Context chunking
- Performance tracking
- Model capability detection
- Electron UI
- All APIs

### ⚠️ Platform Differences
- **Input capture method** (evdev vs pynput)
- **File paths** (forward vs backslash)
- **Virtual env activation** (source vs Scripts\activate)

---

## Development on Windows

### Hot Reload (Development Mode)

**Terminal 1 - Backend**:
```batch
cd backend
..\venv\Scripts\activate
uvicorn app.main:app --reload --host 0.0.0.0 --port 5555
```

**Terminal 2 - Frontend**:
```batch
npm run dev
```

Navigate to `http://localhost:4200`

### VSCode Setup (Windows)

Recommended extensions:
- Python
- Angular Language Service
- ESLint
- Prettier

**`.vscode/settings.json`**:
```json
{
  "python.defaultInterpreterPath": ".venv\\Scripts\\python.exe",
  "python.terminal.activateEnvironment": true,
  "files.eol": "\n"
}
```

---

## Production Deployment (Windows)

### Create Installer

```batch
REM Build complete Windows installer
npm run dist:win

REM Output: dist-electron\PCOS Setup 0.1.0.exe
```

### Create Portable Version

```batch
REM Build portable (no install) version
npm run dist:win -- --portable

REM Output: dist-electron\PCOS 0.1.0.exe (portable)
```

### Sign the Executable (Optional)

```batch
REM Install Windows SDK for signtool
REM Then sign with your certificate:
signtool sign /f your_certificate.pfx /p password /t http://timestamp.digicert.com dist-electron\PCOS Setup 0.1.0.exe
```

---

## Summary

✅ **TaskWeave works perfectly on Windows** with:
- Full Python backend support
- Cross-platform input capture (pynput)
- Native Electron app
- LM Studio integration
- All optimization features

The only differences are:
- Command syntax (`\` vs `/`)
- Virtual env activation
- Input capture library (transparent to users)

**All core features work identically across Linux, Windows, and macOS.**

---

## Need Help?

- **Installation**: See [SETUP.md](SETUP.md)
- **Development**: See [CONTRIBUTING.md](CONTRIBUTING.md)
- **Issues**: https://github.com/SealWave/taskweave/issues
