"""
PipelineAnnotator — orchestrates LLM calls to annotate subtasks and the full pipeline.

One LLM call per subtask (name + description + flags).
One LLM call for the whole pipeline (main_task + main_intent + confidence).

Enhanced with:
- Model capability detection (vision support)
- Performance tracking and adaptive timeouts
- Context-aware chunking for large subtasks
"""
import json
import logging
import os
import re
import time

from app.ai.llm_client import get_client, get_lm_model
from app.ai.provider_compat import is_response_format_rejection
from app.ai.model_capabilities import get_model_capabilities
from app.ai.performance_tracker import track_model_call, get_model_timeout, get_estimated_duration
from app.ai.context_chunker import chunk_subtask_for_annotation, print_chunking_summary
from app.models.pipeline import Pipeline, PipelineSubtask
from openai import BadRequestError


class PipelineAnnotationError(RuntimeError):
    """Raised when the configured model cannot produce valid pipeline annotations."""

    def __init__(self, message: str, code: str = "annotation_failed") -> None:
        super().__init__(message)
        self.code = code


def _capture_values(subtasks: list[PipelineSubtask]) -> list[str]:
    return sorted({step.value for subtask in subtasks for step in subtask.steps
                   if isinstance(step.value, str) and step.value}, key=len, reverse=True)


def _redact_captured(value, captured: list[str]):
    if isinstance(value, str):
        secrets = sorted({secret for secret in captured if secret}, key=len, reverse=True)
        if not secrets:
            return value
        pattern = re.compile("|".join(re.escape(secret) for secret in secrets))

        def replacement(match):
            matched = match.group(0)
            return "[redacted capture]" if len(matched) >= 3 else "•" * len(matched)

        return pattern.sub(replacement, value)
    if isinstance(value, dict):
        return {key: _redact_captured(item, captured) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_captured(item, captured) for item in value]
    return value


def _record_exchange(pipeline_id: str | None, actor: str, request_summary: str,
                     response: dict, captured: list[str]) -> None:
    if not pipeline_id:
        return
    try:
        from app.workflows.ledger import append_event
        append_event("pipeline", pipeline_id, actor,
                     "message" if response else "error",
                     {"messages": [
                         {"role": "user", "content": request_summary},
                         {"role": "assistant", "content": _redact_captured(response, captured)},
                     ], "redacted": True})
    except Exception as exc:
        logging.getLogger(__name__).warning("Could not record inference exchange: %s", exc)


def _call_llm(messages: list[dict], temperature: float = 0.1) -> dict:
    """
    Single LLM call with performance tracking and adaptive timeout.
    
    Enhanced with:
    - Adaptive timeout based on model history
    - Performance tracking for future optimization
    - Detailed logging with timing info
    """
    client = get_client()
    model = get_lm_model()
    
    # Get adaptive timeout based on this model's performance history
    timeout = get_model_timeout(model)
    estimated = get_estimated_duration(model)
    
    if estimated:
        print(f"  Using adaptive timeout: {timeout:.1f}s (estimated: {estimated:.1f}s)")
    else:
        print(f"  Using default timeout: {timeout:.1f}s (no history for this model yet)")
    
    start_time = time.time()
    success = False
    error_type = None
    
    try:
        request = dict(
            model=model,
            messages=messages,
            temperature=temperature,
            response_format={"type": "json_object"},
            timeout=timeout,  # Adaptive timeout
        )
        
        try:
            response = client.chat.completions.create(**request)
        except BadRequestError as exc:
            if not is_response_format_rejection(exc):
                raise
            # Retry without response_format if not supported
            request.pop("response_format")
            response = client.chat.completions.create(**request)
        
        result = json.loads(response.choices[0].message.content)
        
        if not isinstance(result, dict):
            raise PipelineAnnotationError("LM Studio returned a non-object annotation", "invalid_json_shape")
        
        success = True
        duration = time.time() - start_time
        print(f"  ✓ Model call completed in {duration:.1f}s")
        
        return result
        
    except Exception as e:
        duration = time.time() - start_time
        
        # Classify error type
        if "timeout" in str(e).lower():
            error_type = "timeout"
        elif "connection" in str(e).lower():
            error_type = "connection_error"
        else:
            error_type = "other"
        
        print(f"  ✗ Model call failed after {duration:.1f}s: {error_type}")
        
        raise PipelineAnnotationError(
            "LM Studio annotation request failed", "model_request_failed"
        ) from e
    
    finally:
        # Track performance for adaptive optimization
        duration = time.time() - start_time
        track_model_call(model, duration, success, error_type=error_type)


def _required_text(result: dict, key: str, max_length: int = 2000) -> str:
    value = result.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PipelineAnnotationError(f"LM Studio annotation is missing valid '{key}' text", "invalid_annotation")
    value = value.strip()
    if len(value) > max_length:
        raise PipelineAnnotationError(f"LM Studio annotation '{key}' exceeded its length limit", "invalid_annotation")
    return value


