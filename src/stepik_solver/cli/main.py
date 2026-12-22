"""Small command dispatcher; subcommands load only their own dependencies."""
import argparse
import importlib
import sys

from stepik_solver import __version__

COMMANDS = {
    "setup": ("setup", "Configure your own Stepik and Groq credentials"),
    "bot": ("bot", "Audit, canary, trial, submit or reconcile"),
    "daily": ("daily", "Authorize or run the daily workflow"),
    "status": ("status", "Inspect and optionally verify a UTC day"),
    "notify": ("notify", "Check or deliver Telegram notifications"),
    "doctor": ("doctor", "Diagnose configuration, APIs, timers and today's result"),
    "monitor": ("monitor", "Send independent external host and daily-goal signals"),
    "configure-monitor": ("configure_monitor", "Configure external monitoring with hidden URLs"),
    "configure-cloudflare": ("cloudflare", "Check Cloudflare credentials or run a synthetic smoke test"),
    "configure-routing": ("routing", "Check or activate Cloudflare-first quota failover"),
    "configure-groq": ("groq", "Validate or configure the model provider"),
    "configure-telegram": ("telegram", "Pair your private Telegram chat"),
    "rotate-oauth": ("oauth", "Validate or replace Stepik OAuth credentials"),
}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="stepik-solver", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        commands.add_parser(name, help=help_text, add_help=False)
    # Let the selected command own its arguments, including --help.
    parsed = parser.parse_args(args[:1])
    module = importlib.import_module("stepik_solver.cli." + COMMANDS[parsed.command][0])
    previous = sys.argv
    try:
        sys.argv = ["stepik-solver " + parsed.command, *args[1:]]
        return module.entry() if parsed.command == "bot" else module.main()
    finally:
        sys.argv = previous
