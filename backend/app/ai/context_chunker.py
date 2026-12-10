"""
Context-aware chunking for large inputs.

Splits large sessions into chunks that fit within model context limits
while preserving semantic coherence.
"""
import json
from typing import Optional

try:
    import tiktoken
    TIKTOKEN_AVAILABLE = True
except ImportError:
    TIKTOKEN_AVAILABLE = False
    print("Warning: tiktoken not installed, using fallback token estimation")


def estimate_tokens(text: str, model: str = "gpt-3.5-turbo") -> int:
    """
    Estimate token count for text.
    
    Args:
        text: Input text
        model: Model name for tokenizer selection
    
    Returns:
        Estimated token count
    """
    if TIKTOKEN_AVAILABLE:
        try:
            # Try to get encoding for specific model
            encoding = tiktoken.encoding_for_model(model)
            return len(encoding.encode(text))
        except (KeyError, ValueError):
            # Fallback to cl100k_base (used by GPT-4, GPT-3.5-turbo)
            try:
                encoding = tiktoken.get_encoding("cl100k_base")
                return len(encoding.encode(text))
            except:
                pass
    
    # Fallback: rough estimate
    # Average: 1 token ≈ 4 characters for English text
    # This is conservative (overestimates slightly)
    return len(text) // 4


def chunk_steps_by_context(
    steps: list[dict],
    max_tokens: int,
    model: str,
    reserve_tokens: int = 1500
) -> list[list[dict]]:
    """
    Split steps into chunks that fit within context limit.
    
    Tries to keep related actions together and respects natural boundaries.
    
    Args:
        steps: List of step dictionaries
        max_tokens: Maximum tokens per chunk
        model: Model name for token estimation
        reserve_tokens: Tokens to reserve for system prompt, response, etc.
    
    Returns:
        List of step chunks
    """
    if not steps:
        return []
    
    chunks = []
    current_chunk = []
    current_tokens = 0
    available_tokens = max_tokens - reserve_tokens
    
    # Minimum viable chunk size (don't create tiny chunks)
    min_chunk_tokens = min(500, available_tokens // 10)
    
    for i, step in enumerate(steps):
        # Serialize step to estimate size
        step_text = json.dumps({
            "action_type": step.get("action_type", ""),
            "target": step.get("target", "")[:100],  # Truncate long targets
            "value": step.get("value", "")[:200] if step.get("value") else "",
            "timestamp": step.get("timestamp", 0),
        })
        
        step_tokens = estimate_tokens(step_text, model)
        
        # Would this exceed the limit?
        if current_tokens + step_tokens > available_tokens:
            # Save current chunk if it has content
            if current_chunk:
                chunks.append(current_chunk)
                current_chunk = [step]
                current_tokens = step_tokens
            else:
                # Edge case: single step exceeds limit
                # Include it anyway but warn
                print(f"  Warning: Single step exceeds token limit ({step_tokens} > {available_tokens})")
                chunks.append([step])
                current_chunk = []
                current_tokens = 0
        else:
            current_chunk.append(step)
            current_tokens += step_tokens
    
    # Add remaining chunk
    if current_chunk:
        chunks.append(current_chunk)
    
    # Post-process: merge very small chunks with neighbors
    chunks = _merge_small_chunks(chunks, min_chunk_tokens, model)
    
    return chunks


def _merge_small_chunks(
    chunks: list[list[dict]],
    min_tokens: int,
    model: str
) -> list[list[dict]]:
    """Merge chunks that are too small to be useful."""
    if len(chunks) <= 1:
        return chunks
    
    merged = []
    i = 0
    
    while i < len(chunks):
        current = chunks[i]
        current_tokens = sum(
            estimate_tokens(json.dumps(step), model)
            for step in current
        )
        
        # If chunk is too small and not the last one, try to merge with next
        if current_tokens < min_tokens and i + 1 < len(chunks):
            next_chunk = chunks[i + 1]
            merged_chunk = current + next_chunk
            merged.append(merged_chunk)
            i += 2  # Skip next chunk since we merged it
        else:
            merged.append(current)
            i += 1
    
    return merged


def estimate_subtask_tokens(subtask, model: str) -> int:
    """
    Estimate total tokens needed for a subtask annotation request.
    
    Includes system prompt, user prompt with steps, and response buffer.
    """
    # System prompt (approximate)
    system_prompt = """You are the Pipeline Segmentation Engine for PCOS.
    Analyze a sequence of user desktop actions and describe the subtask they form.
    Be concise. Output valid JSON only."""
    
    # User prompt template
    steps_text = "\n".join(
        f"[{s.get('action_type')}] target='{s.get('target', '')[:60]}' "
        f"value='{s.get('value', '')[:40]}'"
        for s in getattr(subtask, 'steps', [])
    )
    
    user_prompt_template = f"""Sequence of user actions:
{steps_text}

Identify this subtask. Output JSON:
{{
  "name": "<5 words max>",
  "description": "<what the user was doing and why, 1-2 sentences>",
  "is_deterministic": <bool>,
  "requires_llm": <bool>,
  "requires_web_agent": <bool>
}}"""
    
    # Estimate tokens
    system_tokens = estimate_tokens(system_prompt, model)
    user_tokens = estimate_tokens(user_prompt_template, model)
    response_buffer = 300  # Expected response size
    
    total = system_tokens + user_tokens + response_buffer
    return total


def should_chunk_subtask(subtask, model: str, max_context: int) -> bool:
    """
    Determine if a subtask needs to be chunked.
    
    Args:
        subtask: Subtask object with steps
        model: Model name
        max_context: Model's maximum context length
    
    Returns:
        True if chunking is needed
    """
    estimated = estimate_subtask_tokens(subtask, model)
    # Use 80% of max context as safety threshold
    return estimated > (max_context * 0.80)


def chunk_subtask_for_annotation(subtask, model: str, max_context: int) -> list:
    """
    Split a large subtask into smaller ones if it exceeds context limit.
    
    Args:
        subtask: Subtask object with id, steps attributes
        model: Model name for token estimation
        max_context: Maximum context length for model
    
    Returns:
        List of subtask objects (original if no chunking needed, or multiple if chunked)
    """
    # Check if chunking is needed
    if not should_chunk_subtask(subtask, model, max_context):
        return [subtask]  # No chunking needed
    
    # Need to split
    steps = getattr(subtask, 'steps', [])
    total_steps = len(steps)
    
    if total_steps == 0:
        return [subtask]
    
    print(f"  Subtask '{subtask.id}' exceeds context ({estimate_subtask_tokens(subtask, model)} "
          f"tokens > {max_context * 0.8:.0f}), chunking {total_steps} steps...")
    
    # Convert steps to dicts for chunking
    step_dicts = []
    for step in steps:
        step_dicts.append({
            "action_type": getattr(step, 'action_type', ''),
            "target": getattr(step, 'target', ''),
            "value": getattr(step, 'value', ''),
            "timestamp": getattr(step, 'timestamp', 0),
            "_original": step  # Keep reference to original object
        })
    
    # Chunk the steps
    step_chunks = chunk_steps_by_context(
        step_dicts,
        max_context,
        model,
        reserve_tokens=1500
    )
    
    print(f"    Split into {len(step_chunks)} chunks")
    
    # Create new subtask objects for each chunk
    # Import here to avoid circular dependency
    from app.models.pipeline import PipelineSubtask
    
    chunked_subtasks = []
    for i, chunk in enumerate(step_chunks):
        # Recreate step objects
        chunk_steps = [step_dict["_original"] for step_dict in chunk]
        
        # Create new subtask
        sub_subtask = PipelineSubtask(
            id=f"{subtask.id}_chunk{i}",
            steps=chunk_steps,
            name="",  # Will be filled by AI
            description="",
            is_deterministic=False,
            requires_llm=False,
            requires_web_agent=False,
        )
        
        chunked_subtasks.append(sub_subtask)
    
    return chunked_subtasks


def get_chunking_summary(original_count: int, chunked_count: int) -> dict:
    """Generate summary of chunking operation."""
    return {
        "original_subtasks": original_count,
        "chunked_subtasks": chunked_count,
        "chunks_created": chunked_count - original_count,
        "chunking_applied": chunked_count > original_count,
    }


def print_chunking_summary(original_count: int, chunked_count: int):
    """Print human-readable chunking summary."""
    summary = get_chunking_summary(original_count, chunked_count)
    
    if summary["chunking_applied"]:
        print(f"\n{'='*70}")
        print("Context Chunking Summary")
        print(f"{'='*70}")
        print(f"  Original Subtasks:    {summary['original_subtasks']}")
        print(f"  After Chunking:       {summary['chunked_subtasks']}")
        print(f"  Additional Chunks:    {summary['chunks_created']}")
        print(f"{'='*70}\n")


if __name__ == "__main__":
    # Demo/test
    print("Context Chunker Demo\n")
    
    # Test token estimation
    test_text = "This is a test sentence to estimate tokens."
    tokens = estimate_tokens(test_text, "gpt-3.5-turbo")
    print(f"Test text: '{test_text}'")
    print(f"Estimated tokens: {tokens}\n")
    
    # Test chunking with fake steps
    print("Testing step chunking...")
    fake_steps = []
    for i in range(100):
        fake_steps.append({
            "action_type": "click" if i % 10 == 0 else "type",
            "target": f"element_{i}",
            "value": f"test_value_{i}" * 10,  # Make it larger
            "timestamp": float(i),
        })
    
    # Chunk with small context limit to force chunking
    chunks = chunk_steps_by_context(fake_steps, max_tokens=2000, model="gpt-3.5-turbo")
    
    print(f"Original steps: {len(fake_steps)}")
    print(f"Chunks created: {len(chunks)}")
    for i, chunk in enumerate(chunks):
        chunk_tokens = sum(estimate_tokens(json.dumps(step), "gpt-3.5-turbo") for step in chunk)
        print(f"  Chunk {i+1}: {len(chunk)} steps, ~{chunk_tokens} tokens")
