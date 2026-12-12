"""Turn exceptions raised by tools into error ToolMessages the model can react to.

``create_agent``'s ToolNode only converts argument-validation errors; any other
exception a tool raises (a bad path, a missing file, a failing subprocess)
propagates out of the graph and ends the whole run. Following the LangChain
"tool error handling" pattern, this middleware wraps every tool call and
returns the error to the model instead, so it can fix its input or try
another way. The traceback is still logged, so real tool bugs stay visible.

LangGraph's control-flow exceptions (``GraphBubbleUp``: interrupts for
approvals and questions, parent commands) and cancellation are re-raised.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage
from langgraph.errors import GraphBubbleUp
from langgraph.types import Command

logger = logging.getLogger(__name__)


def _error_message(request: ToolCallRequest, exc: Exception) -> ToolMessage:
    name = request.tool_call.get("name", "")
    logger.warning("Tool %r raised %s", name, type(exc).__name__, exc_info=exc)
    return ToolMessage(
        content=(
            f"工具 {name} 执行失败：{type(exc).__name__}: {exc}\n"
            "请检查参数是否正确后重试，或改用其他方式完成。"
        ),
        tool_call_id=request.tool_call["id"],
        name=name,
        status="error",
    )


class ToolErrorMiddleware(AgentMiddleware):
    """Return tool exceptions to the model as error ToolMessages."""

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        try:
            return handler(request)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            return _error_message(request, exc)

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        try:
            return await handler(request)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            return _error_message(request, exc)
