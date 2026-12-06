"""A local model as the agent: MemoryMesh's MCP tools, driven by a model served by llama.cpp on this machine.

The MCP tools are offered to the model as OpenAI-style functions. Each tool call it makes runs on the MCP server
(`mm mcp`, over stdio, as any MCP client would run it) and the result goes back to the model until it answers.
Nothing leaves the machine.

    scripts/llm-server.sh &                      # Qwen3.5-4B on the CPU, http://127.0.0.1:8088
    cd backend
    uv run python ../examples/local_agent.py --memory llamacpp "What port does the server use now, and why?"
    uv run python ../examples/local_agent.py --memory fleet \\
        "A runtime probe just reported: web-09 in production runs Python 3.13. Record it, then tell me what web-09 runs."

On a CPU a 4B model takes tens of seconds per turn; a question usually needs two or three turns.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

BACKEND = Path(__file__).resolve().parents[1] / "backend"
SYSTEM = ("You are an agent with a long-term memory, MemoryMesh, available as tools. Use the tools to look facts up "
          "and to record what you are told; never answer from your own knowledge. When you are not sure of the "
          "names, call `ask` with the question in plain words, or `catalog`. Answer briefly and say where the "
          "answer comes from. Today is {today} (UTC).\n\n{instructions}")


def chat(url: str, messages: list[dict], tools: list[dict]) -> dict:
    body = {"model": "local", "messages": messages, "tools": tools, "tool_choice": "auto", "temperature": 0.2,
            "max_tokens": 700}
    request = urllib.request.Request(f"{url.rstrip('/')}/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=900) as response:
        return json.load(response)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tasks", nargs="+", help="questions or instructions for the agent, one run each")
    parser.add_argument("--memory", default="fleet", help="the memory the MCP tools work on")
    parser.add_argument("--llm", default="http://127.0.0.1:8088/v1", help="an OpenAI-compatible endpoint")
    parser.add_argument("--turns", type=int, default=8, help="most model turns per task")
    args = parser.parse_args()

    mm = Path(sys.executable).parent / "mm"  # installed next to the Python that runs this (uv run)
    params = StdioServerParameters(command=str(mm), args=["mcp", "--memory", args.memory], cwd=str(BACKEND))
    async with stdio_client(params, errlog=sys.stderr) as (read, write), ClientSession(read, write) as session:
        init = await session.initialize()
        tools = [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                                   "parameters": t.input_schema}}
                 for t in (await session.list_tools()).tools]
        system = SYSTEM.format(today=datetime.now(UTC).date(), instructions=init.instructions or "")
        for task in args.tasks:
            print(f"\n=== {task}")
            messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
            for turn in range(1, args.turns + 1):
                started = time.monotonic()
                message = chat(args.llm, messages, tools)["choices"][0]["message"]
                calls = message.get("tool_calls") or []
                print(f"-- turn {turn}: {time.monotonic() - started:.0f} s, {len(calls)} tool call(s)")
                messages.append({k: v for k, v in message.items() if k in ("role", "content", "tool_calls")})
                if not calls:
                    print("ANSWER:", (message.get("content") or "").strip())
                    break
                for call in calls:
                    name, arguments = call["function"]["name"], json.loads(call["function"]["arguments"] or "{}")
                    print(f"   {name}({json.dumps(arguments)})")
                    result = await session.call_tool(name, arguments)
                    text = result.content[0].text if result.content else json.dumps(result.structured_content)
                    print(f"   -> {'ERROR ' if result.is_error else ''}{text[:240]}{'…' if len(text) > 240 else ''}")
                    messages.append({"role": "tool", "tool_call_id": call.get("id", name), "content": text[:4000]})
            else:
                print(f"(no answer after {args.turns} turns)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
