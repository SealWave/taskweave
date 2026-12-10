# Screenshot Implementation Guide for PCOS

## Current Status

### Your Session (session_1796891390):
- ✅ 598 events captured
- ✅ 74 screenshot entries in database
- ❌ Screenshot data is NULL (not actually saved)
- **Reason**: Screenshots disabled in recording config (for performance)

### Current Recording Config:
- Screenshots are captured at timestamps
- But `png_data` is not stored (NULL in database)
- This is controlled by OpenAdapt's RecordingConfig

---

## Why Screenshots Matter

### Without Screenshots (Current):
```
AI sees:
- Mouse moved to (450, 300)
- Mouse clicked left button
- Key pressed: 'g'
- Key pressed: 'h'

AI guesses:
"User typed 'gh' somewhere on screen"
```

### With Screenshots (Enhanced):
```
AI sees:
- Screenshot showing a text field with cursor
- Mouse moved to text field (450, 300)
- Mouse clicked in text field
- Key pressed: 'g' → sees 'g' appear in field
- Key pressed: 'h' → sees 'gh' in field

AI knows:
"User typed 'gh' into the 'Search' field in Chrome browser"
```

---

## Implementation Plan

### Phase 1: Enable Screenshot Capture ✓ (Easiest)

**Current recording config needs to enable screenshots:**

```python
# In backend/app/record_worker.py

from openadapt_capture.config import RecordingConfig, config_override

# CURRENT (screenshots disabled):
with config_override(RecordingConfig(capture_window_data=capture_window_data)):
    record(...)

# CHANGE TO (enable screenshots):
with config_override(RecordingConfig(
    capture_window_data=capture_window_data,
    capture_screenshots=True,         # Enable screenshot capture
    screenshot_interval=0.5,          # One screenshot every 0.5 seconds
    image_compression_quality=75,     # JPEG quality (lower = smaller files)
)):
    record(...)
```

**Trade-offs:**
- ✅ **Pro**: Easy to implement (just config change)
- ✅ **Pro**: OpenAdapt handles everything
- ❌ **Con**: Large database files (screenshots stored as PNG BLOBs)
- ❌ **Con**: Recording performance impact
- ⚠️ **Recommendation**: Start with this for testing

### Phase 2: Load Screenshots in Processing

**Add screenshot loading to event loader:**

```python
# In backend/app/collectors/event_loader.py

def load_screenshots_from_db(db_path: str) -> list[dict]:
    """Load all screenshots from recording database."""
    screenshots = []
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT id, timestamp, png_data 
            FROM screenshot 
            WHERE png_data IS NOT NULL
            ORDER BY timestamp ASC
        """)
        
        for row in cursor.fetchall():
            screenshots.append({
                "id": row[0],
                "timestamp": row[1],
                "png_data": row[2],  # Raw PNG bytes
            })
        
        conn.close()
    except Exception as e:
        print(f"Error loading screenshots: {e}")
    
    return screenshots

# Update load_events_from_db to also return screenshots:
def load_events_from_db(db_path: str) -> tuple[list[dict], list[dict]]:
    """Load events and screenshots from DB."""
    events = _load_events(db_path)  # Existing code
    screenshots = load_screenshots_from_db(db_path)
    return events, screenshots
```

### Phase 3: Extract Text with OCR (Low Cost)

**Add OCR text extraction:**

```python
# New file: backend/app/processing/screenshot_analyzer.py

import pytesseract
from PIL import Image
import io

def extract_text_from_screenshot(png_data: bytes) -> str:
    """Extract text from screenshot using OCR."""
    try:
        image = Image.open(io.BytesIO(png_data))
        text = pytesseract.image_to_string(image)
        return text.strip()
    except Exception as e:
        print(f"OCR failed: {e}")
        return ""

def find_screenshot_at_timestamp(
    screenshots: list[dict], 
    timestamp: float, 
    tolerance: float = 1.0
) -> dict | None:
    """Find the screenshot closest to a given timestamp."""
    best = None
    best_diff = float('inf')
    
    for screenshot in screenshots:
        diff = abs(screenshot["timestamp"] - timestamp)
        if diff < tolerance and diff < best_diff:
            best = screenshot
            best_diff = diff
    
    return best

def annotate_steps_with_screenshots(
    steps: list[dict], 
    screenshots: list[dict]
) -> list[dict]:
    """Add OCR text context to each step."""
    for step in steps:
        screenshot = find_screenshot_at_timestamp(
            screenshots, 
            step["timestamp"]
        )
        
        if screenshot and screenshot["png_data"]:
            step["screenshot_text"] = extract_text_from_screenshot(
                screenshot["png_data"]
            )
        else:
            step["screenshot_text"] = ""
    
    return steps
```

**Integration in pipeline_ingestion.py:**

```python
# In ingest_session()

def ingest_session(session_id: str, db_path: str, events: list[dict], screenshots: list[dict]) -> list[Pipeline]:
    # ... existing code ...
    
    # Step 1: Annotate steps with screenshot context
    steps = annotate_steps(segment_events)
    steps = annotate_steps_with_screenshots(steps, screenshots)  # NEW
    
    # ... rest of code ...
```

**Update AI prompt to include OCR text:**

```python
# In backend/app/ai/pipeline_annotator.py

def annotate_subtask(subtask: PipelineSubtask) -> PipelineSubtask:
    steps_summary = []
    for s in subtask.steps[:20]:
        summary = f"[{s.action_type}] target='{s.target[:60]}'"
        if s.value:
            summary += f" value='{s.value[:40]}'"
        
        # NEW: Add screenshot context
        if hasattr(s, 'screenshot_text') and s.screenshot_text:
            # Only include first 100 chars of OCR text
            text_preview = s.screenshot_text[:100].replace('\n', ' ')
            summary += f" (visible: '{text_preview}...')"
        
        steps_summary.append(summary)
    
    # ... rest of prompt ...
```

