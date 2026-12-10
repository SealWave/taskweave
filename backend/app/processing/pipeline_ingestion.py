"""
PipelineIngestion — top-level orchestrator for Sub-System 1.

Coordinates:
  EventLoader → StepAnnotator → SubtaskGrouper → PipelineAnnotator → PipelineStore

Call process_all_unprocessed_sessions() to run the full ingestion loop.

Enhanced with smart screenshot selection to reduce LLM costs.
"""
import logging
import json
import math
import os
import uuid
from datetime import datetime

from app.collectors.event_loader import get_all_openadapt_dbs, _session_id_from_path, load_events_from_db
from app.processing.step_annotator import annotate_steps
from app.processing.subtask_grouper import group_into_subtasks
from app.processing.screenshot_selector import select_major_event_screenshots, print_selection_summary
from app.ai.pipeline_annotator import fully_annotate_pipeline
from app.ai.pipeline_annotator import PipelineAnnotationError
from app.db.pipeline_store import save_pipeline, mark_session_processed, save_ingestion_trace
from app.models.pipeline import CaptureScreenGeometry, Pipeline

# Minimum events required to build a pipeline worth saving
MIN_EVENTS = 5

# Idle gap threshold — events further apart than this split into separate pipelines
IDLE_GAP_SECONDS = 300.0

# Maximum screenshots to send to LLM per session (reduces costs)
MAX_SCREENSHOTS_PER_SESSION = 10


def _split_by_idle_gaps(events: list[dict]) -> list[list[dict]]:
    """
    Split a flat event list into segments separated by idle gaps.
    Returns a list of event lists (each becomes one Pipeline).
    """
    if not events:
        return []

    segments = []
    current = [events[0]]

    for i in range(1, len(events)):
        gap = events[i]["timestamp"] - events[i - 1]["timestamp"]
        if gap > IDLE_GAP_SECONDS:
            segments.append(current)
            current = [events[i]]
        else:
            current.append(events[i])

    if current:
        segments.append(current)

    return segments


def _compute_duration(events: list[dict]) -> float:
    if len(events) < 2:
        return 0.0
    return events[-1]["timestamp"] - events[0]["timestamp"]


def _segment_screen_geometry(events: list[dict]) -> CaptureScreenGeometry | None:
    geometries = [event.get("screen_geometry") for event in events]
    if not geometries or any(not isinstance(value, dict) for value in geometries):
        return None
    canonical = json.dumps(geometries[0], sort_keys=True)
    if any(json.dumps(value, sort_keys=True) != canonical for value in geometries[1:]):
        return None
    try:
        geometry = CaptureScreenGeometry.from_dict(geometries[0])
        if (geometry.schema_version != 1 or geometry.width <= 0 or geometry.height <= 0
                or not math.isfinite(geometry.pixel_ratio) or geometry.pixel_ratio <= 0):
            return None
        return geometry
    except (TypeError, ValueError):
        return None


def ingest_session(session_id: str, db_path: str, events: list[dict], screenshots: list[dict] | None = None) -> list[Pipeline]:
    """
    Process a single OpenAdapt session into one or more Pipeline objects.
    
    Args:
        session_id: Session identifier
        db_path: Path to recording database
        events: List of captured events
        screenshots: Optional list of screenshots (will be smartly filtered)
    
    Returns:
        List of saved pipelines
    """
    print(f"Ingesting session '{session_id}' ({len(events)} events)...")
    
    # Smart screenshot selection if provided
    selected_screenshots = []
    if screenshots:
        print(f"  Selecting key screenshots from {len(screenshots)} total...")
        selected_screenshots = select_major_event_screenshots(
            events, 
            screenshots, 
            max_screenshots=MAX_SCREENSHOTS_PER_SESSION
        )
        print_selection_summary(len(screenshots), len(events), selected_screenshots)

    segments = _split_by_idle_gaps(events)
    pipelines = []

    for seg_idx, segment_events in enumerate(segments):
        try:
            if len(segment_events) < MIN_EVENTS:
                print(f"  Segment {seg_idx + 1}: too few events ({len(segment_events)}), skipping.")
                continue

            print(f"  Segment {seg_idx + 1}/{len(segments)}: {len(segment_events)} events")

            # Step 1: raw events → PipelineSteps
            steps = annotate_steps(segment_events)
            if not steps:
                continue

            # Step 2: steps → PipelineSubtasks (heuristic grouping)
            subtasks = group_into_subtasks(steps)
            if not subtasks:
                continue

            # Step 3: Build pipeline shell
            seg_session_id = session_id if len(segments) == 1 else f"{session_id}/seg{seg_idx}"
            source_descriptions = {
                event.get("recording_task_description", "").strip()[:500]
                for event in segment_events
                if isinstance(event.get("recording_task_description"), str)
                and event.get("recording_task_description", "").strip()
            }
            source_description = next(iter(source_descriptions)) if len(source_descriptions) == 1 else ""
            pipeline = Pipeline(
                id=str(uuid.uuid4()),
                session_id=seg_session_id,
                source_task_description=source_description,
                source_db_path=db_path,
                created_at=datetime.now().isoformat(),
                subtasks=subtasks,
                raw_event_count=len(segment_events),
                duration_s=_compute_duration(segment_events),
                status="segmented",
                screen_geometry=_segment_screen_geometry(segment_events),
            )

            # Step 4: LLM annotation (subtasks + main task)
            print(f"  Running LLM annotation for {len(subtasks)} subtasks...")
            pipeline = fully_annotate_pipeline(pipeline)

            # Step 5: Validate correctness properties before staging the result.
            if not _validate_pipeline(pipeline):
                print(f"  Pipeline failed validation, skipping.")
                continue

            pipeline.status = "ready"
            pipelines.append(pipeline)

        except Exception as exc:
            if isinstance(exc, PipelineAnnotationError):
                raise
            logging.getLogger(__name__).error(
                "Segment %d of session '%s' failed: %s", seg_idx, session_id, exc
            )
            continue

    # Stage all annotated segments before writing any pipeline. In particular, if
    # LM Studio fails on a later segment, the caller can retry the capture without
    # leaving earlier segments behind to be duplicated on the next attempt.
    for pipeline in pipelines:
        save_pipeline(pipeline)
        try:
            from app.db.automation_store import start_agent_run, finish_agent_run
            run_id = str(uuid.uuid4())
            start_agent_run(
                run_id=run_id,
                agent_name="pipeline_annotator",
                plan_id=None,
                input_summary=f"session_id={pipeline.session_id}, events={pipeline.raw_event_count}",
                pipeline_id=pipeline.id,
            )
            trace = [{"stage": "annotation", "main_task": pipeline.main_task,
                      "main_intent": pipeline.main_intent,
                      "confidence": pipeline.confidence,
                      "subtask_count": len(pipeline.subtasks)}]
            finish_agent_run(
                run_id=run_id,
                status="completed",
                output_summary=f"main_task={pipeline.main_task}, confidence={pipeline.confidence:.2f}",
                reasoning_trace=json.dumps(trace),
                llm_call_count=1,
            )
            save_ingestion_trace(pipeline.id, json.dumps(trace))
        except Exception as trace_exc:
            logging.getLogger(__name__).warning("Could not save ingestion trace: %s", trace_exc)
        print(f"  ✓ Pipeline '{pipeline.main_task}' saved (id={pipeline.id})")

    return pipelines


