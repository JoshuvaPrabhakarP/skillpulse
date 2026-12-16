"""The agent as a long-lived service object: one MCP server subprocess and one LLM client shared by all requests.

The MCP connection is opened and closed by one dedicated owner task. If a web request opened it instead, the
connection's async cancel scope would belong to that request's task, and every later request would fail with
"attempted to exit a cancel scope that isn't the current task's" (found live: the second question 500'd).
"""
import asyncio
import os

from agent.graph import MCPTools, run_agent


class ChatNotConfigured(Exception):
    pass


class LiveAgent:
    def __init__(self, model=None, budget=None, llm=None, client_factory=None):
        self.model = model or os.getenv("AGENT_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash-1214")
        self.budget = budget if budget is not None else float(os.getenv("AGENT_BUDGET_USD", "1.0"))
        self._llm, self._client_factory = llm, client_factory          # injectable for tests
        self._lock = asyncio.Lock()
        self._task = self._tools = self._error = self._ready = self._stop = None

    async def _owner(self):
        try:
            async with self._client_factory() as client:
                self._tools = MCPTools(client)
                self._ready.set()
                await self._stop.wait()                                  # keep the connection open until close()
        except Exception as e:                                           # startup failure: tell the waiting request
            self._error = e
            self._ready.set()

    async def _start(self):
        if self._llm is None:
            from agent.run import make_llm
            from eval.run_eval import _env
            if not _env().get("TOGETHER_API_KEY"):
                raise ChatNotConfigured("TOGETHER_API_KEY is not set")
            self._llm, _ = make_llm(self.model, self.budget, tag="chat")
        if self._client_factory is None:
            from mcp.client.client import Client

            from agent.run import server_params
            self._client_factory = lambda: Client(server_params())
        self._ready, self._stop = asyncio.Event(), asyncio.Event()
        self._task = asyncio.create_task(self._owner())
        await self._ready.wait()
        if self._error:
            raise ChatNotConfigured(f"could not start the MCP server: {type(self._error).__name__}")

    async def ask(self, question):
        async with self._lock:                 # one conversation at a time through the shared MCP session
            if self._tools is None:
                await self._start()
            return await run_agent(question, self._llm, self._tools)

    async def close(self):
        if self._task is not None:
            self._stop.set()
            await self._task