def annotate_subtask(subtask: PipelineSubtask, pipeline_id: str | None = None) -> PipelineSubtask:
    """
    Ask the LLM to name and describe a subtask, and set its execution flags.
    Updates subtask in-place and returns it.
    """
    # Summarize steps for the prompt (keep it compact)
    steps_summary = []
    for s in subtask.steps[:20]:  # cap at 20 steps to avoid token overflow
        summary = f"[{s.action_type}] target='{s.target[:60]}'"
        if s.value:
            summary += f" value='{s.value[:40]}'"
        steps_summary.append(summary)

    system = (
        "You are the Pipeline Segmentation Engine for PCOS (Personal Cognitive Operating System). "
        "Analyze a sequence of user desktop actions and describe the subtask they form. "
        "Be concise. Output valid JSON only."
    )

    user = f"""Sequence of user actions:
{chr(10).join(steps_summary)}

Identify this subtask. Output JSON:
{{
  "name": "<5 words max>",
  "description": "<what the user was doing and why, 1-2 sentences>",
  "is_deterministic": <true if same inputs always produce same outputs, else false>,
  "requires_llm": <true if content must be generated by an LLM during replay, else false>,
  "requires_web_agent": <true if this involves navigating a live website, else false>
}}"""

    result = _call_llm([
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ])
    captured = _capture_values([subtask])
    _record_exchange(pipeline_id, "pipeline_annotator",
                     f"Classify {len(subtask.steps)} actions in subtask {subtask.id}",
                     result, captured)
    result = _redact_captured(result, captured)

    subtask.name = _required_text(result, "name", max_length=120)
    subtask.description = _required_text(result, "description", max_length=1200)
    for key in ("is_deterministic", "requires_llm", "requires_web_agent"):
        if not isinstance(result.get(key), bool):
            raise PipelineAnnotationError(f"LM Studio annotation is missing valid '{key}' boolean")
    subtask.is_deterministic = result["is_deterministic"]
    subtask.requires_llm = result["requires_llm"]
    subtask.requires_web_agent = result["requires_web_agent"]

    return subtask


def annotate_pipeline(pipeline: Pipeline) -> Pipeline:
    """Use explicit recording intent when available; infer only when it is absent."""
    if pipeline.source_task_description:
        pipeline.main_task = pipeline.source_task_description[:160]
        pipeline.main_intent = pipeline.source_task_description[:1200]
        pipeline.confidence = 1.0
        return pipeline

    subtask_summary = "\n".join(
        f"- {st.name}: {st.description}" for st in pipeline.subtasks
    )

    system = (
        "You are the Intent Inference Engine for PCOS. "
        "Given a list of subtasks from one recorded desktop session, "
        "identify the overall task the user was accomplishing. "
        "Output valid JSON only."
    )

    user = f"""Subtasks observed in this session:
{subtask_summary}

Output JSON:
{{
  "main_task": "<overall task name, 10 words max>",
  "main_intent": "<what the user was ultimately trying to accomplish, 2-3 sentences>",
  "confidence": <0.0 to 1.0>
}}"""

    result = _call_llm([
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ])
    captured = _capture_values(pipeline.subtasks)
    _record_exchange(pipeline.id, "intent_inference",
                     f"Infer the overall task from {len(pipeline.subtasks)} subtasks",
                     result, captured)
    result = _redact_captured(result, captured)

    pipeline.main_task = _required_text(result, "main_task", max_length=160)
    pipeline.main_intent = _required_text(result, "main_intent", max_length=1200)
    raw_conf = result.get("confidence")
    if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)):
        raise PipelineAnnotationError("LM Studio annotation is missing a numeric confidence")
    if not 0.0 <= float(raw_conf) <= 1.0:
        raise PipelineAnnotationError("LM Studio confidence must be between 0 and 1")
    pipeline.confidence = float(raw_conf)

    return pipeline


def fully_annotate_pipeline(pipeline: Pipeline) -> Pipeline:
    """
    Full annotation pass with context-aware chunking.
    
    Enhanced with:
    - Automatic chunking for large subtasks
    - Model capability detection
    - Progress tracking with estimates
    
    Sets pipeline.status = "inferred" when done.
    """
    model = get_lm_model()
    capabilities = get_model_capabilities(model)
    max_context = capabilities["max_context_length"]
    
    print(f"\n{'='*70}")
    print(f"Pipeline Annotation Started")
    print(f"{'='*70}")
    print(f"  Model: {model}")
    print(f"  Vision Support: {'✓ Yes' if capabilities['supports_vision'] else '✗ No'}")
    print(f"  Max Context: {max_context:,} tokens")
    print(f"  Original Subtasks: {len(pipeline.subtasks)}")
    print(f"{'='*70}\n")
    
    # Apply context-aware chunking if needed
    original_count = len(pipeline.subtasks)
    chunked_subtasks = []
    
    for subtask in pipeline.subtasks:
        # Check if this subtask needs chunking
        chunks = chunk_subtask_for_annotation(subtask, model, max_context)
        chunked_subtasks.extend(chunks)
    
    # Print chunking summary if any occurred
    if len(chunked_subtasks) > original_count:
        print_chunking_summary(original_count, len(chunked_subtasks))
    
    # Annotate each subtask (or chunk)
    annotated_subtasks = []
    for i, subtask in enumerate(chunked_subtasks):
        print(f"  Annotating subtask {i + 1}/{len(chunked_subtasks)}: {subtask.name or '(unnamed)'}")
        annotated = annotate_subtask(subtask, pipeline_id=pipeline.id)
        annotated_subtasks.append(annotated)
    
    # Update pipeline with annotated subtasks
    pipeline.subtasks = annotated_subtasks
    
    # Annotate the overall pipeline
    print(f"\n  Annotating overall pipeline intent...")
    pipeline = annotate_pipeline(pipeline)
    pipeline.status = "inferred"
    
    print(f"\n{'='*70}")
    print(f"Pipeline Annotation Complete")
    print(f"{'='*70}")
    print(f"  Main Task: {pipeline.main_task}")
    print(f"  Confidence: {pipeline.confidence:.2f}")
    print(f"  Total Subtasks: {len(pipeline.subtasks)}")
    print(f"{'='*70}\n")
    
    return pipeline
