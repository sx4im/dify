from __future__ import annotations

from unittest.mock import MagicMock, patch

from services.plugin.tool_invocation import PluginToolInvocationService

from core.tools.entities.tool_entities import ToolProviderType


def test_invoke_tool_forwards_app_id_to_generic_invoke() -> None:
    """Plugin tool calls must carry the caller's app context so app-scoped
    consumers (MCP end-user identity forwarding) do not lose it."""
    service = PluginToolInvocationService(
        execution_driver=MagicMock(),
        knowledge_retrieval=MagicMock(),
    )
    tool_runtime = MagicMock()

    with (
        patch(
            "services.plugin.tool_invocation.ToolManager.get_tool_runtime_from_plugin",
            return_value=tool_runtime,
        ),
        patch(
            "services.plugin.tool_invocation.ToolEngine.generic_invoke",
            return_value=iter([]),
        ) as generic_invoke,
        patch(
            "services.plugin.tool_invocation.ToolFileMessageTransformer.transform_tool_invoke_messages",
            return_value=iter([]),
        ),
    ):
        list(
            service.invoke_tool(
                session=MagicMock(),
                tenant_id="tenant-1",
                user_id="eu-1",
                tool_type=ToolProviderType.MCP,
                provider="provider-1",
                tool_name="remote-tool",
                tool_parameters={},
                app_id="app-1",
            )
        )

    assert generic_invoke.call_args.kwargs["app_id"] == "app-1"
