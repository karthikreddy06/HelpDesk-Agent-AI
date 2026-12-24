"""Real MCP SSE transport smoke test (no Docker required)."""
from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from mcp import ClientSession
from mcp.client.sse import sse_client

BACKEND = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _payload(res):
    structured = res.structuredContent
    if isinstance(structured, dict) and set(structured) == {"result"}:
        return structured["result"]
    return structured


def test_mcp_sse_transport(app_dsn):
    port = _free_port()
    env = dict(os.environ)
    env.update(
        {
            "POSTGRES_DSN": app_dsn,
            "DEMO_EMPLOYEE_ID": "E102",
            "MCP_TRANSPORT": "sse",
            "MCP_HOST": "127.0.0.1",
            "MCP_PORT": str(port),
            "PYTHONPATH": str(BACKEND),
            "LOG_LEVEL": "WARNING",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.mcp.server"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("MCP SSE server exited during startup")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("MCP SSE port did not open")

        async def check():
            async with (
                sse_client(f"http://127.0.0.1:{port}/sse") as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool(
                    "get_leave_balance", {"target_id": "E102"}
                )
                assert len(tools.tools) == 5
                assert result.isError is False
                assert len(_payload(result)) == 3

        async def with_timeout():
            await asyncio.wait_for(check(), timeout=20)

        asyncio.run(with_timeout())
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
