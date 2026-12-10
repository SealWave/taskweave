# PCOS Complete System Flow - Technical Documentation

## System Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                         PCOS Application                         │
├─────────────────────────────────────────────────────────────────┤
│  Frontend (Angular)         │         Backend (FastAPI)          │
│  - Electron UI              │         - Python API server        │
│  - User interactions        │         - Database management      │
│  - API calls                │         - OpenAdapt integration    │
└─────────────────────────────────────────────────────────────────┘
                                      │
                    ┌─────────────────┼─────────────────┐
                    │                 │                 │
              ┌─────▼──────┐   ┌─────▼──────┐   ┌─────▼──────┐
              │ OpenAdapt  │   │ LM Studio  │   │  SQLite    │
              │  (Capture) │   │  (AI/LLM)  │   │ (Storage)  │
              └────────────┘   └────────────┘   └────────────┘
```

---

## Phase 1: RECORDING / CAPTURE

### User Action:
1. User opens PCOS application
2. Clicks "New Recording" button
3. (Optional) Enters task description
4. Clicks "Start Recording"

### Frontend (Angular):
```typescript
// File: frontend/src/app/captures/captures.ts

recordingStart() {
  const taskDescription = this.taskDescriptionInput || "Recorded task";
  
  // Call backend API
  this.api.startRecording(taskDescription, this.useSudo)
    .subscribe({
      next: (response) => {
        this.isRecording = true;
        this.currentPid = response.pid;
        this.statusMessage = "Recording... perform your task";
      },
      error: (err) => {
        this.errorMessage = "Failed to start recording";
      }
    });
}
```

### Backend API Call:
```http
POST http://localhost:5555/api/recording/start
Content-Type: application/json

{
  "task_description": "Test keyboard input",
  "use_sudo": false
}
```

### Backend Handler:
```python
# File: backend/app/main.py

@app.post("/api/recording/start")
async def start_recording(request: Request):
    body = await request.json()
    task_description = body.get("task_description", "Recorded task")
    
    # Create session directory
    session_name = f"session_{int(time.time())}"
    capture_dir = Path.home() / ".openadapt" / "captures" / session_name
    capture_dir.mkdir(parents=True, exist_ok=True)
    
    # Launch recording worker process
    worker_script = "backend/app/record_worker.py"
    command = [sys.executable, worker_script, task_description, 
               str(capture_dir), status_path]
    
    proc = subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True
    )
    
    # Save state for stop command
    state = {
        "pid": proc.pid,
        "capture_dir": str(capture_dir),
        "task_description": task_description,
        "started_at": time.time()
    }
    state_path.write_text(json.dumps(state))
    
    return {
        "status": "recording",
        "pid": proc.pid,
        "capture_dir": str(capture_dir)
    }
```

### Recording Worker Process:
```python
# File: backend/app/record_worker.py

def run(task_description: str, capture_dir: str, status_path: str):
    """Main recording loop - runs in separate process."""
    
    # Import OpenAdapt
    from openadapt_capture.recorder import record
    
    # Set up termination events
    terminate_recording = multiprocessing.Event()
    terminate_processing = multiprocessing.Event()
    
    # Handle SIGTERM (from stop button)
    def _handle_signal(signum, frame):
        terminate_recording.set()
        terminate_processing.set()
    
    signal.signal(signal.SIGTERM, _handle_signal)
    
    # Start recording
    _write_status("recording", started_at=time.time())
    
    record(
        task_description=task_description,
        capture_dir=capture_dir,
        terminate_processing=terminate_processing,
        terminate_recording=terminate_recording
    )
    
    _write_status("done", capture_dir=capture_dir)
```

### OpenAdapt Recording (External Library):
```python
# In .venv/lib/python3.14/site-packages/openadapt_capture/recorder.py

