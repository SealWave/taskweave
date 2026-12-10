"""
BaseAgent — ReAct loop for all PCOS orchestrator agents.

Pattern: Think → (optionally) Tool Call → Think → ... → Final Result
All LLM calls go through LM Studio via app.ai.llm_client.get_client().
The client is created fresh per-call so runtime URL/model changes apply immediately.
"""
import json
import logging
import queue
import re
import os
import time as _time
import threading
from types import SimpleNamespace
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from app.ai.llm_client import get_client, get_lm_model
from app.ai.provider_compat import is_response_format_rejection
from openai import APITimeoutError, BadRequestError


@dataclass
class Tool:
    """A callable tool that an agent can invoke."""
    name: str
    description: str
    execute: Callable[[dict], Any]
    input_schema: dict = field(default_factory=dict)

    def schema_description(self) -> str:
        return f"Tool '{self.name}': {self.description}\nArgs schema: {json.dumps(self.input_schema)}"


class AgentError(Exception):
    pass


MODEL_TIMEOUT_MESSAGE = (
    "Agent model call timed out. Check that the selected model is loaded "
    "and reduce prompt size or context length."
)


class AgentCancelled(AgentError):
    """Cooperative cancellation requested by the owner of a run."""


def _tool_result_message(tool_name: str, tool_result: Any) -> str | list[dict[str, Any]]:
    """Build the next model message, allowing only trusted tool images.

    A tool may provide one ``_agent_image_data_url`` generated from a brokered,
    consent-approved screenshot. The data URL never appears in the regular text
    transcript, reasoning trace, or API response.
    """
    image_data_url = None
    public_result = tool_result
    if isinstance(tool_result, dict):
        public_result = dict(tool_result)
        image_data_url = public_result.pop("_agent_image_data_url", None)
    text = f"Tool '{tool_name}' result: {json.dumps(public_result)}"
    if image_data_url is None:
        return text
    if not isinstance(image_data_url, str) or not image_data_url.startswith("data:image/png;base64,"):
        return f"Tool '{tool_name}' result: {{\"error\": \"Tool returned an invalid visual observation\"}}"
    return [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": image_data_url}},
    ]


