"""
Phase 2 test suite.
Run with: $env:PYTHONPATH="src"; pytest tests/unit/test_phase2.py -v
"""

import asyncio
from uuid import uuid4

import pytest

from axiomtrace.core import EventType, RecordStatus
from axiomtrace.interceptors import (
    TraceSession,
    get_current_session,
    traced_tool,
)


# ── TraceSession tests ────────────────────────────────────────────────────────

class TestTraceSession:

    def test_session_creates_run_start_and_run_end(self):
        with TraceSession(agent_id="test-agent") as session:
            pass

        records = session.records()
        assert len(records) == 2
        assert records[0].event_type == EventType.RUN_START
        assert records[-1].event_type == EventType.RUN_END

    def test_run_end_has_success_status(self):
        with TraceSession(agent_id="test-agent") as session:
            pass

        end_record = session.records()[-1]
        assert end_record.payload["status"] == "success"

    def test_session_records_error_on_exception(self):
        with pytest.raises(ValueError):
            with TraceSession(agent_id="test-agent") as session:
                raise ValueError("something went wrong")

        records = session.records()
        last = records[-1]
        assert last.event_type == EventType.ERROR
        assert last.payload["status"] == "error"
        assert "something went wrong" in last.payload["error_message"]

    def test_session_does_not_suppress_exception(self):
        with pytest.raises(RuntimeError):
            with TraceSession(agent_id="test-agent"):
                raise RuntimeError("should propagate")

    def test_session_assigns_run_id(self):
        fixed_id = uuid4()
        with TraceSession(agent_id="test-agent", run_id=fixed_id) as session:
            pass
        assert session.run_id == fixed_id

    def test_all_records_share_run_id(self):
        with TraceSession(agent_id="test-agent") as session:
            session.record_event(EventType.TOOL_CALL, {"tool": "x"})
            session.record_event(EventType.LLM_CALL,  {"model": "y"})

        run_id = session.run_id
        for r in session.records():
            assert r.run_id == run_id

    def test_all_records_use_agent_id(self):
        with TraceSession(agent_id="my-agent") as session:
            session.record_event(EventType.TOOL_CALL, {"tool": "x"})

        for r in session.records():
            assert r.agent_id == "my-agent"

    def test_sequence_numbers_are_correct(self):
        with TraceSession(agent_id="test-agent") as session:
            session.record_event(EventType.TOOL_CALL, {})
            session.record_event(EventType.LLM_CALL,  {})

        for i, r in enumerate(session.records()):
            assert r.sequence_num == i

    def test_chain_verifies_after_session(self):
        with TraceSession(agent_id="test-agent") as session:
            session.record_event(EventType.TOOL_CALL, {"tool": "search"})
            session.record_event(EventType.LLM_CALL,  {"model": "gpt-4o"})

        result = session.verify()
        assert result.chain_intact is True

    def test_context_var_is_set_inside_session(self):
        with TraceSession(agent_id="test-agent"):
            assert get_current_session() is not None

    def test_context_var_is_cleared_after_session(self):
        with TraceSession(agent_id="test-agent"):
            pass
        assert get_current_session() is None

    def test_context_var_is_cleared_after_exception(self):
        with pytest.raises(ValueError):
            with TraceSession(agent_id="test-agent"):
                raise ValueError("boom")
        assert get_current_session() is None

    def test_metadata_stored_in_run_start(self):
        meta = {"environment": "production", "version": "1.0"}
        with TraceSession(agent_id="test-agent", metadata=meta) as session:
            pass

        start_record = session.records()[0]
        assert start_record.payload["metadata"] == meta


# ── @traced_tool tests ────────────────────────────────────────────────────────