def record(task_description, capture_dir, terminate_recording, terminate_processing):
    """OpenAdapt's core recording function."""
    
    # 1. Create SQLite database
    db_path = Path(capture_dir) / "recording.db"
    conn = sqlite3.connect(db_path)
    
    # 2. Initialize schema
    create_tables(conn)
    
    # 3. Insert recording metadata
    conn.execute("""
        INSERT INTO recording (task_description, monitor_width, monitor_height, ...)
        VALUES (?, ?, ?, ...)
    """, (task_description, 1920, 1080, ...))
    
    # 4. Start input listeners (pynput on X11)
    from pynput import mouse, keyboard
    
    def on_move(x, y):
        conn.execute("""
            INSERT INTO action_event (timestamp, name, mouse_x, mouse_y)
            VALUES (?, 'move', ?, ?)
        """, (time.time(), x, y))
        conn.commit()
    
    def on_click(x, y, button, pressed):
        action = 'press' if pressed else 'release'
        conn.execute("""
            INSERT INTO action_event (timestamp, name, mouse_x, mouse_y, mouse_button)
            VALUES (?, ?, ?, ?, ?)
        """, (time.time(), action, x, y, str(button)))
        conn.commit()
    
    def on_press(key):
        key_char = key.char if hasattr(key, 'char') else None
        key_name = str(key)
        conn.execute("""
            INSERT INTO action_event (timestamp, name, key_char, key_name)
            VALUES (?, 'press', ?, ?)
        """, (time.time(), key_char, key_name))
        conn.commit()
    
    # 5. Start listeners
    mouse_listener = mouse.Listener(on_move=on_move, on_click=on_click)
    keyboard_listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    
    mouse_listener.start()
    keyboard_listener.start()
    
    # 6. Capture screenshots (if enabled)
    if config.capture_screenshots:
        screenshot_thread = threading.Thread(target=screenshot_loop, args=(conn,))
        screenshot_thread.start()
    
    # 7. Wait for termination signal
    terminate_recording.wait()
    
    # 8. Stop listeners
    mouse_listener.stop()
    keyboard_listener.stop()
    
    # 9. Close database
    conn.close()
```

### Result:
```
~/.openadapt/captures/session_1796891390/
├── recording.db          ← Contains all events
└── (status file)         ← JSON status updates
```

### Database Contents:
```sql
-- recording.db structure:

recording table:
  id | task_description | monitor_width | monitor_height | created_at

action_event table:
  id | timestamp | name | key_char | key_name | mouse_x | mouse_y | mouse_button

window_event table:
  id | timestamp | title | left | top | width | height

screenshot table:
  id | timestamp | png_data
```

---

## Phase 2: PROCESSING / AI ANNOTATION

### User Action:
1. User stops recording (clicks "Stop")
2. Session appears in UI with "unprocessed" status
3. User clicks "Process & build" button

### Frontend Call:
```typescript
// File: frontend/src/app/captures/captures.ts

processCapture(sessionId: string) {
  this.processing = true;
  
  // Trigger backend processing
  this.http.post('/api/pipelines/process', {})
    .subscribe({
      next: (response) => {
        this.processing = false;
        // Show success, reload pipeline list
      },
      error: (err) => {
        this.errorMessage = "Processing failed: " + err.message;
      }
    });
}
```

### Backend Processing Entry Point:
```python
# File: backend/app/main.py

@app.post("/api/pipelines/process")
def trigger_pipeline_processing():
    pipelines = process_all_unprocessed_sessions()
    return {
        "status": "success",
        "pipelines_created": len(pipelines),
        "pipeline_ids": [p.id for p in pipelines]
    }
```

### Step 1: Find Unprocessed Sessions:
```python
# File: backend/app/processing/pipeline_ingestion.py

def process_all_unprocessed_sessions():
    # 1. Find all recording.db files
    db_paths = get_all_openadapt_dbs()
    # Returns: [
    #   "~/.openadapt/captures/session_1796891390/recording.db",
    #   ...
    # ]
    
    # 2. Check which are already processed
    processed = get_processed_session_ids()
    # Returns: set(['session_1234', ...])
    
    # 3. Filter to unprocessed only
    all_pipelines = []
    for db_path in db_paths:
        session_id = _session_id_from_path(db_path)
        
        if session_id in processed:
            continue  # Skip already processed
        
        if is_recording_session(session_id):
            continue  # Skip active recordings
        
        # Process this session
        events = load_events_from_db(db_path)
        pipelines = ingest_session(session_id, db_path, events)
        all_pipelines.extend(pipelines)
        
        # Mark as processed
        mark_session_processed(session_id, db_path, pipelines[0].id)
    
    return all_pipelines
