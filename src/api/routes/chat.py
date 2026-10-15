"""Synchronous and streamed IT Helpdesk chat routes."""

import asyncio
import json
import time
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from src.api.models.chat import ITHelpdeskResponse, ITQueryRequest
from src.api.models.streaming import (
    ContentDeltaEvent,
    ErrorEvent,
    GenerationCompletedEvent,
    NodeEndEvent,
    NodeStartEvent,
    ToolResultEvent,
)
from src.core.config import get_settings
from src.core.dependencies import (
    build_checkpoint_run_id,
    build_workflow_config,
    get_container,
    get_request_user_id,
    resolve_workflow_thread_id,
)
from src.core.observability.logging import get_logger
from src.memory.models import ConversationEntry

logger = get_logger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


def _tool_call_from_output(
    node_name: str, node_output: dict[str, Any], user_query: str
) -> dict[str, Any] | None:
    """Describe the tool a worker node used, or None if it used none."""
    if node_name == "it_rag" and "rag_context" in node_output:
        sources = len(node_output.get("rag_context") or [])
        return {
            "tool": "search_it_policies",
            "args": {"query": user_query},
            "status": "success",
            "summary": f"{sources} source(s) retrieved",
        }

    execution = node_output.get("execution_result")
    if node_name == "execute" and isinstance(execution, dict) and execution.get("action_type"):
        executed = execution.get("status") == "executed"
        summary = execution.get("result") if executed else execution.get("error")
        return {
            "tool": execution["action_type"],
            "args": {key: str(value) for key, value in (execution.get("args") or {}).items()},
            "status": "success" if executed else "failed",
            "summary": str(summary or ""),
        }
    return None


def _serialize_for_log(value) -> str:
    """Serialize nested LangGraph values for local workflow diagnostics."""
    return json.dumps(value, ensure_ascii=False, default=str)


def _state_for_log(value):
    """Drop the growing per-thread lists (events, messages) from node logs."""
    if isinstance(value, dict):
        return {key: item for key, item in value.items() if key not in {"events", "messages"}}
    return value


@router.post("/message/sync", response_model=ITHelpdeskResponse)
async def send_message_sync(
    request: ITQueryRequest,
    http_request: Request,
    x_user_id: str | None = Header(
        None,
        alias="X-User-ID",
        description="User identity for workflow isolation",
    ),
):
    """Process an IT helpdesk query synchronously (blocking).

    This endpoint waits for the full workflow to complete before returning.
    Waits for the full workflow and returns its RAG, action and HIL state.
    """
    container = get_container()
    user_id = x_user_id or get_request_user_id(http_request)

    # Resolve thread ID
    base_thread_id = request.thread_id or str(uuid4())
    thread_id = resolve_workflow_thread_id(user_id=user_id, thread_id=base_thread_id)
    run_id = build_checkpoint_run_id(thread_id)

    config = build_workflow_config(
        container,
        get_settings(),
        run_id,
        user_id=user_id,
        user_name=request.user_name,
    )

    initial_state = {
        "user_query": request.user_query,
        "user_id": user_id,
        "user_name": request.user_name,
        "thread_id": thread_id,
        "messages": [],
    }

    workflow = container.compiled_workflow
    try:
        result = await asyncio.wait_for(
            workflow.ainvoke(initial_state, config=config),
            timeout=get_settings().request_timeout_seconds,
        )
    except TimeoutError as exc:
        logger.warning("sync_request_timeout", thread_id=thread_id)
        raise HTTPException(
            status_code=504,
            detail="The request took too long to complete. Please try again.",
        ) from exc

    # Store conversation in short-term memory for history persistence
    short_term = container.short_term_memory
    try:
        await short_term.add_entry(
            thread_id,
            ConversationEntry(
                role="user",
                content=request.user_query,
            ),
        )
        response_content = result.get("draft_response") or result.get("rag_answer") or ""
        if response_content:
            await short_term.add_entry(
                thread_id,
                ConversationEntry(
                    role="assistant",
                    content=str(response_content),
                ),
            )
    except Exception as e:
        logger.warning("short_term_memory_store_failed", error=str(e))

    # Determine status
    if result.get("errors"):
        status = "ERROR"
    elif result.get("proposed_action") and not result.get("action_approved"):
        status = "AWAITING_APPROVAL"
    else:
        status = "COMPLETED"

    return ITHelpdeskResponse(
        thread_id=thread_id,
        user_query=request.user_query,
        draft_response=result.get("draft_response"),
        rag_answer=result.get("rag_answer"),
        rag_context=result.get("rag_context", []),
        issue_category=result.get("issue_category"),
        priority=result.get("priority"),
        proposed_action=result.get("proposed_action"),
        execution_result=result.get("execution_result"),
        status=status,
    )


