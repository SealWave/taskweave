"""
Model performance tracker for adaptive timeout management.

Tracks response times for each model and adjusts timeouts dynamically.
"""
import time
import json
from pathlib import Path
from datetime import datetime

_PERF_FILE = Path.home() / ".pcos" / "model_performance.json"


class ModelPerformanceTracker:
    """Track and analyze model performance over time."""
    
    def __init__(self):
        self.stats = self._load_stats()
    
    def _load_stats(self) -> dict:
        """Load historical performance data from disk."""
        if _PERF_FILE.exists():
            try:
                data = json.loads(_PERF_FILE.read_text())
                # Validate structure
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, OSError) as e:
                print(f"Warning: Could not load performance stats: {e}")
        return {}
    
    def _save_stats(self):
        """Persist performance data to disk."""
        try:
            _PERF_FILE.parent.mkdir(parents=True, exist_ok=True)
            _PERF_FILE.write_text(json.dumps(self.stats, indent=2))
            _PERF_FILE.chmod(0o600)
        except OSError as e:
            print(f"Warning: Could not save performance stats: {e}")
    
    def record_call(
        self,
        model: str,
        duration_seconds: float,
        success: bool,
        token_count: int | None = None,
        error_type: str | None = None
    ):
        """
        Record a model call's performance.
        
        Args:
            model: Model name
            duration_seconds: How long the call took
            success: Whether the call succeeded
            token_count: Optional token count for the call
            error_type: Optional error classification if failed
        """
        if model not in self.stats:
            self.stats[model] = {
                "total_calls": 0,
                "successful_calls": 0,
                "failed_calls": 0,
                "total_duration": 0.0,
                "total_tokens": 0,
                "max_duration": 0.0,
                "min_duration": float('inf'),
                "avg_duration": 0.0,
                "avg_tokens_per_second": 0.0,
                "last_call_at": None,
                "error_counts": {},
            }
        
        stats = self.stats[model]
        stats["total_calls"] += 1
        stats["last_call_at"] = datetime.now().isoformat()
        
        if success:
            stats["successful_calls"] += 1
            stats["total_duration"] += duration_seconds
            stats["max_duration"] = max(stats["max_duration"], duration_seconds)
            stats["min_duration"] = min(stats["min_duration"], duration_seconds)
            stats["avg_duration"] = stats["total_duration"] / stats["successful_calls"]
            
            if token_count:
                stats["total_tokens"] += token_count
                if duration_seconds > 0:
                    tokens_per_sec = token_count / duration_seconds
                    # Running average
                    if stats["avg_tokens_per_second"] == 0:
                        stats["avg_tokens_per_second"] = tokens_per_sec
                    else:
                        stats["avg_tokens_per_second"] = (
                            stats["avg_tokens_per_second"] * 0.9 + tokens_per_sec * 0.1
                        )
        else:
            stats["failed_calls"] += 1
            if error_type:
                error_counts = stats["error_counts"]
                error_counts[error_type] = error_counts.get(error_type, 0) + 1
        
        self._save_stats()
    
    def get_recommended_timeout(self, model: str) -> float:
        """
        Calculate appropriate timeout for this model based on history.
        
        Args:
            model: Model name
        
        Returns:
            Recommended timeout in seconds
        """
        if model not in self.stats:
            return 300.0  # Default 5 minutes for unknown models
        
        stats = self.stats[model]
        
        # Need at least 3 successful calls to make a recommendation
        if stats["successful_calls"] < 3:
            return 300.0
        
        avg = stats["avg_duration"]
        max_seen = stats["max_duration"]
        
        # Strategy: Use the larger of:
        # - 3x average (handles normal variation)
        # - 1.5x max seen (handles outliers)
        # - Minimum 30 seconds (for fast models)
        recommended = max(
            avg * 3.0,
            max_seen * 1.5,
            30.0
        )
        
        # Cap at 10 minutes (very slow models or stuck calls)
        recommended = min(recommended, 600.0)
        
        return recommended
    
    def get_estimated_duration(self, model: str) -> float | None:
        """
        Get estimated duration for the next call.
        
        Returns None if no history available.
        """
        if model not in self.stats:
            return None
        
        stats = self.stats[model]
        if stats["successful_calls"] < 1:
            return None
        
        return stats["avg_duration"]
    
    def get_model_stats(self, model: str) -> dict | None:
        """Get complete stats for a model."""
        return self.stats.get(model)
    
    def get_all_models(self) -> list[str]:
        """Get list of all tracked models."""
        return list(self.stats.keys())
    
    def print_stats(self, model: str | None = None):
        """Print performance statistics."""
        if model:
            models = [model] if model in self.stats else []
        else:
            models = self.get_all_models()
        
        if not models:
            print("No performance data available.")
            return
        
        for model_name in models:
            stats = self.stats[model_name]
            print(f"\n{'='*70}")
            print(f"Performance Stats: {model_name}")
            print(f"{'='*70}")
            print(f"  Total Calls:          {stats['total_calls']}")
            print(f"  Successful:           {stats['successful_calls']} "
                  f"({stats['successful_calls']/stats['total_calls']*100:.1f}%)")
            print(f"  Failed:               {stats['failed_calls']}")
            
            if stats['successful_calls'] > 0:
                print(f"  Average Duration:     {stats['avg_duration']:.2f}s")
                print(f"  Min Duration:         {stats['min_duration']:.2f}s")
                print(f"  Max Duration:         {stats['max_duration']:.2f}s")
                print(f"  Recommended Timeout:  {self.get_recommended_timeout(model_name):.1f}s")
                
                if stats['avg_tokens_per_second'] > 0:
                    print(f"  Avg Tokens/Second:    {stats['avg_tokens_per_second']:.1f}")
            
            if stats['error_counts']:
                print(f"  Error Types:")
                for error_type, count in stats['error_counts'].items():
                    print(f"    - {error_type}: {count}")
            
            print(f"  Last Call:            {stats['last_call_at']}")
            print(f"{'='*70}")


