import textwrap
from dataclasses import dataclass


@dataclass
class DiffChunk:
    filename: str
    content: str
    token_estimate: int


def estimate_tokens(text: str) -> int:
    return len(text) // 4


def split_into_chunks(filename: str, content: str,
                      max_tokens: int) -> list[DiffChunk]:
    """Split a large section into multiple chunks of max_tokens each."""
    lines = content.splitlines()
    chunks = []
    current_lines = []
    current_tokens = 0
    part = 1

    for line in lines:
        line_tokens = estimate_tokens(line)
        if current_tokens + line_tokens > max_tokens and current_lines:
            chunks.append(DiffChunk(
                filename=f"{filename} (part {part})",
                content="\n".join(current_lines),
                token_estimate=current_tokens,
            ))
            current_lines = [line]
            current_tokens = line_tokens
            part += 1
        else:
            current_lines.append(line)
            current_tokens += line_tokens

    if current_lines:
        chunks.append(DiffChunk(
            filename=f"{filename} (part {part})",
            content="\n".join(current_lines),
            token_estimate=current_tokens,
        ))

    return chunks


def chunk_diff(diff: str, max_tokens: int = 5000) -> list[DiffChunk]:
    """
    Split a unified diff into per-file chunks.
    Any file exceeding max_tokens is split into smaller pieces.
    """
    if not diff or not diff.strip():
        return []

    diff = textwrap.dedent(diff)

    sections = []
    current_filename = "unknown"
    current_lines = []

    for line in diff.splitlines():
        if line.startswith("diff --git"):
            if current_lines:
                sections.append((current_filename, "\n".join(current_lines)))
            parts = line.split(" b/")
            current_filename = parts[-1] if len(parts) > 1 else "unknown"
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_filename, "\n".join(current_lines)))

    chunks = []
    for filename, content in sections:
        tokens = estimate_tokens(content)
        if tokens <= max_tokens:
            chunks.append(DiffChunk(
                filename=filename,
                content=content,
                token_estimate=tokens,
            ))
        else:
            chunks.extend(split_into_chunks(filename, content, max_tokens))

    return chunks