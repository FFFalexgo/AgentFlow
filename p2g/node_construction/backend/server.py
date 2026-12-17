"""Thin entry point: `python p2g/node_construction/backend/server.py` still starts the rule2node server.

The implementation lives in api/app.py (create_server, main) and api/handler.py (Rule2NodeHandler, routes, static serving).
"""

from __future__ import annotations

from api.app import main

if __name__ == "__main__":
    main()