# Global singleton tracker
_tracker = ModelPerformanceTracker()


def track_model_call(
    model: str,
    duration: float,
    success: bool,
    token_count: int | None = None,
    error_type: str | None = None
):
    """
    Record a model call for performance tracking.
    
    Args:
        model: Model name
        duration: Call duration in seconds
        success: Whether call succeeded
        token_count: Optional token count
        error_type: Optional error classification
    """
    _tracker.record_call(model, duration, success, token_count, error_type)


def get_model_timeout(model: str) -> float:
    """
    Get recommended timeout for a model based on historical performance.
    
    Args:
        model: Model name
    
    Returns:
        Recommended timeout in seconds
    """
    return _tracker.get_recommended_timeout(model)


def get_estimated_duration(model: str) -> float | None:
    """
    Get estimated duration for next call to this model.
    
    Returns None if no history available.
    """
    return _tracker.get_estimated_duration(model)


def get_model_stats(model: str) -> dict | None:
    """Get performance statistics for a model."""
    return _tracker.get_model_stats(model)


def print_all_stats():
    """Print performance statistics for all tracked models."""
    _tracker.print_stats()


def print_model_stats(model: str):
    """Print performance statistics for a specific model."""
    _tracker.print_stats(model)


if __name__ == "__main__":
    # Demo usage
    print("Model Performance Tracker Demo\n")
    
    # Simulate some calls
    test_model = "llm/lfm2.5-1.2b-instruct"
    
    print("Simulating model calls...")
    for i in range(5):
        # Simulate varying durations
        duration = 2.0 + i * 0.5
        track_model_call(test_model, duration, success=True, token_count=500)
        time.sleep(0.1)
    
    # Show stats
    print_model_stats(test_model)
    
    # Show recommendation
    timeout = get_model_timeout(test_model)
    estimate = get_estimated_duration(test_model)
    
    print(f"\nRecommendations:")
    print(f"  Next call will take approximately: {estimate:.1f}s")
    print(f"  Use timeout of: {timeout:.1f}s")
