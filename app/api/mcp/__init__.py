"""Platform MCP server (#153, D22 part a): read tools only, no proposal tools."""

from app.api.mcp.server import build_server, mount_mcp

__all__ = ["build_server", "mount_mcp"]