**Result:**
```
AI prompt before:
  [type] target='text_field' value='jghkkkkkk'

AI prompt after:
  [type] target='text_field' value='jghkkkkkk' (visible: 'PCOS Recording System Test Task Description...')
```

### Phase 4: Vision AI Analysis (High Accuracy, Higher Cost)

**For critical actions, use GPT-4V or Gemini Vision:**

```python
# In backend/app/ai/vision_analyzer.py

from openai import OpenAI
import base64

def analyze_screenshot_with_vision(
    png_data: bytes,
    mouse_x: int,
    mouse_y: int,
    action_type: str
) -> dict:
    """
    Use GPT-4V to analyze what's happening in a screenshot.
    Only call this for important actions (clicks, form submissions).
    """
    # Convert PNG to base64
    image_b64 = base64.b64encode(png_data).decode('utf-8')
    
    client = OpenAI()  # Uses OpenAI API (not LM Studio)
    
    response = client.chat.completions.create(
        model="gpt-4-vision-preview",
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"""Analyze this desktop screenshot. 
                        The user just performed: {action_type}
                        At screen position: ({mouse_x}, {mouse_y})
                        
                        What UI element was interacted with?
                        What was the user trying to do?
                        
                        Respond in JSON:
                        {{
                            "element_type": "button/input/link/etc",
                            "element_text": "visible text on element",
                            "action_intent": "what user was doing",
                            "app_context": "which app/website"
                        }}"""
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{image_b64}"
                        }
                    }
                ]
            }
        ],
        max_tokens=300
    )
    
    return json.loads(response.choices[0].message.content)

def should_analyze_with_vision(step: dict) -> bool:
    """Decide if a step is worth the cost of vision analysis."""
    # Only analyze:
    # - Mouse clicks
    # - Form submissions
    # - First/last action of each subtask
    return step["action_type"] in ["click", "submit"]
```

**Selective usage to minimize cost:**

```python
# In annotate_subtask()

def annotate_subtask_enhanced(subtask: PipelineSubtask, screenshots: list[dict]):
    # 1. Add OCR text to ALL steps (cheap)
    for step in subtask.steps:
        screenshot = find_screenshot_at_timestamp(screenshots, step.timestamp)
        if screenshot:
            step.screenshot_text = extract_text_from_screenshot(screenshot["png_data"])
    
    # 2. Add vision analysis to CRITICAL steps only (expensive)
    critical_steps = [s for s in subtask.steps if should_analyze_with_vision(s)]
    
    for step in critical_steps[:3]:  # Max 3 vision calls per subtask
        screenshot = find_screenshot_at_timestamp(screenshots, step.timestamp)
        if screenshot and screenshot["png_data"]:
            step.vision_analysis = analyze_screenshot_with_vision(
                screenshot["png_data"],
                step.mouse_x,
                step.mouse_y,
                step.action_type
            )
    
    return subtask
```

---

## Recommended Implementation Path

### Quick Start (1-2 hours):

1. **Enable screenshot capture** in `record_worker.py`
   ```python
   capture_screenshots=True,
   screenshot_interval=1.0,  # One per second
   ```

2. **Record a new test session** with screenshots enabled

3. **Verify screenshots are saved**:
   ```bash
   sqlite3 session.db "SELECT COUNT(*), SUM(LENGTH(png_data))/1024/1024 as mb FROM screenshot WHERE png_data IS NOT NULL;"
   ```

4. **Test processing** with existing code (screenshots ignored for now)

### Medium Term (1-2 days):

5. **Add OCR text extraction**
   - Install: `pip install pytesseract pillow`
   - Implement `screenshot_analyzer.py`
   - Update `annotate_steps()` to include OCR text

6. **Update AI prompts** to use OCR context

7. **Test with new recording** and verify AI annotations improve

### Long Term (Optional, when needed):

8. **Add selective Vision AI** for complex UIs
9. **Implement screenshot compression** to reduce storage
10. **Add screenshot viewer** in frontend

---

## Storage Considerations

### Without Screenshots:
- session_1796891390: 45KB database
- 598 events only

### With Screenshots (1/sec, PNG):
- Estimated: ~500KB per screenshot
- 74 screenshots = ~37 MB
- **~800x larger database**

### Optimization Options:

1. **Reduce frequency**:
   ```python
   screenshot_interval=2.0  # One every 2 seconds
   # Saves 50% storage
   ```

2. **Use JPEG instead of PNG**:
   ```python
   image_compression_quality=50  # Lower quality, smaller size
   # Saves ~70% storage
   ```

3. **Store externally** (instead of in SQLite):
   ```python
   # Save to files instead of BLOB
   # ~/.openadapt/captures/session_X/screenshots/001.jpg
   ```

4. **Differential compression**:
   ```python
   # Only save changed regions between frames
   # OpenAdapt has png_diff_data field for this
   ```

---

## Testing Your Session

Your current session **cannot use screenshots** (they weren't captured). To test:

### Option 1: Process Current Session (No Screenshots)
```bash
# This will work but won't have screenshot context
# Just tests the basic pipeline
```

### Option 2: Record New Session with Screenshots
```bash
1. Enable screenshots in record_worker.py
2. Record a new 10-second session
3. Verify screenshots are captured
4. Process with OCR enhancement
```

---

## Next Action

**What do you want to do?**

A. **Process the current session** (session_1796891390) without screenshots to verify the basic pipeline works

B. **Enable screenshots** and record a new test session

C. **Implement OCR** text extraction from screenshots

D. **All of the above** (enable screenshots, record new session, then process it with OCR)

Let me know and I'll implement it! 🚀
