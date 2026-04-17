from datetime import datetime, timezone
from typing import Any, Mapping


def _pick(data: Mapping[str, Any], keys: list[str], default: str = "-") -> str:
    for key in keys:
        value = data.get(key)
        if value not in (None, "", []):
            return str(value)
    return default


def format_alert(payload: Mapping[str, Any]) -> str:
    alert_name = _pick(payload, ["alertName", "alarmName", "ruleName", "name"])
    severity = _pick(payload, ["level", "severity", "alertLevel"])
    status = _pick(payload, ["status", "alertStatus", "state"])
    resource = _pick(payload, ["resource", "resourceId", "instanceId"])
    region = _pick(payload, ["region", "regionId"])
    message = _pick(payload, ["message", "content", "description"])

    timestamp = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")

    return "\n".join(
        [
            "[Alibaba Cloud Alert]",
            f"Alert: {alert_name}",
            f"Severity: {severity}",
            f"Status: {status}",
            f"Resource: {resource}",
            f"Region: {region}",
            f"Message: {message}",
            f"Time: {timestamp}",
        ]
    )