def _collect_streaming_completion(stream, cancel_check, remaining):
    """Aggregate an OpenAI-compatible stream and close it promptly on Stop."""
    stop_monitor = threading.Event()
    close_stream = getattr(stream, "close", None)

    def watch_cancellation():
        while not stop_monitor.wait(0.05):
            try:
                cancelled = cancel_check is not None and cancel_check()
            except Exception:
                cancelled = True
            if cancelled:
                if callable(close_stream):
                    try:
                        close_stream()
                    except Exception:
                        pass
                return

    monitor = threading.Thread(target=watch_cancellation,
                               name="pcos-agent-stream-stop", daemon=True)
    monitor.start()
    content: list[str] = []
    tool_calls: dict[int, dict[str, Any]] = {}
    usage = None
    try:
        for chunk in stream:
            if cancel_check is not None and cancel_check():
                raise AgentCancelled("Agent run stopped by owner")
            remaining()
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                usage = chunk_usage
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            delta = getattr(choices[0], "delta", None)
            text = getattr(delta, "content", None)
            if isinstance(text, str):
                content.append(text)
            for tool_delta in (getattr(delta, "tool_calls", None) or []):
                index = getattr(tool_delta, "index", None)
                if not isinstance(index, int) or index < 0:
                    index = len(tool_calls)
                accumulated = tool_calls.setdefault(index, {
                    "id": None, "type": "function",
                    "function": {"name": "", "arguments": ""},
                })
                call_id = getattr(tool_delta, "id", None)
                if isinstance(call_id, str):
                    accumulated["id"] = call_id
                call_type = getattr(tool_delta, "type", None)
                if isinstance(call_type, str):
                    accumulated["type"] = call_type
                function = getattr(tool_delta, "function", None)
                name = getattr(function, "name", None)
                arguments = getattr(function, "arguments", None)
                if isinstance(name, str):
                    accumulated["function"]["name"] += name
                if isinstance(arguments, str):
                    accumulated["function"]["arguments"] += arguments
    except Exception as exc:
        if cancel_check is not None and cancel_check():
            raise AgentCancelled("Agent run stopped by owner") from exc
        raise
    finally:
        stop_monitor.set()
        monitor.join(timeout=0.15)
        if callable(close_stream):
            try:
                close_stream()
            except Exception:
                pass
    if cancel_check is not None and cancel_check():
        raise AgentCancelled("Agent run stopped by owner")
    message = SimpleNamespace(content="".join(content),
                              tool_calls=[tool_calls[index] for index in sorted(tool_calls)] or None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def _create_completion_interruptibly(client, create, kwargs, cancel_check, remaining):
    """Make the HTTP request abortable even before streaming headers arrive."""
    result_queue: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=1)

    def request():
        try:
            result_queue.put(("response", create(**kwargs)))
        except BaseException as exc:
            result_queue.put(("error", exc))

    request_thread = threading.Thread(target=request, name="pcos-agent-http-request", daemon=True)
    request_thread.start()
    while True:
        try:
            if cancel_check is not None and cancel_check():
                client.close()
                request_thread.join(timeout=0.2)
                raise AgentCancelled("Agent run stopped by owner")
        except AgentCancelled:
            raise
        except Exception as exc:
            try:
                client.close()
            except Exception:
                pass
            raise AgentCancelled("Agent run stopped by owner") from exc
        try:
            kind, value = result_queue.get(timeout=0.05)
        except queue.Empty:
            remaining()
            continue
        if cancel_check is not None and cancel_check():
            if kind == "response":
                close = getattr(value, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
            try:
                client.close()
            except Exception:
                pass
            raise AgentCancelled("Agent run stopped by owner")
        if kind == "error":
            raise value
        return value


def _extract_json(raw: str) -> dict:
    """
    Extract JSON from LLM output that may be wrapped in markdown code fences.

    Local LLMs frequently respond with:
      ```json
      { ... }
      ```
    This function strips those fences before parsing, falling back to a
    standard json.loads() on the original string when no fence is found.

    Raises json.JSONDecodeError if JSON cannot be parsed.
    """
    # Strip leading/trailing whitespace first
    text = raw.strip()

    # Try to extract content from a code fence (```json ... ``` or ``` ... ```)
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", text, re.DOTALL)
    if fence_match:
        return json.loads(fence_match.group(1))

    # Local models sometimes append a stray bracket or explanatory token after
    # an otherwise valid object. Parse one complete JSON value rather than a
    # greedy regex that makes the whole response unparsable.
    decoder = json.JSONDecoder()
    for start, character in enumerate(text):
        if character not in "{[":
            continue
        try:
            candidate, _end = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict):
            return candidate

    # Last resort: parse the full raw string as-is
    return json.loads(text)