```

### Step 2: Load Events from Database:
```python
# File: backend/app/collectors/event_loader.py

def load_events_from_db(db_path: str) -> list[dict]:
    conn = sqlite3.connect(db_path)
    
    # Read recording metadata
    recording_task = conn.execute(
        "SELECT task_description FROM recording LIMIT 1"
    ).fetchone()[0]
    
    # Read all events with window context
    cursor.execute("""
        SELECT 
            ae.timestamp,
            ae.name AS action_name,
            ae.key_char,
            ae.key_name,
            ae.mouse_x,
            ae.mouse_y,
            ae.mouse_button,
            we.title AS window_title
        FROM action_event ae
        LEFT JOIN window_event we ON ae.window_event_id = we.id
        ORDER BY ae.timestamp ASC
    """)
    
    events = []
    for row in cursor.fetchall():
        events.append({
            "timestamp": row[0],
            "action_name": row[1],
            "key_char": row[2],
            "key_name": row[3],
            "mouse_x": row[4],
            "mouse_y": row[5],
            "mouse_button": row[6],
            "window_title": row[7] or "Unknown Window",
            "recording_task_description": recording_task
        })
    
    conn.close()
    return events
```

### Step 3: Annotate Steps:
```python
# File: backend/app/processing/step_annotator.py

def annotate_steps(events: list[dict]) -> list[PipelineStep]:
    """Convert raw events into meaningful steps."""
    steps = []
    
    # Group consecutive key presses into typing
    i = 0
    while i < len(events):
        event = events[i]
        
        if event["action_name"] == "press" and event["key_char"]:
            # Collect consecutive key presses
            typed_chars = []
            start_time = event["timestamp"]
            
            while (i < len(events) and 
                   events[i]["action_name"] == "press" and 
                   events[i]["key_char"]):
                typed_chars.append(events[i]["key_char"])
                i += 1
            
            # Create typing step
            steps.append(PipelineStep(
                id=f"step_{len(steps)}",
                action_type="type",
                target="text_field",
                value="".join(typed_chars),
                timestamp=start_time
            ))
        
        elif event["action_name"] in ("press", "release") and event["mouse_button"]:
            # Mouse click
            steps.append(PipelineStep(
                id=f"step_{len(steps)}",
                action_type="click",
                target=f"button_at_{event['mouse_x']}_{event['mouse_y']}",
                mouse_x=event["mouse_x"],
                mouse_y=event["mouse_y"],
                timestamp=event["timestamp"]
            ))
            i += 1
        
        else:
            i += 1
    
    return steps
```

### Step 4: Group into Subtasks:
```python
# File: backend/app/processing/subtask_grouper.py

def group_into_subtasks(steps: list[PipelineStep]) -> list[PipelineSubtask]:
    """Group related steps into logical subtasks."""
    subtasks = []
    current_steps = []
    
    for i, step in enumerate(steps):
        current_steps.append(step)
        
        # Split on:
        # - Time gaps > 2 seconds
        # - Action type changes
        # - Window changes
        
        should_split = False
        if i + 1 < len(steps):
            next_step = steps[i + 1]
            time_gap = next_step.timestamp - step.timestamp
            
            if time_gap > 2.0:  # 2 second idle gap
                should_split = True
        else:
            should_split = True  # Last step
        
        if should_split and current_steps:
            subtasks.append(PipelineSubtask(
                id=f"subtask_{len(subtasks)}",
                steps=current_steps.copy(),
                name="",  # Will be filled by AI
                description=""  # Will be filled by AI
            ))
            current_steps = []
    
    return subtasks
```

### Step 5: AI Annotation - Subtasks:
```python
# File: backend/app/ai/pipeline_annotator.py

