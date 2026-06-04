from __future__ import annotations

import asyncio
import functools
import time
from typing import Any, Callable

from axiomtrace.core import EventType

from .session import get_current_session


def traced_tool(func: Callable) -> Callable:
    """
    Decorator that records every call to a function as a TOOL_CALL
    provenance event in the current TraceSession.

    If no TraceSession is active, the function runs normally with no
    recording. This means @traced_tool never breaks existing code.

    Works on both regular (sync) and async functions.

    Usage:
        @traced_tool
        def web_search(query: str) -> str:
            return "some result"

        @traced_tool
        async def fetch_data(url: str) -> dict:
            ...

        # Inside a TraceSession, calls are automatically recorded:
        with TraceSession(agent_id="my-agent") as session:
            result = web_search("supply chain risk")
            # A TOOL_CALL record now exists in session.records()
    """
    if asyncio.iscoroutinefunction(func):
        return _async_wrapper(func)
    return _sync_wrapper(func)


def _sync_wrapper(func: Callable) -> Callable:
    """Wraps a regular (synchronous) function."""

    @functools.wraps(func)   # preserves the original function's name and docstring
    def wrapper(*args, **kwargs) -> Any:
        session = get_current_session()

        # No active session — just run the function normally
        if session is None:
            return func(*args, **kwargs)

        # Capture inputs
        inputs = _serialize_args(func, args, kwargs)
        start  = time.perf_counter()
        error  = None
        output = None

        try:
            output = func(*args, **kwargs)
            return output
        except Exception as e:
            error = e
            raise
        finally:
            # This block runs whether the function succeeded or raised
            duration_ms = int((time.perf_counter() - start) * 1000)
            session.record_event(
                event_type=EventType.TOOL_CALL,
                payload=_build_payload(func, inputs, output, error, duration_ms),
            )

    return wrapper


def _async_wrapper(func: Callable) -> Callable:
    """Wraps an async function."""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs) -> Any:
        session = get_current_session()

        if session is None:
            return await func(*args, **kwargs)

        inputs = _serialize_args(func, args, kwargs)
        start  = time.perf_counter()
        error  = None
        output = None

        try:
            output = await func(*args, **kwargs)
            return output
        except Exception as e:
            error = e
            raise
        finally:
            duration_ms = int((time.perf_counter() - start) * 1000)
            session.record_event(
                event_type=EventType.TOOL_CALL,
                payload=_build_payload(func, inputs, output, error, duration_ms),
            )

    return wrapper


def _serialize_args(func: Callable, args: tuple, kwargs: dict) -> dict[str, Any]:
    """
    Turn positional and keyword arguments into a dict.

    We use the function's parameter names to label positional args.
    If we can't (e.g. *args functions), we fall back to a list.
    """
    import inspect
    try:
        sig    = inspect.signature(func)
        bound  = sig.bind(*args, **kwargs)
        bound.apply_defaults()
        # Convert to plain dict, making values JSON-safe
        return {k: _make_serializable(v) for k, v in bound.arguments.items()}
    except Exception:
        return {
            "args":   [_make_serializable(a) for a in args],
            "kwargs": {k: _make_serializable(v) for k, v in kwargs.items()},
        }


def _build_payload(
    func:        Callable,
    inputs:      dict[str, Any],
    output:      Any,
    error:       Exception | None,
    duration_ms: int,
) -> dict[str, Any]:
    """Build the payload dict for a TOOL_CALL record."""
    return {
        "tool_name":   func.__name__,
        "tool_module": func.__module__,
        "inputs":      inputs,
        "output":      _make_serializable(output) if error is None else None,
        "success":     error is None,
        "error":       str(error) if error is not None else None,
        "duration_ms": duration_ms,
    }


def _make_serializable(value: Any) -> Any:
    """
    Convert a value to something JSON-safe.

    We keep primitive types as-is. For everything else we convert to
    string. This is intentionally simple — Phase 3 will add a proper
    content store for large outputs.
    """
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_make_serializable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _make_serializable(v) for k, v in value.items()}
    # Everything else — dataclasses, Pydantic models, custom objects
    try:
        return str(value)
    except Exception:
        return "<unserializable>"