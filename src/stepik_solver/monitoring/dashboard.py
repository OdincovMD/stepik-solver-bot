"""Read private facts locally and export a small public snapshot; no network calls."""
from pathlib import Path

from stepik_solver.infrastructure.journal import save_state
from stepik_solver.monitoring.domain import public_summary
from stepik_solver.notifications.source import read_day, writer_active


def export_status(root, account, target, output, *, now, private_config, facts_source=read_day):
    root, output = Path(root), Path(output)
    resolved = output.resolve()
    if output.is_symlink() or any(resolved.is_relative_to(Path(p).resolve()) for p in [root, private_config]):
        raise ValueError("public_output_must_be_separate_from_private_files")
    if target < 1:
        raise ValueError("invalid_public_target")
    facts = facts_source(root, now.date(), target, account, running=writer_active(root))
    snapshot = public_summary(facts, now=now)
    save_state(output, snapshot)
    output.chmod(0o644)
    return snapshot
