"""Launch the MCP server as a module or from a directory path."""

import sys
from pathlib import Path


def main() -> None:
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from enfusion_mcp.server import main as serve

    serve()


if __name__ == "__main__":
    main()