def process_all_unprocessed_sessions() -> list[Pipeline]:
    """
    Main entry point. Loads all unprocessed OpenAdapt sessions and ingests them.
    Enhanced with screenshot loading and smart selection.
    Returns all newly created pipelines.
    """
    from app.captures.store import is_recording_session, session_operation
    from app.db.pipeline_store import get_processed_session_ids, record_capture_ingestion_retry
    from app.collectors.event_loader import load_screenshots_from_db

    db_paths = get_all_openadapt_dbs()
    if not db_paths:
        print("PipelineIngestion: no unprocessed sessions found.")
        return []

    all_pipelines = []
    processed = get_processed_session_ids()
    processed_count = 0

    for db_path in db_paths:
        session_id = _session_id_from_path(db_path)
        if session_id in processed:
            continue
        # Do not snapshot a live SQLite recording and mark its partial event list processed.
        # The next poll will ingest it after the recorder exits.
        if is_recording_session(session_id):
            continue
        try:
            with session_operation(session_id):
                if not os.path.isfile(db_path):
                    continue
                events = load_events_from_db(db_path)
                if not events:
                    continue
                
                # Load screenshots if available
                screenshots = load_screenshots_from_db(db_path)

                pipelines = ingest_session(session_id, db_path, events, screenshots)
                all_pipelines.extend(pipelines)

                # Mark as processed even if zero pipelines were produced (avoid reprocessing bad data)
                primary_pipeline_id = pipelines[0].id if pipelines else None
                mark_session_processed(session_id, db_path, primary_pipeline_id)
                processed_count += 1
        except Exception as exc:
            from app.captures.store import CaptureConflict
            if isinstance(exc, CaptureConflict):
                continue
            if isinstance(exc, PipelineAnnotationError):
                record_capture_ingestion_retry(
                    session_id, exc.code,
                    "LM Studio annotation is unavailable or incomplete. Check the model connection; PCOS will retry automatically.",
                )
                logging.getLogger(__name__).warning(
                    "Deferring OpenAdapt session '%s' after annotation failure (%s)",
                    session_id, exc.code,
                )
                # Leave this session unprocessed so the next poll can retry it
                # after the model is available. No partial pipeline was saved.
                continue
            raise

    print(f"PipelineIngestion: processed {processed_count} sessions → {len(all_pipelines)} pipelines.")
    return all_pipelines


def _log_validation_failure(pipeline_id: str, reason: str) -> None:
    """Log a validation failure with the pipeline id and reason."""
    logging.getLogger(__name__).warning(
        "Pipeline '%s' failed validation: %s", pipeline_id, reason
    )


def _validate_pipeline(pipeline: Pipeline) -> bool:
    """
    Validate correctness properties before saving.
    Returns True if pipeline is valid.
    """
    # Non-empty
    if not pipeline.subtasks:
        _log_validation_failure(pipeline.id, "no subtasks")
        return False

    # Confidence must be in [0, 1]
    if not (0.0 <= pipeline.confidence <= 1.0):
        _log_validation_failure(pipeline.id, f"confidence={pipeline.confidence} out of [0.0, 1.0]")
        return False

    # Each subtask must have at least one step
    for st in pipeline.subtasks:
        if not st.steps:
            _log_validation_failure(pipeline.id, f"subtask '{st.id}' has no steps")
            return False

    # Steps within each subtask must be in ascending timestamp order
    for st in pipeline.subtasks:
        timestamps = [s.timestamp for s in st.steps]
        if timestamps != sorted(timestamps):
            _log_validation_failure(pipeline.id, f"subtask '{st.id}' has non-ascending timestamps")
            return False

    return True
