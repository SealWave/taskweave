# PCOS Processing Pipeline - Complete Explanation

## Overview

PCOS captures user desktop actions (recordings/sessions) and processes them using AI to understand what tasks were performed. This creates "pipelines" that can be automated later.

## The Big Picture Flow

```
1. CAPTURE (Record Session)
   ↓
2. PROCESS (AI Annotation)
   ↓
3. BUILD (Create Automation)
```

---

## 1. CAPTURE PHASE

### What Happens:
- User clicks "Record" in PCOS
- OpenAdapt library records ALL desktop input:
  - **Mouse movements** (x, y coordinates)
  - **Mouse clicks** (left, right, middle button)
  - **Keyboard events** (key presses, typed text)
  - **Window information** (which app/window was active)
  - **Screenshots** (periodic screenshots during recording)
  
### Where Data Is Stored:
```
~/.openadapt/captures/session_<timestamp>/
├── recording.db          ← SQLite database with all events
├── screenshots/          ← Periodic screenshots (if enabled)
│   ├── screenshot_001.png
│   ├── screenshot_002.png
│   └── ...
└── videos/ (optional)
```

### Database Schema (recording.db):
```sql
-- Main recording metadata
CREATE TABLE recording (
    id INTEGER PRIMARY KEY,
    task_description TEXT,      -- What user said they're doing
    monitor_width INTEGER,
    monitor_height INTEGER,
    pixel_ratio REAL,
    platform TEXT,
    created_at TIMESTAMP
);

-- Individual input events
CREATE TABLE action_event (
    id INTEGER PRIMARY KEY,
    timestamp REAL,              -- Unix timestamp
    name TEXT,                   -- 'press', 'release', 'move', etc.
    key_char TEXT,               -- Character typed (e.g., 'a')
    key_name TEXT,               -- Key name (e.g., 'Key.space')
    mouse_x INTEGER,             -- Mouse X position
    mouse_y INTEGER,             -- Mouse Y position
    mouse_button TEXT,           -- 'left', 'right', 'middle'
    window_event_id INTEGER      -- Link to window info
);

-- Window context for each event
CREATE TABLE window_event (
    id INTEGER PRIMARY KEY,
    timestamp REAL,
    title TEXT,                  -- Window title bar text
    left INTEGER,                -- Window position/size
    top INTEGER,
    width INTEGER,
    height INTEGER
);

-- Screenshots taken during recording
CREATE TABLE screenshot (
    id INTEGER PRIMARY KEY,
    timestamp REAL,
    png_data BLOB               -- Raw PNG image data
);
```

### Your Session (session_1796891390):
- **598 events recorded** ✓
- Timestamp: 12/10/2026, 1:29:53 PM
- Status: **unprocessed** (waiting for AI annotation)

---

## 2. PROCESS PHASE (AI Annotation)

This is where **LM Studio AI** (or Gemini) analyzes the recorded events to understand what you did.

### Processing Steps:

#### Step 1: **Load Events**
```python
# File: backend/app/collectors/event_loader.py
def load_events_from_db(db_path: str) -> list[dict]:
    # Reads all events from recording.db
    # Returns normalized event list with:
    # - timestamp
    # - action_name (press/release/move)
    # - key_char, key_name
    # - mouse_x, mouse_y
    # - window_title
    # - mouse_button
```

Example events loaded:
```json
[
  {
    "timestamp": 1796891393.5,
    "action_name": "press",
    "key_char": "j",
    "mouse_x": 450,
    "mouse_y": 300,
    "window_title": "PCOS - Recording"
  },
  {
    "timestamp": 1796891393.6,
    "action_name": "release",
    "key_char": "j"
  },
  // ... 596 more events
]
```

#### Step 2: **Annotate Steps**
```python
# File: backend/app/processing/step_annotator.py
def annotate_steps(events: list[dict]) -> list[PipelineStep]:
    # Groups raw events into meaningful "steps"
    # e.g., key_press + key_release = "typed character"
    # e.g., mouse_move + mousedown + mouseup = "clicked button"
```

Converts raw events into steps:
```json
[
  {
    "action_type": "type",
    "target": "text_field",
    "value": "jghkkkkkk",
    "timestamp": 1796891393.5
  },
  {
    "action_type": "click",
    "target": "backspace_key",
    "timestamp": 1796891395.2
  }
]
```

#### Step 3: **Group into Subtasks**
```python
# File: backend/app/processing/subtask_grouper.py
def group_into_subtasks(steps: list[PipelineStep]) -> list[PipelineSubtask]:
    # Groups related steps into logical subtasks
    # Based on:
    # - Time gaps between actions
    # - Window/app changes
    # - Action patterns
```

Groups steps into subtasks:
```json
[
  {
    "id": "subtask_1",
    "steps": [
      {"action_type": "type", "value": "jghkkkkkk"},
      {"action_type": "click", "target": "backspace_key"}
    ]
  }
]
```

