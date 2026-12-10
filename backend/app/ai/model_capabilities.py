"""
Model capability detection and configuration.

Automatically detects:
- Vision support (multimodal image input)
- Context window size
- JSON output support
- Function calling support
"""

KNOWN_VISION_MODELS = {
    # OpenAI
    "gpt-4-vision-preview", "gpt-4o", "gpt-4o-mini", "gpt-4-turbo",
    "gpt-4-turbo-preview", "gpt-4-1106-vision-preview",
    # Gemini
    "gemini-1.5-pro", "gemini-1.5-flash", "gemini-pro-vision",
    "gemini-1.5-pro-latest", "gemini-1.5-flash-latest",
    # Claude
    "claude-3-opus", "claude-3-sonnet", "claude-3-haiku",
    "claude-3-5-sonnet",
    # Open source vision models
    "llava", "llava-v1.5", "llava-v1.6", "bakllava", "llava-llama3",
    "llava-phi3", "moondream", "cogvlm",
}

# Known context lengths for common models
KNOWN_CONTEXT_LENGTHS = {
    # OpenAI
    "gpt-4-turbo": 128000,
    "gpt-4o": 128000,
    "gpt-4o-mini": 128000,
    "gpt-4": 8192,
    "gpt-3.5-turbo": 16385,
    "gpt-3.5-turbo-16k": 16385,
    # Gemini
    "gemini-1.5-pro": 2000000,  # 2M tokens!
    "gemini-1.5-flash": 1000000,  # 1M tokens
    "gemini-pro": 32000,
    # Claude
    "claude-3-opus": 200000,
    "claude-3-sonnet": 200000,
    "claude-3-haiku": 200000,
    "claude-3-5-sonnet": 200000,
    # DeepSeek
    "deepseek-chat": 32000,
    "deepseek-coder": 16000,
    # Llama
    "llama-3.1-70b": 128000,
    "llama-3.1-8b": 128000,
    "llama-3-70b": 8192,
    "llama-3-8b": 8192,
    "llama-2-70b": 4096,
    "llama-2-13b": 4096,
    "llama-2-7b": 4096,
    # Mistral
    "mistral-large": 32000,
    "mistral-medium": 32000,
    "mistral-small": 32000,
    "mixtral-8x7b": 32000,
    # Qwen
    "qwen2.5-72b": 32768,
    "qwen2.5-32b": 32768,
    "qwen2.5-7b": 32768,
}


def model_supports_vision(model_name: str) -> bool:
    """
    Check if model supports multimodal (image) inputs.
    
    Args:
        model_name: Name of the model (e.g., "gpt-4o", "llava-v1.5")
    
    Returns:
        True if model can process images, False otherwise
    """
    if not model_name:
        return False
    
    model_lower = model_name.lower()
    
    # Exact match in known vision models
    if model_lower in [m.lower() for m in KNOWN_VISION_MODELS]:
        return True
    
    # Pattern matching for vision models
    vision_patterns = [
        "vision", "llava", "multimodal", "4o", 
        "gemini-1.5", "claude-3", "moondream", "cogvlm"
    ]
    
    return any(pattern in model_lower for pattern in vision_patterns)


def estimate_context_length(model_name: str) -> int:
    """
    Estimate context window size from model name.
    
    Args:
        model_name: Name of the model
    
    Returns:
        Estimated context length in tokens
    """
    # Try to read from config first
    from app.ai.llm_client import get_lm_context_length
    configured = get_lm_context_length()
    if configured:
        return configured
    
    if not model_name:
        return 4096  # Safe default
    
    model_lower = model_name.lower()
    
    # Check exact matches first
    for known_model, context_len in KNOWN_CONTEXT_LENGTHS.items():
        if known_model.lower() in model_lower:
            return context_len
    
    # Pattern-based estimation
    if "gpt-4-turbo" in model_lower or "gpt-4o" in model_lower:
        return 128000
    elif "gpt-4" in model_lower:
        return 8192
    elif "gpt-3.5" in model_lower:
        return 16385
    elif "gemini-1.5" in model_lower:
        return 1000000
    elif "gemini" in model_lower:
        return 32000
    elif "claude-3" in model_lower:
        return 200000
    elif "deepseek" in model_lower:
        return 32000
    elif "llama-3.1" in model_lower or "llama-3-1" in model_lower:
        return 128000
    elif "llama-3" in model_lower or "llama3" in model_lower:
        return 8192
    elif "llama-2" in model_lower or "llama2" in model_lower:
        return 4096
    elif "mistral" in model_lower or "mixtral" in model_lower:
        return 32000
    elif "qwen" in model_lower:
        return 32768
    elif "70b" in model_lower:
        return 32000  # Large models often have larger context
    elif "13b" in model_lower or "7b" in model_lower:
        return 8192
    elif "3b" in model_lower or "1b" in model_lower:
        return 4096  # Smaller models typically have smaller context
    
    # Default conservative estimate
    return 4096


def model_supports_json(model_name: str) -> bool:
    """
    Check if model supports structured JSON output.
    
    Most modern models support this, but some older ones don't.
    """
    if not model_name:
        return True  # Assume yes by default
    
    model_lower = model_name.lower()
    
    # Models known to NOT support JSON mode
    no_json_support = ["gpt-3.5-turbo-0301", "gpt-4-0314"]
    
    return not any(no_support in model_lower for no_support in no_json_support)


def model_supports_function_calling(model_name: str) -> bool:
    """
    Check if model supports native function calling.
    """
    if not model_name:
        return False
    
    model_lower = model_name.lower()
    
    # Models with native function calling
    function_calling_models = [
        "gpt-4", "gpt-3.5", "gemini", "claude-3",
        "mistral-large", "mistral-medium"
    ]
    
    return any(model in model_lower for model in function_calling_models)


def get_model_capabilities(model_name: str) -> dict:
    """
    Get complete capability profile for a model.
    
    Args:
        model_name: Name of the model
    
    Returns:
        Dictionary with capability flags and limits
    """
    return {
        "model_name": model_name,
        "supports_vision": model_supports_vision(model_name),
        "supports_json": model_supports_json(model_name),
        "supports_function_calling": model_supports_function_calling(model_name),
        "max_context_length": estimate_context_length(model_name),
    }


def print_model_capabilities(model_name: str) -> None:
    """Print a human-readable capability report."""
    caps = get_model_capabilities(model_name)
    
    print(f"\n{'='*60}")
    print(f"Model Capabilities: {model_name}")
    print(f"{'='*60}")
    print(f"  Vision Support:        {'✓ Yes' if caps['supports_vision'] else '✗ No'}")
    print(f"  JSON Output:           {'✓ Yes' if caps['supports_json'] else '✗ No'}")
    print(f"  Function Calling:      {'✓ Yes' if caps['supports_function_calling'] else '✗ No'}")
    print(f"  Max Context Length:    {caps['max_context_length']:,} tokens")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    # Test with various models
    test_models = [
        "gpt-4o",
        "gpt-3.5-turbo",
        "gemini-1.5-pro",
        "llava-v1.5",
        "llama-3.1-70b",
        "mistral-large",
        "llm/lfm2.5-1.2b-instruct",  # User's current model
    ]
    
    for model in test_models:
        print_model_capabilities(model)
