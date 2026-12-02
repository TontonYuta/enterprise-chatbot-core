import re
from typing import Any, Dict

_MOCK_LEAVE_BALANCES: Dict[str, Dict[str, Any]] = {
    "NV001": {"name": "Nguyễn Văn A", "remaining_days": 8, "used_days": 4},
    "NV002": {"name": "Trần Thị B", "remaining_days": 12, "used_days": 0},
}


def check_leave_balance(query: str) -> Dict[str, Any]:
    """Tra cứu số ngày phép năm còn lại theo mã nhân viên."""
    m = re.search(r"\b(NV\d{3,})\b", query.upper())
    emp_id = m.group(1) if m else "NV001"
    record = _MOCK_LEAVE_BALANCES.get(emp_id)
    if not record:
        return {
            "employee_id": emp_id,
            "found": False,
            "summary": f"Không tìm thấy dữ liệu phép năm cho mã nhân viên `{emp_id}`.",
        }
    return {
        "employee_id": emp_id,
        "found": True,
        "remaining_days": record["remaining_days"],
        "used_days": record["used_days"],
        "summary": (
            f"Nhân viên **{record['name']}** (`{emp_id}`) hiện còn **{record['remaining_days']} ngày** "
            f"phép năm (đã sử dụng {record['used_days']} ngày)."
        ),
    }


PLUGIN_TOOLS = [
    {
        "name": "check_leave_balance",
        "description": "Tra cứu số ngày phép còn lại của nhân viên theo mã NV",
        "keywords": ["phép còn lại", "ngày phép còn", "tra cứu phép", "nv00"],
        "fn": check_leave_balance,
    }
]
