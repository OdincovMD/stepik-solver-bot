"""Bounded read-only systemd queries; no service control or environment dumps."""
import re
import subprocess


def unit_status(unit):
    if not re.fullmatch(r"stepik-[a-z-]+\.(?:service|timer)", unit):
        raise ValueError("unsupported_diagnostic_unit")
    result = subprocess.run(["systemctl", "show", unit, "--no-pager", "-p", "LoadState",
        "-p", "ActiveState", "-p", "UnitFileState", "-p", "Result", "-p", "NextElapseUSecRealtime"],
        capture_output=True, text=True, timeout=5)
    if result.returncode:
        raise ValueError("systemd_query_failed")
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