class TestTracedTool:

    def test_tool_records_tool_call_event(self):
        @traced_tool
        def my_tool(query: str) -> str:
            return f"result for {query}"

        with TraceSession(agent_id="test-agent") as session:
            my_tool("test query")

        tool_records = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ]
        assert len(tool_records) == 1

    def test_tool_records_function_name(self):
        @traced_tool
        def web_search(query: str) -> str:
            return "results"

        with TraceSession(agent_id="test-agent") as session:
            web_search("supply chain")

        tool_record = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ][0]
        assert tool_record.payload["tool_name"] == "web_search"

    def test_tool_records_inputs(self):
        @traced_tool
        def calculator(a: int, b: int) -> int:
            return a + b

        with TraceSession(agent_id="test-agent") as session:
            calculator(3, 4)

        tool_record = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ][0]
        assert tool_record.payload["inputs"]["a"] == 3
        assert tool_record.payload["inputs"]["b"] == 4

    def test_tool_records_output(self):
        @traced_tool
        def add(a: int, b: int) -> int:
            return a + b

        with TraceSession(agent_id="test-agent") as session:
            result = add(10, 20)

        assert result == 30
        tool_record = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ][0]
        assert tool_record.payload["output"] == 30

    def test_tool_records_success_true_on_success(self):
        @traced_tool
        def good_tool() -> str:
            return "ok"

        with TraceSession(agent_id="test-agent") as session:
            good_tool()

        tool_record = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ][0]
        assert tool_record.payload["success"] is True
        assert tool_record.payload["error"] is None

    def test_tool_records_error_on_exception(self):
        @traced_tool
        def bad_tool() -> str:
            raise ValueError("tool failed")

        with pytest.raises(ValueError):
            with TraceSession(agent_id="test-agent") as session:
                bad_tool()

        tool_record = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ][0]
        assert tool_record.payload["success"] is False
        assert "tool failed" in tool_record.payload["error"]

    def test_tool_still_raises_exception(self):
        @traced_tool
        def exploding_tool():
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            with TraceSession(agent_id="test-agent"):
                exploding_tool()

    def test_tool_outside_session_runs_normally(self):
        @traced_tool
        def simple(x: int) -> int:
            return x * 2

        # No TraceSession active — should just work
        result = simple(5)
        assert result == 10

    def test_tool_preserves_function_name(self):
        @traced_tool
        def my_named_function():
            pass

        assert my_named_function.__name__ == "my_named_function"

    def test_tool_records_duration(self):
        @traced_tool
        def slow_tool() -> str:
            return "done"

        with TraceSession(agent_id="test-agent") as session:
            slow_tool()

        tool_record = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ][0]
        assert "duration_ms" in tool_record.payload
        assert tool_record.payload["duration_ms"] >= 0

    def test_multiple_tools_all_recorded(self):
        @traced_tool
        def tool_a() -> str:
            return "a"

        @traced_tool
        def tool_b() -> str:
            return "b"

        @traced_tool
        def tool_c() -> str:
            return "c"

        with TraceSession(agent_id="test-agent") as session:
            tool_a()
            tool_b()
            tool_c()

        tool_records = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ]
        assert len(tool_records) == 3
        names = [r.payload["tool_name"] for r in tool_records]
        assert names == ["tool_a", "tool_b", "tool_c"]

    def test_async_tool_is_recorded(self):
        @traced_tool
        async def async_search(query: str) -> str:
            return f"async result: {query}"

        async def run():
            with TraceSession(agent_id="test-agent") as session:
                result = await async_search("test")
            return session

        session = asyncio.run(run())
        tool_records = [
            r for r in session.records()
            if r.event_type == EventType.TOOL_CALL
        ]
        assert len(tool_records) == 1
        assert tool_records[0].payload["tool_name"] == "async_search"

    def test_chain_is_valid_after_tool_calls(self):
        @traced_tool
        def search(q: str) -> str:
            return "results"

        @traced_tool
        def summarize(text: str) -> str:
            return "summary"

        with TraceSession(agent_id="test-agent") as session:
            search("query")
            summarize("some text")

        result = session.verify()
        assert result.chain_intact is True

    def test_full_run_record_order(self):
        @traced_tool
        def fetch() -> str:
            return "data"

        with TraceSession(agent_id="test-agent") as session:
            fetch()

        records = session.records()
        types = [r.event_type for r in records]
        assert types == [EventType.RUN_START, EventType.TOOL_CALL, EventType.RUN_END]