def annotate_subtask(subtask: PipelineSubtask) -> PipelineSubtask:
    """Ask LLM to describe this subtask."""
    
    # Build prompt from steps
    steps_summary = []
    for step in subtask.steps[:20]:
        summary = f"[{step.action_type}] target='{step.target}'"
        if step.value:
            summary += f" value='{step.value}'"
        steps_summary.append(summary)
    
    # Create LLM prompt
    system_prompt = """
    You are the Pipeline Segmentation Engine for PCOS.
    Analyze user desktop actions and describe the subtask.
    Output valid JSON only.
    """
    
    user_prompt = f"""
    Sequence of user actions:
    {chr(10).join(steps_summary)}
    
    Output JSON:
    {{
      "name": "<5 words max>",
      "description": "<what user was doing, 1-2 sentences>",
      "is_deterministic": <bool>,
      "requires_llm": <bool>,
      "requires_web_agent": <bool>
    }}
    """
    
    # Call LM Studio
    client = get_client()  # OpenAI client pointing to localhost:1234
    model = get_lm_model()  # "llm/lfm2.5-1.2b-instruct"
    
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.1,
        response_format={"type": "json_object"}
    )
    
    result = json.loads(response.choices[0].message.content)
    
    # Update subtask with AI response
    subtask.name = result["name"]
    subtask.description = result["description"]
    subtask.is_deterministic = result["is_deterministic"]
    subtask.requires_llm = result["requires_llm"]
    subtask.requires_web_agent = result["requires_web_agent"]
    
    return subtask
```

### Step 6: AI Annotation - Main Pipeline:
```python
def annotate_pipeline(pipeline: Pipeline) -> Pipeline:
    """Infer overall task intent from subtasks."""
    
    # Build subtask summary
    subtask_summary = "\n".join(
        f"- {st.name}: {st.description}"
        for st in pipeline.subtasks
    )
    
    # Create LLM prompt
    system_prompt = """
    You are the Intent Inference Engine for PCOS.
    Identify the overall task from recorded subtasks.
    Output valid JSON only.
    """
    
    user_prompt = f"""
    Subtasks observed in this session:
    {subtask_summary}
    
    Output JSON:
    {{
      "main_task": "<overall task, 10 words max>",
      "main_intent": "<what user was accomplishing, 2-3 sentences>",
      "confidence": <0.0 to 1.0>
    }}
    """
    
    # Call LM Studio
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.1,
        response_format={"type": "json_object"}
    )
    
    result = json.loads(response.choices[0].message.content)
    
    # Update pipeline with AI response
    pipeline.main_task = result["main_task"]
    pipeline.main_intent = result["main_intent"]
    pipeline.confidence = result["confidence"]
    pipeline.status = "inferred"
    
    return pipeline
```

### Step 7: Save Pipeline:
```python
# File: backend/app/db/pipeline_store.py

def save_pipeline(pipeline: Pipeline):
    conn = get_connection()
    
    # Serialize pipeline to JSON
    pipeline_json = json.dumps({
        "id": pipeline.id,
        "session_id": pipeline.session_id,
        "main_task": pipeline.main_task,
        "main_intent": pipeline.main_intent,
        "confidence": pipeline.confidence,
        "status": pipeline.status,
        "subtasks": [
            {
                "id": st.id,
                "name": st.name,
                "description": st.description,
                "is_deterministic": st.is_deterministic,
                "requires_llm": st.requires_llm,
                "requires_web_agent": st.requires_web_agent,
                "steps": [
                    {
                        "id": step.id,
                        "action_type": step.action_type,
                        "target": step.target,
                        "value": step.value,
                        "timestamp": step.timestamp
                    }
                    for step in st.steps
                ]
            }
            for st in pipeline.subtasks
        ],
        "raw_event_count": pipeline.raw_event_count,
        "duration_s": pipeline.duration_s,
        "created_at": pipeline.created_at
    })
    
    # Insert into database
    conn.execute("""
        INSERT INTO pipelines (id, name, data, created_at)
        VALUES (?, ?, ?, ?)
    """, (
        pipeline.id,
        pipeline.main_task,
        pipeline_json,
        pipeline.created_at
    ))
    
    conn.commit()
    conn.close()

