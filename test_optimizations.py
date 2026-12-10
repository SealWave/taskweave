#!/usr/bin/env python3
"""
Test script for all LLM optimization features.

Tests:
1. Model capability detection
2. Performance tracking
3. Smart screenshot selection
4. Context-aware chunking
"""
import sys
import os

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

def test_model_capabilities():
    """Test model capability detection."""
    print("\n" + "="*70)
    print("TEST 1: Model Capability Detection")
    print("="*70)
    
    from app.ai.model_capabilities import (
        model_supports_vision,
        estimate_context_length,
        get_model_capabilities,
        print_model_capabilities
    )
    
    # Test various models
    test_models = [
        "gpt-4o",
        "gpt-3.5-turbo", 
        "gemini-1.5-pro",
        "llava-v1.5",
        "llama-3.1-70b",
        "llm/lfm2.5-1.2b-instruct",  # User's current model
    ]
    
    for model in test_models:
        caps = get_model_capabilities(model)
        print(f"\n{model}:")
        print(f"  Vision: {'✓' if caps['supports_vision'] else '✗'}")
        print(f"  Context: {caps['max_context_length']:,} tokens")
    
    print("\n✓ Model capability detection works!")
    return True


def test_performance_tracking():
    """Test performance tracking system."""
    print("\n" + "="*70)
    print("TEST 2: Performance Tracking")
    print("="*70)
    
    from app.ai.performance_tracker import (
        track_model_call,
        get_model_timeout,
        get_estimated_duration,
        print_model_stats
    )
    import time
    
    test_model = "test-model-fast"
    
    # Simulate some calls
    print(f"\nSimulating calls to {test_model}...")
    for i in range(5):
        duration = 1.0 + i * 0.2  # Simulate varying durations
        track_model_call(test_model, duration, success=True)
        time.sleep(0.05)
    
    # Check stats
    timeout = get_model_timeout(test_model)
    estimate = get_estimated_duration(test_model)
    
    print(f"\nAfter 5 calls:")
    print(f"  Estimated duration: {estimate:.1f}s")
    print(f"  Recommended timeout: {timeout:.1f}s")
    
    print_model_stats(test_model)
    
    print("\n✓ Performance tracking works!")
    return True


def test_screenshot_selection():
    """Test smart screenshot selection."""
    print("\n" + "="*70)
    print("TEST 3: Smart Screenshot Selection")
    print("="*70)
    
    from app.processing.screenshot_selector import (
        is_major_event,
        select_major_event_screenshots,
        print_selection_summary
    )
    
    # Create test events
    events = [
        {"timestamp": 1.0, "action_name": "move", "mouse_x": 100, "mouse_y": 100},
        {"timestamp": 2.0, "action_name": "press", "mouse_button": "left", "mouse_x": 200, "mouse_y": 150},
        {"timestamp": 2.5, "action_name": "press", "key_char": "h"},
        {"timestamp": 2.6, "action_name": "press", "key_char": "i"},
        {"timestamp": 3.0, "action_name": "press", "key_name": "Key.enter"},
        {"timestamp": 4.0, "action_name": "press", "mouse_button": "right", "mouse_x": 300, "mouse_y": 200},
        {"timestamp": 5.0, "action_name": "move", "mouse_x": 400, "mouse_y": 250, "window_title": "New Window"},
    ]
    
    # Create test screenshots
    screenshots = [
        {"timestamp": 1.5, "png_data": b"fake1"},
        {"timestamp": 2.1, "png_data": b"fake2"},
        {"timestamp": 3.0, "png_data": b"fake3"},
        {"timestamp": 4.1, "png_data": b"fake4"},
        {"timestamp": 5.0, "png_data": b"fake5"},
    ]
    
    # Test major event detection
    print("\nTesting major event detection...")
    prev = None
    for i, event in enumerate(events):
        is_major, reason = is_major_event(event, prev)
        if is_major:
            print(f"  Event {i}: {reason}")
        prev = event
    
    # Test selection
    print("\nTesting screenshot selection...")
    selected = select_major_event_screenshots(events, screenshots, max_screenshots=10)
    print_selection_summary(len(screenshots), len(events), selected)
    
    print(f"\nSelected {len(selected)} out of {len(screenshots)} screenshots")
    print("\n✓ Screenshot selection works!")
    return True