class BaseAgent:
    """
    ReAct-style agent loop.

    The LLM must output JSON in one of two forms:
      {"thought": "...", "tool_call": {"name": "tool_name", "args": {...}}}
      {"thought": "...", "result": {...}}

    Improvements over naive implementation:
      - Strips markdown code fences before json.loads() so local LLMs work reliably
      - Uses response_format=json_object when the model supports it (avoids fences)
      - Higher default max_iterations so complex pipelines have room to breathe
    """

    def __init__(
        self,
        name: str,
        system_prompt: str,
        tools: Optional[list[Tool]] = None,
        max_iterations: int = 10,
        temperature: float = 0.1,
        sse_callback: Optional[Callable[[dict], None]] = None,  # per-instance, never shared
        model_profile_id: str | None = None,
        model_profile=None,
        max_model_calls: int = 20,
        max_duration_seconds: float = 120,
        output_schema: dict | None = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        context_length: int | None = None,
        max_output_tokens: int | None = None,
    ):
        if max_model_calls < 1 or not 0 < max_duration_seconds <= 3600:
            raise ValueError("Agent budgets must be positive and duration at most 3600 seconds")
        if max_output_tokens is not None and not 1 <= max_output_tokens <= 16384:
            raise ValueError("Maximum output tokens must be between 1 and 16384")
        self.name = name
        self.system_prompt = system_prompt
        self.tools: dict[str, Tool] = {t.name: t for t in (tools or [])}
        self.max_iterations = max_iterations
        self.temperature = temperature
        self.sse_callback = sse_callback        # injected per instance — thread-safe
        self.model_profile_id = model_profile_id
        self.model_profile = model_profile
        self.reasoning_trace: list[dict] = []
        self.max_model_calls = max_model_calls
        self.max_duration_seconds = max_duration_seconds
        self.output_schema = output_schema
        self.cancel_check = cancel_check
        if context_length is None:
            if model_profile is not None:
                context_length = model_profile.context_length
            elif model_profile_id is not None:
                from app.ai.profiles import get_model_profile
                selected_profile = get_model_profile(model_profile_id)
                context_length = selected_profile.context_length if selected_profile else None
            else:
                from app.ai.llm_client import get_lm_context_length
                context_length = get_lm_context_length()
        self.context_length = context_length
        self.max_output_tokens = max_output_tokens
        self.model_call_count = 0
        self.usage_trace: list[dict] = []
        self.tool_call_counts: dict[str, int] = {}
        self.desktop_action_results: list[Any] = []

    def _emit(self, payload: dict) -> None:
        """Safely invoke sse_callback; log and swallow any exception."""
        if self.sse_callback is None:
            return
        try:
            self.sse_callback(payload)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "sse_callback raised in agent '%s': %s", self.name, exc
            )

    def _build_system_prompt(self) -> str:
        base = self.system_prompt
        if self.output_schema is not None:
            base += "\nYour final result must match this output contract:\n" + json.dumps(self.output_schema)
        if self.tools:
            tool_docs = "\n\n".join(t.schema_description() for t in self.tools.values())
            base += f"\n\nAvailable tools:\n{tool_docs}"
        base += (
            "\n\nOutput JSON in one of two forms:\n"
            '  {"thought": "your reasoning", "tool_call": {"name": "<tool>", "args": {...}}}\n'
            '  {"thought": "your reasoning", "result": { <final answer> }}\n'
            "Never output anything other than valid JSON. Do not wrap in markdown code fences."
        )
        return base

    def _check_cancelled(self) -> None:
        if self.cancel_check is not None and self.cancel_check():
            raise AgentCancelled("Agent run stopped by owner")

    def run(self, user_prompt: str) -> dict:
        """Run the ReAct loop. Returns the final result dict."""
        import time as _time
        # Fresh client + model on every run — picks up any runtime setting changes (Req 3.1, 3.4)
        if self.model_profile is not None:
            from app.ai.profiles import client_for_model_profile
            client, model = client_for_model_profile(self.model_profile)
        elif self.model_profile_id is None:
            client = get_client()
            model = get_lm_model()
        else:
            from app.ai.profiles import client_for_profile
            client, model = client_for_profile(self.model_profile_id)
        _start = _time.monotonic()
        self.model_call_count = 0
        # All retries must pass the coordinator's accounting and deadline checks.
        client.max_retries = 0

        def remaining():
            seconds = self.max_duration_seconds - (_time.monotonic() - _start)
            if seconds <= 0:
                raise AgentError("Agent elapsed-time budget exhausted")
            return seconds

        def model_call(json_format):
            self._check_cancelled()
            timeout = remaining()
            if self.model_call_count >= self.max_model_calls:
                raise AgentError("Agent model-call budget exhausted")
            self.model_call_count += 1
            options = {}
            if self.tools:
                options["tools"] = [
                    {"type": "function", "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema or {"type": "object", "properties": {}},
                    }}
                    for tool in self.tools.values()
                ]
                options["tool_choice"] = "auto"
            elif json_format:
                options["response_format"] = {"type": "json_object"}
            streaming = self.cancel_check is not None
            if streaming:
                options["stream"] = True
                options["stream_options"] = {"include_usage": True}
            call_started = _time.perf_counter()
            request_kwargs = {
                "model": model, "messages": messages, "temperature": self.temperature,
                "timeout": timeout, **options,
            }
            # Gemini 3 models can spend substantial time thinking before returning
            # even small structured plans. Keep their explicit reasoning effort
            # low for this action-oriented agent path; source/action validation
            # remains authoritative regardless of model output.
            if "generativelanguage.googleapis.com" in str(getattr(client, "base_url", "")):
                request_kwargs["reasoning_effort"] = "low"
            if self.max_output_tokens is not None:
                request_kwargs["max_tokens"] = self.max_output_tokens
            if self.cancel_check is not None:
                response = _create_completion_interruptibly(
                    client, client.chat.completions.create, request_kwargs,
                    self.cancel_check, remaining)
            else:
                response = client.chat.completions.create(**request_kwargs)
            if streaming:
                response = _collect_streaming_completion(response, self.cancel_check, remaining)
            latency_ms = int((_time.perf_counter() - call_started) * 1000)
            remaining()
            usage = getattr(response, "usage", None)
            def count(name):
                value = getattr(usage, name, None) if usage is not None else None
                return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
            record = {
                "call_index": self.model_call_count,
                "model": str(model),
                "input_tokens": count("prompt_tokens"),
                "output_tokens": count("completion_tokens"),
                "total_tokens": count("total_tokens"),
                "usage_available": usage is not None,
                "latency_ms": latency_ms,
                "output_tokens_per_second": (
                    round(output_tokens / (latency_ms / 1000), 2)
                    if (output_tokens := count("completion_tokens")) is not None and latency_ms > 0
                    else None
                ),
            }
            self.usage_trace.append(record)
            self._emit({"event": "agent_usage", "agent": self.name, **record})
            return response

        messages = [
            {"role": "system", "content": self._build_system_prompt()},
            {"role": "user",   "content": user_prompt},
        ]
        self.reasoning_trace = []   # reset per invocation — no shared state (Req 3.2)
        self.usage_trace = []
        self.tool_call_counts = {}
        self.desktop_action_results = []

        def estimate_tokens(value) -> int:
            # Approximate multilingual-safe character heuristic. Provider
            # token counts remain authoritative after a successful call.
            if isinstance(value, str):
                return max(1, (len(value) + 2) // 3)
            if isinstance(value, dict):
                return sum(estimate_tokens(k) + estimate_tokens(v) for k, v in value.items())
            if isinstance(value, list):
                return sum(estimate_tokens(item) for item in value)
            return 4

        def check_context_budget() -> None:
            if not self.context_length:
                return
            estimate = estimate_tokens(messages)
            self._emit({"event": "agent_context", "estimated_tokens": estimate,
                        "context_length": self.context_length,
                        "usage": round(estimate / self.context_length, 4),
                        "approximate": True})
            if estimate >= self.context_length * 0.95:
                raise AgentError("Estimated prompt is near or above the model context limit; shorten the task or reduce tool history")

        def execute_tool(tool_name: str, tool_args: Any) -> Any:
            if not isinstance(tool_args, dict):
                return {"error": "Tool arguments must be a JSON object"}
            if tool_name not in self.tools:
                return {"error": f"Unknown tool '{tool_name}'"}
            self.tool_call_counts[tool_name] = self.tool_call_counts.get(tool_name, 0) + 1
            try:
                self._check_cancelled()
                return self.tools[tool_name].execute(tool_args)
            except Exception as exc:
                return {"error": str(exc)}

        self._emit({"event": "agent_start", "agent": self.name})  # Req 1.3

        for iteration in range(self.max_iterations):
            self._check_cancelled()
            check_context_budget()
            try:
                # Several compatible servers reject response_format together
                # with native tools, so only request JSON mode without tools.
                response = model_call(not bool(self.tools))
            except AgentError:
                raise
            except BadRequestError as exc:
                # Only an explicit unsupported-format error permits this retry.
                if not is_response_format_rejection(exc):
                    raise AgentError("Agent model request rejected") from exc
                try:
                    response = model_call(False)
                except AgentError:
                    raise
                except APITimeoutError as e2:
                    raise AgentError(MODEL_TIMEOUT_MESSAGE) from e2
                except Exception as e2:
                    raise AgentError("Agent model call failed") from e2
            except APITimeoutError as exc:
                raise AgentError(MODEL_TIMEOUT_MESSAGE) from exc
            except Exception as exc:
                raise AgentError("Agent model call failed") from exc

            assistant_message = response.choices[0].message
            native_tool_calls = getattr(assistant_message, "tool_calls", None)
            if isinstance(native_tool_calls, (list, tuple)) and native_tool_calls:
                native_payload = []
                native_results = []
                for call_item in native_tool_calls:
                    function = call_item.get("function", {}) if isinstance(call_item, dict) else getattr(call_item, "function", None)
                    call_id = call_item.get("id") if isinstance(call_item, dict) else getattr(call_item, "id", None)
                    if isinstance(function, dict):
                        tool_name = function.get("name")
                        raw_args = function.get("arguments", "{}")
                    else:
                        tool_name = getattr(function, "name", None)
                        raw_args = getattr(function, "arguments", "{}")
                    if not isinstance(call_id, str) or not isinstance(tool_name, str):
                        raise AgentError("Agent model returned a malformed native tool call")
                    try:
                        tool_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except (TypeError, json.JSONDecodeError):
                        tool_args = None
                    result = execute_tool(tool_name, tool_args)
                    if tool_name == "desktop_control":
                        sequence_results = (result.pop("_desktop_action_results", None)
                                            if isinstance(result, dict) else None)
                        if isinstance(sequence_results, list):
                            self.desktop_action_results.extend(sequence_results)
                        else:
                            self.desktop_action_results.append(result)
                    native_payload.append({
                        "id": call_id,
                        "type": "function",
                        "function": {"name": tool_name, "arguments": json.dumps(tool_args) if isinstance(tool_args, dict) else str(raw_args)},
                    })
                    formatted = _tool_result_message(tool_name, result)
                    result_text = formatted[0]["text"] if isinstance(formatted, list) else formatted
                    native_results.append({"role": "tool", "tool_call_id": call_id, "content": result_text})
                    if isinstance(formatted, list):
                        native_results.append({"role": "user", "content": formatted})
                messages.append({
                    "role": "assistant",
                    "content": getattr(assistant_message, "content", None),
                    "tool_calls": native_payload,
                })
                messages.extend(native_results)
                continue

            raw_content = assistant_message.content

            try:
                parsed = _extract_json(raw_content)
            except json.JSONDecodeError:
                messages.append({"role": "assistant", "content": raw_content})
                messages.append({
                    "role": "user",
                    "content": (
                        "Your last response was not valid JSON. "
                        "Respond with a single raw JSON object only. "
                        "Do NOT use markdown code fences or any text outside the JSON."
                    ),
                })
                continue

            self.reasoning_trace.append({
                "iteration": iteration,
                "thought": parsed.get("thought", ""),
                "action": parsed.get("tool_call") or parsed.get("result"),
            })

            # Emit after every iteration (Req 1.2)
            self._emit({
                "event": "agent_step",
                "agent": self.name,
                "iteration": iteration,
                "thought": self.reasoning_trace[-1]["thought"],
                "action": self.reasoning_trace[-1]["action"],
            })

            if "tool_call" in parsed:
                tool_name = parsed["tool_call"].get("name")
                tool_args = parsed["tool_call"].get(
                    "args", parsed["tool_call"].get("arguments", {}))
                if isinstance(tool_name, str):
                    self.tool_call_counts[tool_name] = self.tool_call_counts.get(tool_name, 0) + 1

                if tool_name not in self.tools:
                    tool_result = {"error": f"Unknown tool '{tool_name}'"}
                else:
                    try:
                        self._check_cancelled()
                        tool_result = self.tools[tool_name].execute(tool_args)
                    except Exception as e:
                        tool_result = {"error": str(e)}
                if tool_name == "desktop_control":
                    sequence_results = (tool_result.pop("_desktop_action_results", None)
                                        if isinstance(tool_result, dict) else None)
                    if isinstance(sequence_results, list):
                        self.desktop_action_results.extend(sequence_results)
                    else:
                        self.desktop_action_results.append(tool_result)

                messages.append({"role": "assistant", "content": raw_content})
                messages.append({
                    "role": "user",
                    "content": _tool_result_message(tool_name, tool_result),
                })
                continue

            if "result" in parsed:
                duration_ms = int((_time.monotonic() - _start) * 1000)
                self._emit({
                    "event": "agent_done",
                    "agent": self.name,
                    "status": "completed",
                    "llm_calls": self.model_call_count,
                    "duration_ms": duration_ms,
                })
                return parsed["result"]

            # Model returned a bare result dict (no thought/result/tool_call wrapper)
            # e.g. {"steps": [...]} or {"nodes": [...]} — treat as implicit final answer
            if "tool_call" not in parsed and "thought" not in parsed:
                duration_ms = int((_time.monotonic() - _start) * 1000)
                self._emit({
                    "event": "agent_done",
                    "agent": self.name,
                    "status": "completed",
                    "llm_calls": self.model_call_count,
                    "duration_ms": duration_ms,
                })
                return parsed

            return parsed

        raise AgentError(
            f"Agent '{self.name}' exceeded max iterations ({self.max_iterations}). "
            f"Trace: {json.dumps(self.reasoning_trace[-3:])}"
        )

    def get_trace_json(self) -> str:
        return json.dumps(self.reasoning_trace, indent=2)
