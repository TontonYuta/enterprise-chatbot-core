"""CLI helper for scaffolding and validating domain plugins (`chatbot-core`)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.core.config import settings
from app.core.plugin_manager import discover_plugins, scaffold_plugin, validate_plugin_config


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="chatbot-core", description="Enterprise Chatbot Core Plugin CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-plugin", help="Tạo nhanh một thư mục plugin mới đầy đủ cấu trúc")
    p_init.add_argument("plugin_id", help="Mã plugin (vd: vstep_tutor, legal_assistant)")
    p_init.add_argument("--title", default="My Domain AI Assistant", help="Tên hiển thị ứng dụng")
    p_init.add_argument("--desc", default="Trợ lý tri thức & nghiệp vụ chuyên ngành.", help="Mô tả ngắn")
    p_init.add_argument("--plugins-dir", default=str(settings.PLUGINS_DIR), help="Thư mục chứa plugins")

    p_val = sub.add_parser("validate-plugin", help="Kiểm tra hợp lệ plugin.json và các file đi kèm")
    p_val.add_argument("plugin_path", help="Đường dẫn tới plugin.json")

    p_list = sub.add_parser("list-plugins", help="Liệt kê toàn bộ plugin hiện có")
    p_list.add_argument("--plugins-dir", default=str(settings.PLUGINS_DIR), help="Thư mục chứa plugins")

    args = parser.parse_args(argv)
    if args.command == "init-plugin":
        cfg = scaffold_plugin(Path(args.plugins_dir), args.plugin_id, app_title=args.title, domain_description=args.desc)
        print(f"Created plugin at: {cfg}")
        return 0
    if args.command == "validate-plugin":
        report = validate_plugin_config(Path(args.plugin_path))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["valid"] else 1
    if args.command == "list-plugins":
        print(json.dumps(discover_plugins(Path(args.plugins_dir)), ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