@router.post("/stream")
async def send_message_stream(
    request: ITQueryRequest,
    http_request: Request,
    x_user_id: str | None = Header(
        None,
        alias="X-User-ID",
        description="User identity for workflow isolation",
    ),
):
    """Process an IT query with real-time SSE streaming.

    Uses LangGraph's debug stream to emit task-start and task-result events,
    plus response content and workflow metadata, as SSE events.
    """
    container = get_container()
    user_id = x_user_id or get_request_user_id(http_request)

    # Resolve thread ID
    base_thread_id = request.thread_id or str(uuid4())
    thread_id = resolve_workflow_thread_id(user_id=user_id, thread_id=base_thread_id)

    # Use thread continuation if a thread_id was explicitly provided (multi-turn)
    thread_continuation = request.thread_id is not None
    run_id = build_checkpoint_run_id(thread_id, thread_continuation=thread_continuation)

    config = build_workflow_config(
        container,
        get_settings(),
        run_id,
        user_id=user_id,
        user_name=request.user_name,
    )

    # Load previous conversation messages for multi-turn context
    previous_messages = []
    if thread_continuation:
        try:
            history = await container.short_term_memory.get_history(thread_id, limit=10)
            for entry in history:
                previous_messages.append(
                    {
                        "role": entry.role,
                        "content": entry.content,
                    }
                )
        except Exception as e:
            logger.warning("failed_to_load_previous_messages", error=str(e))

    logger.info(
        "chat_history_loaded_for_workflow",
        user_id=user_id,
        thread_id=thread_id,
        message_count=len(previous_messages),
        messages=_serialize_for_log(previous_messages),
    )

    initial_state = {
        "user_query": request.user_query,
        "user_id": user_id,
        "user_name": request.user_name,
        "thread_id": thread_id,
        "messages": previous_messages,
    }
    logger.info(
        "agent_workflow_input",
        user_id=user_id,
        thread_id=thread_id,
        input_state=_serialize_for_log(initial_state),
    )

    async def event_stream():
        seq_num = 0
        try:
            workflow = container.compiled_workflow

            # Collect state from streaming to send metadata at the end
            collected_rag_context = []
            collected_category = ""
            collected_priority = ""
            collected_proposed_action = None
            collected_final_content = ""  # Track the actual final response content
            workflow_errors: list[str] = []
            collected_tool_calls: list[dict[str, Any]] = []

            task_started_at: dict[str, float] = {}
            async for chunk in workflow.astream(
                initial_state,
                config,
                stream_mode="debug",
            ):
                if not isinstance(chunk, dict):
                    continue

                event_type = chunk.get("type")
                payload = chunk.get("payload", {})
                if not isinstance(payload, dict):
                    continue

                task_id = str(payload.get("id", ""))
                node_name = str(payload.get("name", "unknown"))

                if event_type == "task":
                    task_started_at[task_id] = time.perf_counter()
                    logger.info(
                        "agent_node_started",
                        node_name=node_name,
                        task_id=task_id,
                        node_input=_serialize_for_log(_state_for_log(payload.get("input", {}))),
                    )
                    event = NodeStartEvent(
                        thread_id=thread_id,
                        seq_num=seq_num,
                        node_name=node_name,
                    ).model_dump()
                    yield f"data: {json.dumps(event)}\n\n"
                    seq_num += 1
                    continue

                if event_type != "task_result":
                    continue

                if payload.get("error"):
                    raise RuntimeError(str(payload["error"]))

                node_output = payload.get("result", {})
                started_at = task_started_at.pop(task_id, time.perf_counter())
                duration_ms = (time.perf_counter() - started_at) * 1000
                logger.info(
                    "agent_node_completed",
                    node_name=node_name,
                    task_id=task_id,
                    duration_ms=round(duration_ms, 2),
                    node_output=_serialize_for_log(_state_for_log(node_output)),
                )
                if isinstance(node_output, dict):
                    node_errors = node_output.get("errors", [])
                    if node_errors:
                        workflow_errors.extend(str(error) for error in node_errors)

                    if node_output.get("rag_context"):
                        collected_rag_context = node_output["rag_context"]
                    if "issue_category" in node_output:
                        collected_category = node_output["issue_category"]
                    if "priority" in node_output:
                        collected_priority = node_output["priority"]
                    if "proposed_action" in node_output:
                        collected_proposed_action = node_output["proposed_action"]

                    tool_call = _tool_call_from_output(node_name, node_output, request.user_query)
                    if tool_call:
                        collected_tool_calls.append(tool_call)
                        event = ToolResultEvent(
                            thread_id=thread_id,
                            seq_num=seq_num,
                            tool_name=tool_call["tool"],
                            result=tool_call["summary"],
                            data={"status": tool_call["status"], "args": tool_call["args"]},
                        ).model_dump()
                        yield f"data: {json.dumps(event)}\n\n"
                        seq_num += 1

                    for content_key in ("rag_answer", "draft_response", "final_response"):
                        content_value = node_output.get(content_key)
                        if content_value:
                            collected_final_content = str(content_value)
                            event = ContentDeltaEvent(
                                thread_id=thread_id,
                                seq_num=seq_num,
                                content=collected_final_content,
                            ).model_dump()
                            yield f"data: {json.dumps(event)}\n\n"
                            seq_num += 1

                    if not collected_final_content:
                        for message in node_output.get("messages", []):
                            message_type = getattr(message, "type", "")
                            if isinstance(message, dict):
                                message_type = message.get("type", message.get("role", ""))
                            if message_type not in {"ai", "assistant"}:
                                continue
                            content = getattr(message, "content", None)
                            if isinstance(message, dict):
                                content = message.get("content")
                            if isinstance(content, str) and content:
                                collected_final_content = content
                                event = ContentDeltaEvent(
                                    thread_id=thread_id,
                                    seq_num=seq_num,
                                    content=content,
                                ).model_dump()
                                yield f"data: {json.dumps(event)}\n\n"
                                seq_num += 1
                                break

                event = NodeEndEvent(
                    thread_id=thread_id,
                    seq_num=seq_num,
                    node_name=node_name,
                    duration_ms=duration_ms,
                ).model_dump()
                yield f"data: {json.dumps(event)}\n\n"
                seq_num += 1

            if workflow_errors or not collected_final_content:
                error_event = ErrorEvent(
                    thread_id=thread_id,
                    seq_num=seq_num,
                    error=(
                        "; ".join(workflow_errors)
                        if workflow_errors
                        else "The workflow completed without producing a response."
                    ),
                    error_type="WorkflowError" if workflow_errors else "EmptyResponseError",
                ).model_dump()
                yield f"data: {json.dumps(error_event)}\n\n"
                return

            # Final completion with metadata (rag_context, category, priority, proposed_action)
            event = GenerationCompletedEvent(
                thread_id=thread_id,
                seq_num=seq_num,
                final_content=collected_final_content,
                tool_calls=collected_tool_calls,
                rag_context=collected_rag_context,
                issue_category=collected_category or "",
                priority=collected_priority,
                proposed_action=collected_proposed_action,
            ).model_dump()
            yield f"data: {json.dumps(event)}\n\n"

            # Store conversation in short-term memory for history persistence
            short_term = container.short_term_memory
            try:
                # Store user query
                await short_term.add_entry(
                    thread_id,
                    ConversationEntry(
                        role="user",
                        content=request.user_query,
                    ),
                )
                # Store actual assistant response content
                if collected_final_content:
                    await short_term.add_entry(
                        thread_id,
                        ConversationEntry(
                            role="assistant",
                            content=collected_final_content,
                        ),
                    )
            except Exception as e:
                logger.warning("short_term_memory_store_failed", error=str(e))

        except Exception as e:
            logger.error("stream_error", error=str(e), exc_info=True)
            event = ErrorEvent(
                thread_id=thread_id,
                seq_num=seq_num,
                error=str(e),
                error_type=type(e).__name__,
            ).model_dump()
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/history/{thread_id}")
async def get_chat_history(
    thread_id: str,
    http_request: Request,
    x_user_id: str | None = Header(
        None,
        alias="X-User-ID",
        description="User identity for history isolation",
    ),
):
    """Get previous messages for a given conversation thread."""
    container = get_container()
    user_id = x_user_id or get_request_user_id(http_request)

    # Resolve thread ID the same way as streaming endpoint (user-scoped)
    resolved_thread_id = resolve_workflow_thread_id(user_id=user_id, thread_id=thread_id)

    # Check short-term memory for conversation history
    short_term = container.short_term_memory
    memories = await short_term.get_history(resolved_thread_id, limit=50)

    if not memories:
        return {"thread_id": thread_id, "messages": []}

    return {
        "thread_id": thread_id,
        "messages": [m.model_dump() if hasattr(m, "model_dump") else m for m in memories],
    }


