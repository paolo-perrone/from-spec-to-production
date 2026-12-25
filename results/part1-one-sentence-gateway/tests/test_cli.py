"""CLI tests for gemini-gateway commands."""

from __future__ import annotations

import json
from pathlib import Path

from gemini_gateway.cli import main


def test_cli_ask_stats_logs_and_cache_clear(tmp_path: Path, capsys) -> None:
    db_path = str(tmp_path / "cli.db")

    assert main(["ask", "What is HTTP 200?", "--mock", "--db-path", db_path, "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["cache_hit"] is False
    assert first["route"]["tier"] == "fast"

    assert main(["ask", "What is HTTP 200?", "--mock", "--db-path", db_path, "--json"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["cache_hit"] is True
    assert second["cost_usd"] == 0.0

    assert main(["stats", "--db-path", db_path, "--json"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["total_requests"] == 2
    assert stats["cache_hits"] == 1

    assert main(["logs", "--db-path", db_path, "--limit", "5", "--json"]) == 0
    logs = json.loads(capsys.readouterr().out)
    assert len(logs) == 2

    assert main(["cache-clear", "--db-path", db_path]) == 0
    clear_out = capsys.readouterr().out
    assert "Removed 1 cache entries." in clear_out