#### Step 4: **AI Annotation - Subtasks**
```python
# File: backend/app/ai/pipeline_annotator.py
def annotate_subtask(subtask: PipelineSubtask) -> PipelineSubtask:
    # 🤖 LLM CALL #1 (for each subtask)
    # Sends steps to LM Studio/Gemini
    # AI analyzes and returns:
    # - name: Short name for this subtask
    # - description: What user was doing
    # - is_deterministic: Same inputs = same outputs?
    # - requires_llm: Need AI during replay?
    # - requires_web_agent: Web navigation involved?
```

**What the AI sees** (sent to LM Studio):
```
System Prompt:
You are the Pipeline Segmentation Engine for PCOS.
Analyze user desktop actions and describe the subtask.

User Prompt:
Sequence of user actions:
[type] target='text_field' value='jghkkkkkk'
[click] target='backspace_key'

Output JSON:
{
  "name": "<5 words max>",
  "description": "<what user was doing, 1-2 sentences>",
  "is_deterministic": <bool>,
  "requires_llm": <bool>,
  "requires_web_agent": <bool>
}
```

**What the AI returns**:
```json
{
  "name": "Test keyboard input",
  "description": "User typed random characters then deleted them using backspace, likely testing the recording system.",
  "is_deterministic": true,
  "requires_llm": false,
  "requires_web_agent": false
}
```

#### Step 5: **AI Annotation - Main Pipeline**
```python
def annotate_pipeline(pipeline: Pipeline) -> Pipeline:
    # 🤖 LLM CALL #2 (for the whole session)
    # Looks at ALL subtasks together
    # AI infers overall intent
```

**What the AI sees**:
```
System Prompt:
You are the Intent Inference Engine for PCOS.
Identify the overall task from recorded subtasks.

User Prompt:
Subtasks observed:
- Test keyboard input: User typed random characters then deleted them

Output JSON:
{
  "main_task": "<overall task, 10 words max>",
  "main_intent": "<what user was accomplishing, 2-3 sentences>",
  "confidence": <0.0 to 1.0>
}
```

**What the AI returns**:
```json
{
  "main_task": "Test recording system functionality",
  "main_intent": "User performed a simple keyboard test to verify that the PCOS recording system correctly captures input events and can be processed into a pipeline.",
  "confidence": 0.95
}
```

#### Step 6: **Save Pipeline**
```python
# File: backend/app/db/pipeline_store.py
def save_pipeline(pipeline: Pipeline):
    # Saves the annotated pipeline to database
    # Marks session as "processed"
```

Final pipeline stored:
```json
{
  "id": "pipeline_uuid",
  "session_id": "session_1796891390",
  "main_task": "Test recording system functionality",
  "main_intent": "User performed keyboard test...",
  "confidence": 0.95,
  "status": "ready",
  "subtasks": [
    {
      "id": "subtask_1",
      "name": "Test keyboard input",
      "description": "...",
      "steps": [...]
    }
  ],
  "raw_event_count": 598,
  "duration_s": 15.3
}
```

---

## 3. Screenshots in the Pipeline

### Current Implementation:
**Screenshots are captured BUT not currently used in AI annotation** ❗

### Where Screenshots Are Stored:
```python
# In recording.db
CREATE TABLE screenshot (
    id INTEGER PRIMARY KEY,
    timestamp REAL,
    png_data BLOB   -- Full PNG stored in database
);
```

### How They COULD Be Used:

1. **OCR (Text Recognition)**:
   - Extract text from screenshots
   - See what user was reading/typing
   - Understand context better

2. **Vision Models (GPT-4V, Gemini Vision)**:
   - Send screenshots to multimodal AI
   - AI can "see" what user saw
   - Understand UI elements clicked
   - Identify apps/websites

3. **Element Detection**:
   - Detect UI elements (buttons, fields)
   - Map mouse clicks to actual UI components
   - Build more accurate automation

### Why Not Currently Used:
- **Token/cost constraints**: Sending images to AI is expensive
- **Privacy concerns**: Screenshots may contain sensitive data
- **Performance**: Processing images takes time
- **Current approach works**: Mouse coordinates + window info is sufficient for basic automation

### Best Practice for Implementation:

**Option 1: Vision AI Analysis (Best for complex UIs)**
```python
def annotate_subtask_with_vision(subtask, screenshots):
    # For each step, find nearest screenshot
    for step in subtask.steps:
        screenshot = get_screenshot_at(step.timestamp)
        
        # Send to GPT-4V or Gemini Vision
        response = vision_ai.analyze(
            image=screenshot,
            mouse_position=(step.mouse_x, step.mouse_y),
            prompt="What UI element is at this position? What action is being performed?"
        )
        
        step.visual_context = response
```