def test_context_chunking():
    """Test context-aware chunking."""
    print("\n" + "="*70)
    print("TEST 4: Context-Aware Chunking")
    print("="*70)
    
    from app.ai.context_chunker import (
        estimate_tokens,
        chunk_steps_by_context,
        should_chunk_subtask
    )
    import json
    
    # Test token estimation
    test_text = "This is a test sentence to estimate tokens for LLM processing."
    tokens = estimate_tokens(test_text, "gpt-3.5-turbo")
    print(f"\nTest text: '{test_text}'")
    print(f"Estimated tokens: {tokens}")
    
    # Test chunking
    print("\nTesting step chunking...")
    fake_steps = []
    for i in range(50):
        fake_steps.append({
            "action_type": "click" if i % 10 == 0 else "type",
            "target": f"element_{i}",
            "value": f"test_value_{i}" * 5,  # Make it reasonably sized
            "timestamp": float(i),
        })
    
    # Chunk with small context to force chunking
    chunks = chunk_steps_by_context(fake_steps, max_tokens=2000, model="gpt-3.5-turbo")
    
    print(f"\nOriginal steps: {len(fake_steps)}")
    print(f"Chunks created: {len(chunks)}")
    for i, chunk in enumerate(chunks):
        chunk_text = json.dumps(chunk)
        chunk_tokens = estimate_tokens(chunk_text, "gpt-3.5-turbo")
        print(f"  Chunk {i+1}: {len(chunk)} steps, ~{chunk_tokens} tokens")
    
    print("\n✓ Context chunking works!")
    return True


def test_integration():
    """Test that all components can work together."""
    print("\n" + "="*70)
    print("TEST 5: Integration Test")
    print("="*70)
    
    from app.ai.llm_client import get_lm_model
    from app.ai.model_capabilities import get_model_capabilities
    from app.ai.performance_tracker import get_model_timeout
    
    # Get current model
    model = get_lm_model()
    print(f"\nCurrent model: {model}")
    
    # Get capabilities
    caps = get_model_capabilities(model)
    print(f"  Vision support: {'✓ Yes' if caps['supports_vision'] else '✗ No'}")
    print(f"  Max context: {caps['max_context_length']:,} tokens")
    
    # Get timeout
    timeout = get_model_timeout(model)
    print(f"  Recommended timeout: {timeout:.1f}s")
    
    print("\n✓ All components integrated successfully!")
    return True


def main():
    """Run all tests."""
    print("\n" + "="*70)
    print("PCOS LLM Optimization Test Suite")
    print("="*70)
    
    tests = [
        ("Model Capabilities", test_model_capabilities),
        ("Performance Tracking", test_performance_tracking),
        ("Screenshot Selection", test_screenshot_selection),
        ("Context Chunking", test_context_chunking),
        ("Integration", test_integration),
    ]
    
    passed = 0
    failed = 0
    
    for name, test_func in tests:
        try:
            if test_func():
                passed += 1
            else:
                failed += 1
                print(f"\n✗ {name} test failed")
        except Exception as e:
            failed += 1
            print(f"\n✗ {name} test failed with error: {e}")
            import traceback
            traceback.print_exc()
    
    # Summary
    print("\n" + "="*70)
    print("Test Summary")
    print("="*70)
    print(f"  Passed: {passed}/{len(tests)}")
    print(f"  Failed: {failed}/{len(tests)}")
    
    if failed == 0:
        print("\n🎉 All tests passed! Ready to process sessions.")
        return 0
    else:
        print(f"\n⚠️  {failed} test(s) failed. Check errors above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
