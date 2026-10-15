"""Unit tests for tool-call reporting and worker-to-tool assignment."""

from types import SimpleNamespace

from src.api.routes.chat import _tool_call_from_output
from src.tools.tool_loader import get_tools_for_worker


def test_rag_worker_output_reports_search_tool_with_source_count():
    call = _tool_call_from_output(
        "it_rag", {"rag_answer": "Use VPN", "rag_context": [{}, {}]}, "How do I use VPN?"
    )

    assert call == {
        "tool": "search_it_policies",
        "args": {"query": "How do I use VPN?"},
        "status": "success",
        "summary": "2 source(s) retrieved",
    }


def test_rag_worker_without_context_is_not_reported_as_tool_call():
    assert _tool_call_from_output("it_rag", {"rag_answer": ""}, "hello") is None


def test_executed_action_reports_success_with_result_and_args():
    output = {
        "execution_result": {
            "status": "executed",
            "action_type": "create_it_service_ticket",
            "args": {"title": "Laptop", "priority": 2},
            "result": "TK-1234",
        }
    }

    call = _tool_call_from_output("execute", output, "query")

    assert call == {
        "tool": "create_it_service_ticket",
        "args": {"title": "Laptop", "priority": "2"},
        "status": "success",
        "summary": "TK-1234",
    }


def test_failed_action_reports_failure_with_error_summary():
    output = {
        "execution_result": {
            "status": "failed",
            "action_type": "send_security_alert_email",
            "error": "No MCP tool available",
        }
    }

    call = _tool_call_from_output("execute", output, "query")

    assert call is not None
    assert call["status"] == "failed"
    assert call["summary"] == "No MCP tool available"


def test_no_action_and_other_nodes_are_not_tool_calls():
    no_action = {"execution_result": {"status": "no_action"}}

    assert _tool_call_from_output("execute", no_action, "q") is None
    assert _tool_call_from_output("triage", {"issue_category": "vpn"}, "q") is None


def test_worker_tools_are_limited_to_assigned_names():
    mcp_tools = [
        SimpleNamespace(name="create_it_service_ticket"),
        SimpleNamespace(name="send_security_alert_email"),
        SimpleNamespace(name="unrelated_tool"),
    ]
    rag_tool = SimpleNamespace(name="search_it_policies")

    execute_names = [t.name for t in get_tools_for_worker("execute", mcp_tools, rag_tool)]
    rag_names = [t.name for t in get_tools_for_worker("it_rag", mcp_tools, rag_tool)]
    triage_names = [t.name for t in get_tools_for_worker("triage", mcp_tools, rag_tool)]

    assert execute_names == ["create_it_service_ticket", "send_security_alert_email"]
    assert rag_names == ["search_it_policies"]
    assert triage_names == []