**Option 2: OCR + Text Analysis (Good for text-heavy tasks)**
```python
def extract_text_from_screenshots(screenshots):
    # Use Tesseract OCR
    for screenshot in screenshots:
        text = pytesseract.image_to_string(screenshot.png_data)
        screenshot.extracted_text = text
```

**Option 3: Hybrid (Recommended)**
```python
def annotate_with_screenshots(pipeline):
    # 1. Extract text from all screenshots (fast, cheap)
    text_context = extract_all_text(pipeline.screenshots)
    
    # 2. Only send screenshots to Vision AI for:
    #    - Mouse clicks (to identify buttons/links)
    #    - Unclear actions
    #    - First/last screenshot of each subtask
    
    critical_screenshots = select_critical_screenshots(pipeline)
    vision_analysis = analyze_with_vision_ai(critical_screenshots)
    
    # 3. Merge text + vision context into annotation
    return merge_context(text_context, vision_analysis)
```

---

## Configuration

### LM Studio Settings:
```python
# File: backend/app/ai/llm_client.py

def get_client():
    # Reads from environment or config
    base_url = "http://127.0.0.1:1234/v1"  # LM Studio endpoint
    api_key = "not-needed"  # LM Studio doesn't need key
    return OpenAI(base_url=base_url, api_key=api_key)

def get_lm_model():
    # Model loaded in LM Studio
    return "llm/lfm2.5-1.2b-instruct"  # Your current model
```

### Processing Trigger:
```python
# File: backend/app/main.py
@app.post("/api/processing/process-all")
async def process_all_sessions():
    # Called when user clicks "Process & build" button
    pipelines = process_all_unprocessed_sessions()
    return {"pipelines": [p.to_dict() for p in pipelines]}
```

---

## To Process Your Session

### Current Status:
✓ Session captured: **session_1796891390** (598 events)  
✓ LM Studio running: **http://127.0.0.1:1234**  
✓ Model loaded: **llm/lfm2.5-1.2b-instruct**  
❌ Not yet processed

### What Will Happen When You Click "Process & build":

1. **Backend loads 598 events** from your session
2. **Groups them into steps** (e.g., "typed j", "typed g", etc.)
3. **Groups steps into subtasks** (e.g., "typed text then deleted")
4. **Sends subtask to LM Studio AI**:
   - Request: "Analyze this sequence: [type] jghkkkkkk, [backspace]..."
   - Response: AI describes what you were doing
5. **Sends all subtasks to AI**:
   - Request: "What was the overall task?"
   - Response: AI infers your intent
6. **Saves pipeline** to database
7. **Shows result** in UI with:
   - Main task name
   - Confidence score
   - List of subtasks
   - Option to build automation

### Expected Result for Your Session:
```
Main Task: "Test keyboard input recording"
Confidence: 0.90
Subtasks:
  1. Type test characters - User typed "jghkkkkkk" into a field
  2. Delete test input - User pressed backspace to clear the text
```

---

## Troubleshooting

### "LM Studio annotation request failed"
- Check LM Studio is running: http://127.0.0.1:1234
- Check model is loaded in LM Studio
- Check firewall not blocking localhost:1234

### "No events captured"
- Ensure recording worked (check ~/.openadapt/captures/)
- Verify session has recording.db with data
- Check recording was stopped properly

### "Processing takes too long"
- Large number of events = more AI calls
- Each subtask = one LLM call
- Plus one final LLM call for main task
- Consider using faster/smaller model for testing

---

## Next Steps

1. **Click "Process & build"** on session_1796891390
2. **Wait for AI annotation** (should take 10-30 seconds)
3. **Review the pipeline** that was created
4. **Then you can**:
   - View the annotated steps
   - Build an automation bot
   - Re-run the task automatically

---

## Adding Screenshot Analysis (Future Enhancement)

### Minimal Implementation:
```python
# In pipeline_annotator.py

def annotate_subtask_with_screenshots(subtask, session_screenshots):
    # 1. Get screenshots near this subtask's actions
    relevant_screenshots = []
    for step in subtask.steps:
        screenshot = find_screenshot_near_timestamp(
            session_screenshots,
            step.timestamp,
            tolerance=1.0  # Within 1 second
        )
        if screenshot:
            relevant_screenshots.append(screenshot)
    
    # 2. Add visual context to AI prompt
    if relevant_screenshots:
        # Option A: OCR text extraction
        extracted_text = "\n".join(
            extract_text(ss) for ss in relevant_screenshots
        )
        
        # Option B: Vision AI (GPT-4V/Gemini)
        # vision_analysis = analyze_screenshots(relevant_screenshots)
        
        # 3. Include in prompt to LLM
        enhanced_prompt = f"""
        Steps: {format_steps(subtask.steps)}
        
        Visible text in screenshots:
        {extracted_text}
        
        Describe what the user was doing...
        """
```

This would make AI annotations much more accurate by seeing what was on screen!
