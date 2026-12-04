"""Plugin Discovery, Validation & Scaffolding Manager for Enterprise Chatbot Core."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

from app.core.schemas import DomainPluginConfig


def discover_plugins(plugins_root: Path) -> List[Dict[str, str]]:
    root = Path(plugins_root)
    if not root.exists():
        return []
    found: List[Dict[str, str]] = []
    for cfg_path in sorted(root.glob("*/plugin.json")):
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            found.append(
                {
                    "plugin_id": cfg_path.parent.name,
                    "plugin_name": str(raw.get("plugin_name", cfg_path.parent.name)),
                    "domain_description": str(raw.get("domain_description", "")),
                    "config_path": str(cfg_path),
                }
            )
        except Exception:
            continue
    return found


def validate_plugin_config(plugin_path: Path) -> Dict[str, object]:
    path = Path(plugin_path)
    errors: List[str] = []
    warnings: List[str] = []

    if not path.exists():
        return {"valid": False, "errors": [f"Plugin config not found: {path}"], "warnings": []}

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        cfg = DomainPluginConfig(**raw)
    except Exception as exc:
        return {"valid": False, "errors": [f"Invalid plugin.json schema: {exc}"], "warnings": []}

    base = path.parent
    if not (base / cfg.knowledge_file).exists():
        warnings.append(f"knowledge_file not found: {cfg.knowledge_file}")
    if not (base / cfg.docs_dir).exists():
        warnings.append(f"docs_dir not found: {cfg.docs_dir}")
    if not (base / cfg.tools_module).exists():
        warnings.append(f"tools_module not found: {cfg.tools_module}")

    defined_tabs = {t.tab_id for t in cfg.tabs}
    for role, policy in cfg.rbac_policies.items():
        for tab_id in policy.allowed_tabs:
            if tab_id != "*" and tab_id not in defined_tabs:
                errors.append(f"RBAC role '{role}' references unknown tab_id '{tab_id}'")

    return {
        "valid": len(errors) == 0,
        "plugin_name": cfg.plugin_name,
        "tabs_count": len(cfg.tabs),
        "entities_count": len(cfg.entities),
        "rbac_roles": sorted(cfg.rbac_policies.keys()),
        "errors": errors,
        "warnings": warnings,
    }


def scaffold_plugin(
    plugins_root: Path,
    plugin_id: str,
    *,
    app_title: str = "My Domain AI Assistant",
    domain_description: str = "Trợ lý tri thức & nghiệp vụ chuyên ngành.",
) -> Path:
    safe_id = re.sub(r"[^a-z0-9_]+", "_", plugin_id.strip().lower()).strip("_")
    if not safe_id:
        raise ValueError("plugin_id must contain alphanumeric characters.")

    target_dir = Path(plugins_root) / safe_id
    docs_dir = target_dir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / ".gitkeep").write_text("", encoding="utf-8")

    plugin_cfg = {
        "plugin_name": app_title,
        "domain_description": domain_description,
        "system_prompt": f"Bạn là {app_title}. Chỉ trả lời dựa trên tài liệu được cung cấp, kèm trích dẫn nguồn rõ ràng.",
        "knowledge_file": "knowledge.json",
        "docs_dir": "docs",
        "tools_module": "tools.py",
        "branding": {
            "app_title": app_title,
            "subtitle": domain_description,
            "primary_color": "#0d9488",
            "welcome_title": f"Xin chào! {app_title} có thể giúp gì cho bạn?",
        },
        "tabs": [
            {
                "tab_id": "overview",
                "title": "Tổng Quan Nghiệp Vụ",
                "description": "Màn hình tổng quan và thao tác chính của ứng dụng",
                "action_label": "Mở Tổng Quan",
                "reply_template": "Đã mở phân hệ **Tổng Quan Nghiệp Vụ**.",
                "open_modal": None,
                "cues": ["mở tổng quan", "vào trang chủ"],
                "prototypes": ["mở màn hình tổng quan ứng dụng"],
            }
        ],
        "entities": [
            {
                "canonical_name": "Hướng dẫn sử dụng",
                "aliases": ["hdsd", "user guide"],
                "category": "Chung",
                "summary": "Tài liệu hướng dẫn nhanh cho người dùng mới.",
            }
        ],
        "phonetic_aliases": {},
        "rbac_policies": {
            "admin": {"allowed_tabs": ["*"], "allowed_actions": ["*"], "allowed_tools": ["*"]},
            "staff": {"allowed_tabs": ["overview"], "allowed_actions": ["VIEW"], "allowed_tools": ["*"]},
        },
        "suggested_chips": ["Hướng dẫn sử dụng hệ thống", "Mở tổng quan"],
    }
    cfg_path = target_dir / "plugin.json"
    cfg_path.write_text(json.dumps(plugin_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    sample_kb = [
        {
            "doc_id": f"{safe_id}_welcome_01",
            "source_doc": "Tài liệu giới thiệu hệ thống",
            "page": 1,
            "content": f"{app_title} hỗ trợ tra cứu tài liệu nội bộ, hỏi đáp theo trích dẫn và điều hướng nhanh giữa các phân hệ.",
            "metadata": {"category": "general"},
        }
    ]
    (target_dir / "knowledge.json").write_text(json.dumps(sample_kb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    tools_code = (
        '"""Domain-specific tool functions automatically loaded by ToolRegistry."""\n\n'
        "def check_system_status(query: str) -> dict:\n"
        f'    return {{"summary": "{app_title} đang hoạt động bình thường.", "query": query}}\n\n'
        "PLUGIN_TOOLS = [\n"
        "    {\n"
        '        "name": "check_system_status",\n'
        '        "description": "Kiểm tra nhanh trạng thái hoạt động của ứng dụng",\n'
        '        "keywords": ["trạng thái hệ thống", "system status"],\n'
        '        "fn": check_system_status,\n'
        "    }\n"
        "]\n"
    )
    (target_dir / "tools.py").write_text(tools_code, encoding="utf-8")
    return cfg_path
