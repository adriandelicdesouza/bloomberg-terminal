"""Platform MCP server (#153, #154, D22 part a): read and proposal tools."""

from app.api.mcp.server import build_server, mount_mcp

__all__ = ["build_server", "mount_mcp"]
