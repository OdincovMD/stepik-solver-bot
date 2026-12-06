"""Run independent, read-only probes without stopping at the first failure."""
from stepik_solver.domain.diagnostics import Check, report


def diagnose(probes, *, offline=False):
    checks = []
    for name, probe in probes:
        try:
            check = probe()
            if not isinstance(check, Check) or check.name != name:
                raise ValueError()
        except Exception:
            # Even ValueError messages can contain a private URL or a key.
            check = Check(name, "error", "check_failed")
        checks.append(check)
    return report(checks, offline=offline)
