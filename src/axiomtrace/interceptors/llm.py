from __future__ import annotations

import time
from typing import Any, Optional

from axiomtrace.core import EventType

from .session import get_current_session

# We store references to original functions here so we can restore them
_original_openai_create:    Optional[Any] = None
_original_anthropic_create: Optional[Any] = None


# ──────────────────────────────────────────────────────────────────────
# OpenAI patching
# ──────────────────────────────────────────────────────────────────────

def patch_openai() -> bool:
    """
    Monkey-patch openai.chat.completions.create.

    Returns True if patching succeeded, False if openai is not installed.
    Call this once at application startup, before any agent runs.

    Usage:
        from axiomtrace.interceptors import patch_openai
        patch_openai()

        with TraceSession(agent_id="my-agent") as session:
            # This call is now automatically recorded
            response = openai.chat.completions.create(
                model="gpt-4o",
                messages=[{"role": "user", "content": "hello"}],
            )
    """
    global _original_openai_create

    try:
        import openai
    except ImportError:
        return False

    # Don't double-patch
    if _original_openai_create is not None:
        return True

    _original_openai_create = openai.chat.completions.create

    def patched_create(*args, **kwargs) -> Any:
        session = get_current_session()

        # No active session — call the real function unchanged
        if session is None:
            return _original_openai_create(*args, **kwargs)

        start = time.perf_counter()
        error = None
        response = None

        try:
            response = _original_openai_create(*args, **kwargs)
            return response
        except Exception as e:
            error = e
            raise
        finally:
            duration_ms = int((time.perf_counter() - start) * 1000)
            session.record_event(
                event_type=EventType.LLM_CALL,
                payload=_build_openai_payload(kwargs, response, error, duration_ms),
            )

    openai.chat.completions.create = patched_create
    return True


def unpatch_openai() -> None:
    """Restore the original openai.chat.completions.create. Used in tests."""
    global _original_openai_create
    if _original_openai_create is None:
        return
    try:
        import openai
        openai.chat.completions.create = _original_openai_create
        _original_openai_create = None
    except ImportError:
        pass


def _build_openai_payload(
    kwargs:      dict[str, Any],
    response:    Any,
    error:       Exception | None,
    duration_ms: int,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "provider":    "openai",
        "model":       kwargs.get("model", "unknown"),
        "duration_ms": duration_ms,
        "success":     error is None,
        "error":       str(error) if error is not None else None,
    }

    if response is not None:
        # Extract token usage from the response object
        usage = getattr(response, "usage", None)
        if usage:
            payload["prompt_tokens"]     = getattr(usage, "prompt_tokens", 0)
            payload["completion_tokens"] = getattr(usage, "completion_tokens", 0)
            payload["total_tokens"]      = getattr(usage, "total_tokens", 0)

        # Store a hash of the response content, not the content itself
        # Raw content goes to the content store in Phase 3
        choices = getattr(response, "choices", [])
        if choices:
            first = choices[0]
            msg   = getattr(first, "message", None)
            if msg:
                content = getattr(msg, "content", "") or ""
                import hashlib
                payload["response_hash"] = hashlib.sha256(
                    content.encode("utf-8")
                ).hexdigest()

    return payload


# ──────────────────────────────────────────────────────────────────────
# Anthropic patching
# ──────────────────────────────────────────────────────────────────────

def patch_anthropic() -> bool:
    """
    Monkey-patch anthropic.Anthropic().messages.create.

    Returns True if patching succeeded, False if anthropic is not installed.
    """
    global _original_anthropic_create

    try:
        import anthropic
    except ImportError:
        return False

    if _original_anthropic_create is not None:
        return True

    # Anthropic's client is instantiated per-call, so we patch at the class level
    original = anthropic.Anthropic.messages.__class__.create
    _original_anthropic_create = original

    def patched_create(self_inner, *args, **kwargs) -> Any:
        session = get_current_session()

        if session is None:
            return original(self_inner, *args, **kwargs)

        start = time.perf_counter()
        error = None
        response = None

        try:
            response = original(self_inner, *args, **kwargs)
            return response
        except Exception as e:
            error = e
            raise
        finally:
            duration_ms = int((time.perf_counter() - start) * 1000)
            session.record_event(
                event_type=EventType.LLM_CALL,
                payload=_build_anthropic_payload(kwargs, response, error, duration_ms),
            )

    anthropic.Anthropic.messages.__class__.create = patched_create
    return True


def unpatch_anthropic() -> None:
    """Restore the original Anthropic messages.create. Used in tests."""
    global _original_anthropic_create
    if _original_anthropic_create is None:
        return
    try:
        import anthropic
        anthropic.Anthropic.messages.__class__.create = _original_anthropic_create
        _original_anthropic_create = None
    except ImportError:
        pass


def _build_anthropic_payload(
    kwargs:      dict[str, Any],
    response:    Any,
    error:       Exception | None,
    duration_ms: int,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "provider":    "anthropic",
        "model":       kwargs.get("model", "unknown"),
        "duration_ms": duration_ms,
        "success":     error is None,
        "error":       str(error) if error is not None else None,
    }

    if response is not None:
        usage = getattr(response, "usage", None)
        if usage:
            payload["prompt_tokens"]     = getattr(usage, "input_tokens", 0)
            payload["completion_tokens"] = getattr(usage, "output_tokens", 0)

        content_blocks = getattr(response, "content", [])
        if content_blocks:
            text = "".join(
                getattr(b, "text", "") for b in content_blocks
            )
            import hashlib
            payload["response_hash"] = hashlib.sha256(
                text.encode("utf-8")
            ).hexdigest()

    return payload