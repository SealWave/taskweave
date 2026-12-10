# Advanced LLM Optimization for PCOS

## Your Concerns Addressed

### 1. ✅ LLM Without Screenshot Support
### 2. ✅ Time Management for Slow LLMs
### 3. ✅ Smart Screenshot Selection (Only Major Events)
### 4. ✅ Context Limit Handling (Chunking Large Sessions)

---

## Current Implementation Status

### ✅ Already Implemented:

1. **Configurable Timeout**: 300 seconds (5 minutes) in `llm_client.py`
2. **Context Length Tracking**: Can be configured per model
3. **Event Segmentation**: Sessions split by 300-second idle gaps
4. **Step Limiting**: Only first 20 steps sent to LLM per subtask
5. **Provider Flexibility**: Supports LM Studio, Gemini, OpenAI, DeepSeek, Ollama

### ❌ Not Yet Implemented:

1. **Vision model detection** (text-only vs multimodal)
2. **Dynamic timeout based on model speed**
3. **Smart screenshot selection** (only on major events)
4. **Context-aware chunking** (split based on model's max tokens)
5. **Retry logic with exponential backoff**

---

## Solution 1: Vision Model Detection & Fallback

### Problem:
- Not all LLMs support vision (screenshots)
- Sending images to text-only models causes errors

### Solution:
```python
# File: backend/app/ai/model_capabilities.py

"""Model capability detection and configuration."""

KNOWN_VISION_MODELS = {
    # OpenAI
    "gpt-4-vision-preview", "gpt-4o", "gpt-4o-mini", "gpt-4-turbo",
    # Gemini
    "gemini-1.5-pro", "gemini-1.5-flash", "gemini-pro-vision",
    # Other
    "claude-3-opus", "claude-3-sonnet", "claude-3-haiku",
    "llava", "bakllava", "llava-llama3",
}

def model_supports_vision(model_name: str) -> bool:
    """Check if model supports multimodal (image) inputs."""
    model_lower = model_name.lower()
    
    # Exact match
    if model_lower in [m.lower() for m in KNOWN_VISION_MODELS]:
        return True
    
    # Pattern matching
    vision_patterns = ["vision", "llava", "multimodal", "4o", "gemini-1.5"]
    return any(pattern in model_lower for pattern in vision_patterns)


def get_model_capabilities(model_name: str) -> dict:
    """Get full capability profile for a model."""
    return {
        "supports_vision": model_supports_vision(model_name),
        "supports_json": True,  # Most modern models support this
        "supports_function_calling": "gpt" in model_name.lower() or "gemini" in model_name.lower(),
        "max_context_length": estimate_context_length(model_name),
    }


def estimate_context_length(model_name: str) -> int:
    """Estimate context window size from model name."""
    # Try to read from config first
    from app.ai.llm_client import get_lm_context_length
    configured = get_lm_context_length()
    if configured:
        return configured
    
    # Estimate from model name
    model_lower = model_name.lower()
    
    if "gpt-4" in model_lower:
        return 128000  # GPT-4 Turbo
    elif "gpt-3.5" in model_lower:
        return 16000
    elif "gemini-1.5-pro" in model_lower:
        return 1000000  # 1M context
    elif "gemini-1.5-flash" in model_lower:
        return 1000000
    elif "claude-3" in model_lower:
        return 200000
    elif "llama" in model_lower:
        if "70b" in model_lower:
            return 32000
        elif "13b" in model_lower:
            return 8000
        else:
            return 4096
    elif "mistral" in model_lower:
        return 32000
    
    # Default conservative estimate
    return 4096
```

### Integration:
```python
# File: backend/app/ai/pipeline_annotator.py

def annotate_subtask_with_screenshots(
    subtask: PipelineSubtask,
    screenshots: list[dict],
    model_name: str
) -> PipelineSubtask:
    """Annotate subtask with optional screenshot context."""
    
    from app.ai.model_capabilities import model_supports_vision
    
    # Check if model can handle images
    use_screenshots = screenshots and model_supports_vision(model_name)
    
    if use_screenshots:
        # Send multimodal prompt with images
        return _annotate_with_vision(subtask, screenshots)
    else:
        # Fallback: Use OCR text extraction
        ocr_text = extract_text_from_screenshots(screenshots)
        return _annotate_with_text_only(subtask, ocr_text)
```

---

## Solution 2: Dynamic Timeout & Performance Tracking

### Problem:
- Some models are slow (1-2 min response time)
- Some models are fast (1-2 sec response time)
- Fixed 300s timeout is wasteful or insufficient

### Solution:
```python
# File: backend/app/ai/performance_tracker.py

"""Track model performance and adjust timeouts dynamically."""
import time
import json
from pathlib import Path
from collections import defaultdict

_PERF_FILE = Path.home() / ".pcos" / "model_performance.json"

class ModelPerformanceTracker:
    def __init__(self):
        self.stats = self._load_stats()
    
    def _load_stats(self) -> dict:
        """Load historical performance data."""
        if _PERF_FILE.exists():
            try:
                return json.loads(_PERF_FILE.read_text())
            except:
                pass
        return {}
    
    def _save_stats(self):
        """Persist performance data."""
        _PERF_FILE.parent.mkdir(parents=True, exist_ok=True)
        _PERF_FILE.write_text(json.dumps(self.stats, indent=2))
    
    def record_call(self, model: str, duration_seconds: float, success: bool):
        """Record a model call's performance."""
        if model not in self.stats:
            self.stats[model] = {
                "total_calls": 0,
                "successful_calls": 0,
                "total_duration": 0.0,
                "max_duration": 0.0,
                "avg_duration": 0.0,
            }
        
        stats = self.stats[model]
        stats["total_calls"] += 1
        if success:
            stats["successful_calls"] += 1
            stats["total_duration"] += duration_seconds
            stats["max_duration"] = max(stats["max_duration"], duration_seconds)
            stats["avg_duration"] = stats["total_duration"] / stats["successful_calls"]
        
        self._save_stats()
    
    def get_recommended_timeout(self, model: str) -> float:
        """Calculate appropriate timeout for this model."""
        if model not in self.stats:
            return 300.0  # Default 5 minutes
        
        stats = self.stats[model]
        if stats["successful_calls"] < 3:
            return 300.0  # Need more data
        
        # Timeout = 3x average + buffer
        avg = stats["avg_duration"]
        max_seen = stats["max_duration"]
        
        # Use the larger of:
        # - 3x average (handles normal variation)
        # - 1.5x max seen (handles outliers)
        recommended = max(avg * 3, max_seen * 1.5)
        
        # Clamp between 30 seconds and 10 minutes
        return max(30.0, min(600.0, recommended))


# Global tracker instance
_tracker = ModelPerformanceTracker()

def track_model_call(model: str, duration: float, success: bool):
    """Record a model call for performance tracking."""
    _tracker.record_call(model, duration, success)

def get_model_timeout(model: str) -> float:
    """Get recommended timeout for a model."""
    return _tracker.get_recommended_timeout(model)
```

### Integration:
```python
# File: backend/app/ai/pipeline_annotator.py

from app.ai.performance_tracker import track_model_call, get_model_timeout

def _call_llm(messages: list[dict], temperature: float = 0.1) -> dict:
    """LLM call with dynamic timeout and performance tracking."""
    model = get_lm_model()
    client = get_client()
    
    # Get adaptive timeout based on this model's history
    timeout = get_model_timeout(model)
    print(f"  Using timeout: {timeout:.1f}s for model '{model}'")
    
    start_time = time.time()
    success = False
    
    try:
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            response_format={"type": "json_object"},
            timeout=timeout  # Dynamic timeout
        )
        
        result = json.loads(response.choices[0].message.content)
        success = True
        return result
        
    except Exception as e:
        raise PipelineAnnotationError(
            f"LM annotation failed after {time.time() - start_time:.1f}s",
            "model_request_failed"
        ) from e
    
    finally:
        duration = time.time() - start_time
        track_model_call(model, duration, success)
        print(f"  Model call took {duration:.1f}s (success={success})")
```

---

## Solution 3: Smart Screenshot Selection (Major Events Only)

### Problem:
- 74 screenshots per session = too many to send to LLM
- Most screenshots are redundant (mouse moving, idle time)
- Need to identify "major events" only

### Solution:
```python
# File: backend/app/processing/screenshot_selector.py

"""Smart screenshot selection based on event significance."""

def is_major_event(event: dict, prev_event: dict | None) -> bool:
    """Determine if an event is significant enough to warrant a screenshot."""
    
    action = event.get("action_name", "").lower()
    
    # 1. Mouse clicks are always major
    if "click" in action or "press" in action and event.get("mouse_button"):
        return True
    
    # 2. Double-click
    if prev_event and event.get("mouse_button") == prev_event.get("mouse_button"):
        time_diff = event["timestamp"] - prev_event["timestamp"]
        if time_diff < 0.5:  # Within 500ms
            return True
    
    # 3. Right-click (context menu)
    if event.get("mouse_button") == "right":
        return True
    
    # 4. Enter/Return key (form submission)
    key_name = str(event.get("key_name", "")).lower()
    if "enter" in key_name or "return" in key_name:
        return True
    
    # 5. Tab key (form navigation)
    if "tab" in key_name:
        return True
    
    # 6. Function keys (F1-F12)
    if key_name.startswith("key.f") and len(key_name) <= 6:
        return True
    
    # 7. Ctrl/Cmd combinations (shortcuts)
    # Note: Would need key modifier state from recording
    
    # 8. Window change
    if prev_event:
        prev_window = prev_event.get("window_title")
        curr_window = event.get("window_title")
        if prev_window != curr_window:
            return True
    
    # 9. First typing after mouse move (clicked into field)
    if prev_event:
        prev_mouse_moved = "move" in prev_event.get("action_name", "")
        curr_typing = event.get("key_char") is not None
        if prev_mouse_moved and curr_typing:
            return True
    
    return False


def select_major_event_screenshots(
    events: list[dict],
    screenshots: list[dict],
    max_screenshots: int = 10
) -> list[dict]:
    """
    Select screenshots corresponding to major events only.
    
    Args:
        events: All captured events
        screenshots: All captured screenshots
        max_screenshots: Maximum screenshots to return
    
    Returns:
        List of selected screenshots with their associated events
    """
    if not screenshots:
        return []
    
    selected = []
    prev_event = None
    
    for i, event in enumerate(events):
        # Check if this is a major event
        if is_major_event(event, prev_event):
            # Find closest screenshot
            screenshot = find_screenshot_at_timestamp(
                screenshots,
                event["timestamp"],
                tolerance=1.0  # Within 1 second
            )
            
            if screenshot:
                selected.append({
                    "screenshot": screenshot,
                    "event": event,
                    "event_index": i,
                    "significance": "major_event"
                })
        
        prev_event = event
    
    # If we have too many, further prioritize
    if len(selected) > max_screenshots:
        selected = prioritize_screenshots(selected, max_screenshots)
    
    return selected


def prioritize_screenshots(screenshots: list[dict], max_count: int) -> list[dict]:
    """Further prioritize if we still have too many screenshots."""
    
    # Scoring system
    priority_scores = []
    for item in screenshots:
        event = item["event"]
        score = 0
        
        # Higher priority for clicks
        if event.get("mouse_button"):
            score += 10
        
        # Higher priority for right-clicks
        if event.get("mouse_button") == "right":
            score += 5
        
        # Higher priority for Enter key
        if "enter" in str(event.get("key_name", "")).lower():
            score += 7
        
        # Higher priority for window changes
        if item.get("significance") == "window_change":
            score += 8
        
        priority_scores.append((score, item))
    
    # Sort by score descending
    priority_scores.sort(key=lambda x: x[0], reverse=True)
    
    # Take top N
    return [item for score, item in priority_scores[:max_count]]


def find_screenshot_at_timestamp(
    screenshots: list[dict],
    timestamp: float,
    tolerance: float = 1.0
) -> dict | None:
    """Find screenshot closest to target timestamp within tolerance."""
    best = None
    best_diff = float('inf')
    
    for screenshot in screenshots:
        diff = abs(screenshot["timestamp"] - timestamp)
        if diff < tolerance and diff < best_diff:
            best = screenshot
            best_diff = diff
    
    return best
```

### Integration:
```python
# File: backend/app/processing/pipeline_ingestion.py

from app.processing.screenshot_selector import select_major_event_screenshots

def ingest_session(session_id: str, db_path: str, events: list[dict], screenshots: list[dict]) -> list[Pipeline]:
    print(f"Ingesting session '{session_id}' ({len(events)} events, {len(screenshots)} screenshots)...")
    
    # Smart screenshot selection
    major_screenshots = select_major_event_screenshots(events, screenshots, max_screenshots=10)
    print(f"  Selected {len(major_screenshots)} key screenshots from {len(screenshots)} total")
    
    segments = _split_by_idle_gaps(events)
    pipelines = []
    
    for seg_idx, segment_events in enumerate(segments):
        # ... existing code ...
        
        # Pass only relevant screenshots to this segment
        segment_screenshots = [
            ss for ss in major_screenshots
            if segment_events[0]["timestamp"] <= ss["screenshot"]["timestamp"] <= segment_events[-1]["timestamp"]
        ]
        
        # Annotate with selected screenshots
        pipeline = annotate_pipeline_with_screenshots(pipeline, segment_screenshots)
```

---

## Solution 4: Context-Aware Chunking

### Problem:
- Large sessions may exceed model's context limit
- Need to split intelligently without losing meaning

### Solution:
```python
# File: backend/app/ai/context_chunker.py

"""Split large inputs into chunks that fit model context limits."""
import tiktoken

def estimate_tokens(text: str, model: str = "gpt-3.5-turbo") -> int:
    """Estimate token count for text."""
    try:
        encoding = tiktoken.encoding_for_model(model)
        return len(encoding.encode(text))
    except:
        # Fallback: rough estimate (1 token ≈ 4 chars)
        return len(text) // 4


def chunk_steps_by_context(
    steps: list[dict],
    max_tokens: int,
    model: str
) -> list[list[dict]]:
    """
    Split steps into chunks that fit within context limit.
    
    Tries to keep related actions together.
    """
    chunks = []
    current_chunk = []
    current_tokens = 0
    
    # Reserve tokens for system prompt, response, etc.
    reserved_tokens = 1000
    available_tokens = max_tokens - reserved_tokens
    
    for step in steps:
        # Estimate tokens for this step
        step_text = json.dumps(step)
        step_tokens = estimate_tokens(step_text, model)
        
        # Would this exceed the limit?
        if current_tokens + step_tokens > available_tokens and current_chunk:
            # Save current chunk and start new one
            chunks.append(current_chunk)
            current_chunk = [step]
            current_tokens = step_tokens
        else:
            current_chunk.append(step)
            current_tokens += step_tokens
    
    if current_chunk:
        chunks.append(current_chunk)
    
    return chunks


def chunk_subtask_for_annotation(
    subtask: PipelineSubtask,
    model: str,
    max_context: int
) -> list[PipelineSubtask]:
    """
    Split a large subtask into smaller ones if it exceeds context limit.
    """
    # Build the prompt we would send
    steps_summary = "\n".join(
        f"[{s.action_type}] {s.target}: {s.value}"
        for s in subtask.steps
    )
    
    system_prompt = "You are the Pipeline Segmentation Engine..."
    full_prompt = f"{system_prompt}\n\n{steps_summary}"
    
    tokens = estimate_tokens(full_prompt, model)
    
    # Does it fit?
    if tokens <= max_context * 0.8:  # 80% threshold for safety
        return [subtask]  # No chunking needed
    
    # Need to split
    print(f"  Subtask exceeds context ({tokens} tokens > {max_context}), chunking...")
    
    step_chunks = chunk_steps_by_context(
        [{"action_type": s.action_type, "target": s.target, "value": s.value}
         for s in subtask.steps],
        max_context,
        model
    )
    
    # Create sub-subtasks
    chunked_subtasks = []
    for i, chunk in enumerate(step_chunks):
        sub_subtask = PipelineSubtask(
            id=f"{subtask.id}_chunk{i}",
            steps=[subtask.steps[j] for j in range(len(chunk))],
            name="",  # Will be filled by AI
            description=""
        )
        chunked_subtasks.append(sub_subtask)
    
    return chunked_subtasks
```

### Integration:
```python
# File: backend/app/ai/pipeline_annotator.py

from app.ai.context_chunker import chunk_subtask_for_annotation
from app.ai.model_capabilities import get_model_capabilities

def fully_annotate_pipeline(pipeline: Pipeline) -> Pipeline:
    """Annotate pipeline with context-aware chunking."""
    
    model = get_lm_model()
    capabilities = get_model_capabilities(model)
    max_context = capabilities["max_context_length"]
    
    print(f"  Model: {model}, Context: {max_context} tokens")
    
    annotated_subtasks = []
    
    for i, subtask in enumerate(pipeline.subtasks):
        print(f"  Annotating subtask {i + 1}/{len(pipeline.subtasks)}")
        
        # Check if chunking is needed
        chunks = chunk_subtask_for_annotation(subtask, model, max_context)
        
        if len(chunks) > 1:
            print(f"    Split into {len(chunks)} chunks")
        
        # Annotate each chunk
        for chunk in chunks:
            annotated = annotate_subtask(chunk, pipeline_id=pipeline.id)
            annotated_subtasks.append(annotated)
    
    pipeline.subtasks = annotated_subtasks
    pipeline = annotate_pipeline(pipeline)
    pipeline.status = "inferred"
    
    return pipeline
```

---

## Complete Implementation Checklist

### Phase 1: Model Detection (1 hour)
- [ ] Create `model_capabilities.py`
- [ ] Add vision model detection
- [ ] Add context length estimation
- [ ] Test with text-only vs vision models

### Phase 2: Performance Tracking (2 hours)
- [ ] Create `performance_tracker.py`
- [ ] Add call duration tracking
- [ ] Implement dynamic timeouts
- [ ] Test with slow/fast models

### Phase 3: Smart Screenshot Selection (3 hours)
- [ ] Create `screenshot_selector.py`
- [ ] Implement major event detection
- [ ] Add priority scoring
- [ ] Test with real session data

### Phase 4: Context Chunking (3 hours)
- [ ] Create `context_chunker.py`
- [ ] Install `tiktoken`: `pip install tiktoken`
- [ ] Implement token estimation
- [ ] Add intelligent chunking
- [ ] Test with large sessions (1000+ events)

### Phase 5: Integration (2 hours)
- [ ] Update `pipeline_ingestion.py`
- [ ] Update `pipeline_annotator.py`
- [ ] Add configuration options
- [ ] End-to-end testing

---

## Configuration

Add to `~/.pcos/lm_config.json`:
```json
{
  "provider": "lm_studio",
  "base_url": "http://127.0.0.1:1234/v1",
  "model": "llm/lfm2.5-1.2b-instruct",
  "context_length": 4096,
  "supports_vision": false,
  "max_screenshots_per_session": 10,
  "enable_context_chunking": true,
  "enable_performance_tracking": true
}
```

---

## Testing Strategy

### 1. Test with Different Model Types:
- **Text-only**: llama2, mistral
- **Vision**: llava, gpt-4o
- **Fast**: small models (1-2GB)
- **Slow**: large models (70B+)

### 2. Test with Different Session Sizes:
- **Small**: 50-100 events
- **Medium**: 500-1000 events
- **Large**: 5000+ events

### 3. Test Screenshot Selection:
- Verify only clicks/major events get screenshots
- Check that max limit (10) is respected
- Ensure no duplicate screenshots

### 4. Test Context Chunking:
- Force small context limit (e.g., 1000 tokens)
- Verify chunking happens correctly
- Check that annotations are still coherent

---

This implementation makes PCOS **robust, efficient, and adaptable** to any LLM! 🚀
