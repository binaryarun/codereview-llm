import sys
import time
import click
import httpx
from dotenv import load_dotenv
import os

load_dotenv()

API_URL = os.getenv("API_URL", "http://localhost:8000")
API_KEY = os.getenv("API_KEY", "dev-key-change-me")

MAX_TOKENS = 8000  # safe limit for 16GB RAM CPU-only

SEVERITY_COLORS = {
    "critical":   "\033[91m",  # red
    "warning":    "\033[93m",  # yellow
    "suggestion": "\033[94m",  # blue
    "info":       "\033[37m",  # grey
}
RESET = "\033[0m"
BOLD  = "\033[1m"


def get_headers() -> dict:
    return {"X-API-Key": API_KEY}


def poll_job(job_id: str, timeout: int = 1800) -> dict:
    start = time.time()
    last_result_count = 0

    while time.time() - start < timeout:
        response = httpx.get(f"{BASE_URL}/review/{job_id}",
                             headers=get_headers())
        data = response.json()

        current_results = data.get("results", [])
        new_results = current_results[last_result_count:]
        if new_results:
            click.echo()
            print_findings(new_results)
            last_result_count = len(current_results)

        status = data["status"]
        if "processing" in status:
            click.echo(f"\r{status}...", nl=False)

        if status in ("complete", "failed"):
            data["_shown"] = last_result_count  # track how many were shown
            return data

        time.sleep(10)

    raise TimeoutError(f"Job {job_id} did not complete within {timeout}s")


def print_findings(results: list):
    if not results:
        click.echo("\n✅ No issues found.")
        return

    order = ["critical", "warning", "suggestion", "info"]
    grouped = {s: [] for s in order}
    for r in results:
        grouped.get(r["severity"], grouped["info"]).append(r)

    total = len(results)
    click.echo(f"\n{BOLD}Found {total} new issue(s){RESET}\n")

    for severity in order:
        findings = grouped[severity]
        if not findings:
            continue

        color = SEVERITY_COLORS.get(severity, "")
        for f in findings:
            line_range = (
                f"Line {f['line_start']}"
                if f["line_start"] == f["line_end"]
                else f"Line {f['line_start']}–{f['line_end']}"
            )
            click.echo(
                f"{color}{BOLD}[{severity.upper()}]{RESET} "
                f"{line_range} · {f['category']}"
            )
            click.echo(f"  {f['comment']}")
            if f.get("suggestion"):
                click.echo(f"  {BOLD}Fix:{RESET} {f['suggestion']}")
            click.echo()


@click.group()
def cli():
    """Coderev — local LLM code review tool."""
    pass


@cli.command()
@click.option("--file", "filepath", default=None,
              help="Review a specific file instead of stdin")
@click.option("--wait", is_flag=True, default=True,
              help="Wait for review to complete")
@click.option("--lines", default=None,
              help="Line range to review e.g. 1,100")
def review(filepath, wait, lines):
    """Submit a diff for review."""
    if filepath and lines:
        start_line, end_line = map(int, lines.split(","))
        try:
            with open(filepath) as f:
                all_lines = f.readlines()
            diff = "".join(all_lines[start_line - 1:end_line])
        except FileNotFoundError:
            click.echo(f"File not found: {filepath}")
            sys.exit(1)
    elif filepath:
        try:
            with open(filepath) as f:
                diff = f.read()
        except FileNotFoundError:
            click.echo(f"File not found: {filepath}")
            sys.exit(1)
    else:
        if sys.stdin.isatty():
            click.echo("Paste your diff below (Ctrl+D when done):")
        diff = sys.stdin.read()

    if not diff.strip():
        click.echo("Empty diff — nothing to review.")
        sys.exit(0)

    # Token estimate and warning
    estimated_tokens = len(diff) // 4
    if estimated_tokens > MAX_TOKENS:
        click.echo(
            f"✗ File too large ({estimated_tokens} tokens). "
            f"Max supported size is {MAX_TOKENS} tokens.\n"
            f"  Tip: use --lines to review a section e.g. --lines 1,200"
        )
        sys.exit(1)
    elif estimated_tokens > 3000:
        click.echo(
            f"ℹ Diff will be chunked (~{estimated_tokens} tokens). "
            f"Findings will appear as each chunk completes."
        )
    else:
        click.echo(f"ℹ Submitting ~{estimated_tokens} tokens.")

    # Submit
    try:
        response = httpx.post(
            f"{API_URL}/review",
            json={"diff": diff, "file_path": filepath},
            headers=get_headers(),
        )
        response.raise_for_status()
    except httpx.ConnectError:
        click.echo(f"Cannot connect to API at {API_URL}. Is the server running?")
        sys.exit(1)

    data = response.json()
    job_id = data["job_id"]
    click.echo(f"Submitted. Job ID: {job_id}")

    if not wait:
        click.echo(f"Check status: coderev status {job_id}")
        return

    click.echo("Reviewing", nl=False)
    try:
        result = poll_job(job_id)
    except TimeoutError as e:
        click.echo(f"\nTimeout: {e}")
        sys.exit(1)

    if result["status"] == "failed":
        click.echo("\nReview failed. Check worker logs.")
        sys.exit(1)

    duration = result.get("duration_ms", 0) / 1000
    click.echo(f"\nCompleted in {duration:.1f}s\n")

    # Only print findings not already shown during polling
    already_shown = result.get("_shown", 0)
    remaining = result.get("results", [])[already_shown:]
    if remaining:
        print_findings(remaining)
    elif already_shown > 0:
        pass  # all findings already printed during polling
    else:
        print_findings(result.get("results", []))

@cli.command()
@click.argument("job_id")
def status(job_id):
    """Check the status of a review job."""
    try:
        response = httpx.get(f"{API_URL}/review/{job_id}",
                             headers=get_headers())
        response.raise_for_status()
    except httpx.ConnectError:
        click.echo(f"Cannot connect to API at {API_URL}")
        sys.exit(1)

    data = response.json()
    click.echo(f"Status:   {data['status']}")
    click.echo(f"Job ID:   {data['job_id']}")

    if data.get("duration_ms"):
        click.echo(f"Duration: {data['duration_ms'] / 1000:.1f}s")

    if data["status"] == "complete" and data.get("results"):
        print_findings(data["results"])


if __name__ == "__main__":
    cli()