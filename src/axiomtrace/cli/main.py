"""
axiomtrace CLI
==============
Four commands:
    axiomtrace verify   --run-id <id> --db <path>
    axiomtrace inspect  --run-id <id> --db <path>
    axiomtrace runs     --db <path>
    axiomtrace export   --run-id <id> --db <path> --output <file>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box

from axiomtrace.storage import Ledger
from axiomtrace.core import ChainVerifier
from axiomtrace.core.signer import load_public_key_pem

app     = typer.Typer(help="AxiomTrace — verify and inspect AI agent provenance chains.")
console = Console(width=120)
err     = Console(stderr=True, width=120)


def _open_ledger(db: str) -> Ledger:
    path = Path(db)
    if not path.exists() and not db.startswith("postgresql"):
        err.print(f"[red]Error:[/red] database not found: {db}")
        raise typer.Exit(code=1)
    return Ledger.create(f"sqlite:///{db}" if not db.startswith(("sqlite", "postgresql")) else db)


def _load_public_key(run, ledger):
    if run is None or not run.public_key_pem:
        err.print("[red]Error:[/red] no public key found for this run.")
        raise typer.Exit(code=1)
    return load_public_key_pem(run.public_key_pem.encode())


@app.command()
def verify(
    run_id: str = typer.Option(..., "--run-id", "-r", help="Run ID to verify."),
    db:     str = typer.Option("axiomtrace.db", "--db", help="Path to the SQLite database."),
):
    """
    Verify the integrity of a provenance chain.

    Checks every record for payload tampering, chain link breaks,
    and invalid signatures. Exits with code 0 if intact, 1 if broken.
    """
    ledger = _open_ledger(db)
    run    = ledger.load_run(run_id)

    if run is None:
        err.print(f"[red]Error:[/red] run not found: {run_id}")
        raise typer.Exit(code=1)

    records    = ledger.load_chain(run_id)
    public_key = _load_public_key(run, ledger)
    result     = ChainVerifier(public_key).verify(records)

    console.print()
    for rv in result.record_results:
        if rv.status.value == "VALID":
            icon = "[green]✓[/green]"
        elif rv.status.value == "INVALID":
            icon = "[red]✕[/red]"
        else:
            icon = "[yellow]·[/yellow]"

        line = f"  {icon}  seq={rv.sequence_num:<3} {rv.event_type:<20} {rv.record_id[:8]}…"
        if rv.failure_reason:
            line += f"\n        [dim]{rv.failure_reason}[/dim]"
        console.print(line)

    console.print()

    if result.chain_intact:
        console.print(Panel(
            f"[green bold]{result.summary()}[/green bold]",
            title="[green]VERIFICATION PASSED[/green]",
            border_style="green",
        ))
        raise typer.Exit(code=0)
    else:
        console.print(Panel(
            f"[red bold]{result.summary()}[/red bold]",
            title="[red]VERIFICATION FAILED[/red]",
            border_style="red",
        ))
        raise typer.Exit(code=1)


@app.command()
def inspect(
    run_id: str = typer.Option(..., "--run-id", "-r", help="Run ID to inspect."),
    db:     str = typer.Option("axiomtrace.db", "--db", help="Path to the SQLite database."),
):
    """
    Show every record in a provenance chain in human-readable format.
    Useful for understanding exactly what an agent did.
    """
    ledger = _open_ledger(db)
    run    = ledger.load_run(run_id)

    if run is None:
        err.print(f"[red]Error:[/red] run not found: {run_id}")
        raise typer.Exit(code=1)

    records = ledger.load_chain(run_id)

    console.print()
    console.print(Panel(
        f"[bold]Run ID:[/bold]  {run_id}\n"
        f"[bold]Agent:[/bold]   {run.agent_id}\n"
        f"[bold]Status:[/bold]  {_status_colored(run.status)}\n"
        f"[bold]Records:[/bold] {run.record_count}",
        title="Run Details",
        border_style="blue",
    ))

    if not records:
        console.print("[yellow]No records found.[/yellow]")
        return

    table = Table(
        box=box.SIMPLE,
        show_header=True,
        header_style="bold",
        pad_edge=False,
        min_width=100,
    )
    table.add_column("Seq",       style="dim",   width=4)
    table.add_column("Event",     style="cyan",  width=20)
    table.add_column("Agent",     style="white", width=20)
    table.add_column("Timestamp", style="dim",   width=26)
    table.add_column("Details",   style="white", no_wrap=False)

    for r in records:
        details = _format_payload(r.event_type.value, r.payload)
        table.add_row(
            str(r.sequence_num),
            r.event_type.value,
            r.agent_id,
            r.timestamp_utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
            details,
        )

    console.print(table)
    console.print(
        f"  [dim]Chain head: {records[-1].chain_hash[:32]}…[/dim]\n"
    )


@app.command()
def runs(
    db:    str = typer.Option("axiomtrace.db", "--db",    help="Path to the SQLite database."),
    limit: int = typer.Option(20,              "--limit", help="Maximum runs to show."),
):
    """
    List recent agent runs stored in the database.
    """
    ledger   = _open_ledger(db)
    run_list = ledger.list_runs(limit=limit)

    if not run_list:
        console.print("[yellow]No runs found in database.[/yellow]")
        return

    table = Table(
        box=box.SIMPLE,
        show_header=True,
        header_style="bold",
        pad_edge=False,
        title=f"Recent runs — {db}",
        min_width=100,
    )
    table.add_column("Run ID",  style="dim",   width=36, no_wrap=True)
    table.add_column("Agent",   style="cyan",  width=20)
    table.add_column("Status",  style="white", width=10, no_wrap=True)
    table.add_column("Records", style="dim",   width=8)
    table.add_column("Started", style="dim",   width=26)

    for run in run_list:
        table.add_row(
            run.run_id,
            run.agent_id,
            _status_colored(run.status),
            str(run.record_count),
            run.start_time.strftime("%Y-%m-%d %H:%M:%S") if run.start_time else "—",
        )

    console.print()
    console.print(table)
    console.print()


@app.command()
def export(
    run_id: str           = typer.Option(...,             "--run-id", "-r", help="Run ID to export."),
    db:     str           = typer.Option("axiomtrace.db", "--db",           help="Path to the SQLite database."),
    output: Optional[str] = typer.Option(None,            "--output", "-o", help="Output file path. Defaults to <run_id>.json."),
):
    """
    Export a provenance chain to JSON.

    The exported file contains every record plus the public key
    needed to verify it. Send this to an external auditor who has
    no access to your database.
    """
    ledger = _open_ledger(db)
    run    = ledger.load_run(run_id)

    if run is None:
        err.print(f"[red]Error:[/red] run not found: {run_id}")
        raise typer.Exit(code=1)

    records = ledger.load_chain(run_id)

    export_doc = {
        "axiomtrace_version": "0.1.0",
        "run": {
            "run_id":         run.run_id,
            "agent_id":       run.agent_id,
            "status":         run.status,
            "record_count":   run.record_count,
            "public_key_pem": run.public_key_pem,
        },
        "records": [
            {
                "record_id":        str(r.record_id),
                "run_id":           str(r.run_id),
                "sequence_num":     r.sequence_num,
                "event_type":       r.event_type.value,
                "timestamp_utc":    r.timestamp_utc.isoformat(),
                "agent_id":         r.agent_id,
                "payload":          r.payload,
                "payload_hash":     r.payload_hash,
                "prev_record_hash": r.prev_record_hash,
                "chain_hash":       r.chain_hash,
                "signature":        r.signature,
            }
            for r in records
        ],
    }

    out_path = Path(output) if output else Path(f"{run_id[:8]}.json")
    out_path.write_text(
        json.dumps(export_doc, indent=2, default=str),
        encoding="utf-8",
    )

    console.print(
        f"\n[green]✓[/green] Exported {len(records)} records to "
        f"[bold]{out_path}[/bold]\n"
    )


def _status_colored(status: str) -> str:
    colors = {
        "success": "[green]success[/green]",
        "running": "[yellow]running[/yellow]",
        "error":   "[red]error[/red]",
    }
    return colors.get(status, status)


def _format_payload(event_type: str, payload: dict) -> str:
    if event_type == "RUN_START":
        meta = payload.get("metadata", {})
        return f"metadata={meta}" if meta else ""
    if event_type == "RUN_END":
        return f"status={payload.get('status')}  duration={payload.get('duration_ms')}ms"
    if event_type == "TOOL_CALL":
        name = payload.get("tool_name", "?")
        ok   = payload.get("success", "?")
        ms   = payload.get("duration_ms", "?")
        return f"tool={name}  success={ok}  {ms}ms"
    if event_type == "LLM_CALL":
        model  = payload.get("model", "?")
        tokens = payload.get("total_tokens", "?")
        return f"model={model}  tokens={tokens}"
    if event_type == "ERROR":
        return f"error={payload.get('error_type')}  {payload.get('error_message', '')[:40]}"
    return str(payload)[:60]


def main():
    app()


if __name__ == "__main__":
    main()