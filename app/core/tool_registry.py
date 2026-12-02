import importlib.util
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


@dataclass
class RegisteredTool:
    name: str
    description: str
    keywords: List[str]
    fn: Callable[..., Any]


class ToolRegistry:
    """Dynamic plugin tool loader for multi-step enterprise actions."""

    def __init__(self) -> None:
        self._tools: Dict[str, RegisteredTool] = {}

    def register(
        self,
        name: str,
        fn: Callable[..., Any],
        description: str = "",
        keywords: Optional[List[str]] = None,
    ) -> None:
        self._tools[name] = RegisteredTool(
            name=name,
            description=description or (inspect.getdoc(fn) or ""),
            keywords=[k.lower() for k in (keywords or [])],
            fn=fn,
        )

    def load_from_plugin(self, tools_path: Path) -> int:
        if not tools_path.exists() or not tools_path.is_file():
            return 0
        spec = importlib.util.spec_from_file_location("plugin_tools", str(tools_path))
        if spec is None or spec.loader is None:
            return 0
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        plugin_tools = getattr(module, "PLUGIN_TOOLS", None)
        if not isinstance(plugin_tools, list):
            return 0

        loaded = 0
        for entry in plugin_tools:
            if isinstance(entry, dict) and callable(entry.get("fn")) and entry.get("name"):
                self.register(
                    name=str(entry["name"]),
                    fn=entry["fn"],
                    description=str(entry.get("description", "")),
                    keywords=entry.get("keywords", []),
                )
                loaded += 1
        return loaded

    def list_tools(self) -> List[RegisteredTool]:
        return list(self._tools.values())

    def match_and_execute(self, query: str) -> List[Dict[str, Any]]:
        lower_q = query.lower()
        results: List[Dict[str, Any]] = []
        for tool in self._tools.values():
            if tool.keywords and any(kw in lower_q for kw in tool.keywords):
                try:
                    output = tool.fn(query=query)
                    results.append({"tool": tool.name, "output": output})
                except Exception as exc:
                    results.append({"tool": tool.name, "error": str(exc)})
        return results
