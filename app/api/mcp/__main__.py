"""stdio entry point for Claude Desktop: ``python -m app.api.mcp``."""

from app.api.mcp.server import build_server


def main() -> None:
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