def mark_session_processed(session_id: str, db_path: str, pipeline_id: str):
    conn = get_connection()
    
    conn.execute("""
        INSERT INTO processed_sessions (session_id, db_path, pipeline_id, processed_at)
        VALUES (?, ?, ?, ?)
    """, (
        session_id,
        db_path,
        pipeline_id,
        datetime.now().isoformat()
    ))
    
    conn.commit()
    conn.close()
```

---

## Phase 3: AUTOMATION / BOT BUILDING

### User Action:
1. User views processed pipeline
2. Clicks "Build Bot" button
3. Enters bot configuration

### Bot Builder Process:
```python
# File: backend/app/agents/bot_builder.py

def build_bot_from_pipeline(pipeline: Pipeline, bot_config: dict):
    """Generate executable bot from pipeline."""
    
    bot_code = []
    
    # Generate imports
    bot_code.append("from pynput.keyboard import Key, Controller as KeyboardController")
    bot_code.append("from pynput.mouse import Button, Controller as MouseController")
    bot_code.append("import time")
    bot_code.append("")
    
    # Generate bot class
    bot_code.append(f"class {bot_config['name']}Bot:")
    bot_code.append("    def __init__(self):")
    bot_code.append("        self.keyboard = KeyboardController()")
    bot_code.append("        self.mouse = MouseController()")
    bot_code.append("")
    
    # Generate run method
    bot_code.append("    def run(self, inputs: dict):")
    bot_code.append("        \"\"\"Execute the recorded workflow.\"\"\"")
    
    # Generate code for each subtask
    for subtask in pipeline.subtasks:
        bot_code.append(f"        # {subtask.name}")
        
        for step in subtask.steps:
            if step.action_type == "type":
                bot_code.append(f"        self.keyboard.type('{step.value}')")
                bot_code.append("        time.sleep(0.1)")
            
            elif step.action_type == "click":
                bot_code.append(f"        self.mouse.position = ({step.mouse_x}, {step.mouse_y})")
                bot_code.append("        self.mouse.click(Button.left)")
                bot_code.append("        time.sleep(0.2)")
            
            elif step.action_type == "key_press":
                bot_code.append(f"        self.keyboard.press(Key.{step.key_name})")
                bot_code.append(f"        self.keyboard.release(Key.{step.key_name})")
                bot_code.append("        time.sleep(0.1)")
        
        bot_code.append("")
    
    return "\n".join(bot_code)
```

---

## Data Flow Summary

```
1. USER RECORDS
   ↓
2. OpenAdapt captures events → SQLite
   ↓
3. User clicks "Process"
   ↓
4. Backend loads events from SQLite
   ↓
5. Groups events into steps
   ↓
6. Groups steps into subtasks
   ↓
7. Sends each subtask to LM Studio
   ↓
8. LM Studio returns subtask description
   ↓
9. Sends all subtasks to LM Studio
   ↓
10. LM Studio returns main task intent
   ↓
11. Saves pipeline to database
   ↓
12. User views pipeline
   ↓
13. User clicks "Build Bot"
   ↓
14. Bot code generated from pipeline
   ↓
15. Bot can replay the recorded actions
```

---

## File Locations

### Recording Data:
- `~/.openadapt/captures/session_*/recording.db` - Event database
- `~/.pcos/recording_state.json` - Active recording state

### PCOS Data:
- `~/.pcos/pcos.db` - Main PCOS database
  - `pipelines` table - Processed pipelines
  - `processed_sessions` table - Which sessions are processed
  - `automation_plans` table - Generated bots
  - `agent_runs` table - Bot execution history

### Code:
- `backend/app/main.py` - FastAPI endpoints
- `backend/app/record_worker.py` - Recording worker
- `backend/app/processing/pipeline_ingestion.py` - Main processing
- `backend/app/ai/pipeline_annotator.py` - LLM calls
- `frontend/src/app/captures/` - Recording UI
- `frontend/src/app/pipelines/` - Pipeline view UI

---

This is the COMPLETE technical flow of PCOS! 🚀
