"""Hermes plugin: show what the last context compaction lost."""

from __future__ import annotations

from datetime import datetime

from .audit import Report, audit, compactions, text_of

_SHOWN = 6
_WIDTH = 160


def _reports(session_id: str, redact) -> list[Report]:
    from hermes_constants import get_hermes_home
    from persistence.conversation.messages import TranscriptRead, TranscriptView
    from persistence_assembly import open_persistence_reader

    # Reads only this chat and the sessions it was compacted from; the store is opened read-only.
    with open_persistence_reader(get_hermes_home()) as store:
        rows = store.messages.read_transcript(
            session_id, TranscriptRead(view=TranscriptView.ALL, include_lineage=True))
    rows = [row.as_wire_row() for row in rows]
    for row in rows:
        if row["role"] != "tool":  # tool output is never shown
            # Before anything is cut out of it: a fragment of a credential no longer looks like one.
            row["content"] = redact(text_of(row["content"]))
    return [audit(before, after) for before, after in compactions(rows)]


def _counts(report: Report) -> str:
    when = datetime.fromtimestamp(report.timestamp).strftime("%b %d, %H:%M")
    return (f"{when}: {len(report.messages)} of {report.messages_total} of your messages, "
            f"{len(report.values)} of {report.values_total} exact values")


def _render(report: Report) -> str:
    lines = [f"Lost in the compaction of {_counts(report)}."]
    for title, items in (
        ("Your messages, mostly gone", report.messages[::-1]),
        ("Exact values you gave", [v for v in report.values if v.said_by == "you"]),
        ("Exact values the agent had", [v for v in report.values if v.said_by != "you"]),
    ):
        if not items:
            continue
        lines += ["", f"{title}:"]
        for item in items[:_SHOWN]:
            text = item.text if len(item.text) <= _WIDTH else item.text[:_WIDTH - 1] + "…"
            lines.append(f"- {text}" + (f" (seen {item.times} times)" if item.times > 1 else ""))
        if len(items) > _SHOWN:
            lines.append(f"- and {len(items) - _SHOWN} more")
    if len(lines) == 1:
        lines += ["", "Nothing you said and no exact value is missing."]
    else:
        lines += ["", "Send back whatever still matters: the agent no longer sees it."]
    return "\n".join(lines)


def register(ctx) -> None:
    pending: set[str] = set()

    def redact(text: str) -> str:
        return ctx.redact_text(text, force=True)  # force: a chat reply leaves the machine

    def lost(raw_args: str = "", session_id: str = "") -> str:
        """/lost, /lost 2 (the one before), /lost all."""
        reports = _reports(session_id, redact) if session_id else []
        if not reports:
            return "No compaction in this chat yet, so nothing was lost."
        arg = raw_args.strip().lower()
        if arg == "all":
            return "\n".join(["Lost per compaction, newest first:"] + [
                f"{n}. {_counts(r)}" for n, r in enumerate(reversed(reports), 1)])
        if arg and not (arg.isdigit() and 1 <= int(arg) <= len(reports)):
            return f"Use /lost, /lost all, or /lost 1 to {len(reports)}."
        return redact(_render(reports[-int(arg or 1)]))

    def on_compaction(session_id: str = "", kind: str = "", **_) -> None:
        # Runs while the compaction still holds its lock, so only take a note here.
        if session_id and kind != "prune_tool_results":
            pending.add(session_id)

    def after_turn(session_id: str = "", **_) -> None:
        if session_id not in pending:
            return
        pending.discard(session_id)
        if not ctx.get_config("notice", True):
            return
        reports = _reports(session_id, redact)
        if not reports:
            return
        values = sum(v.said_by == "you" for v in reports[-1].values)
        if reports[-1].messages or values:
            ctx.post_message(f"The last compaction lost {len(reports[-1].messages)} of your messages and "
                             f"{values} exact values you gave. /lost shows them.")

    ctx.register_command("lost", lost, description="Show what the last compaction lost", args_hint="[all | number]")
    ctx.register_hook("post_compaction", on_compaction)
    ctx.register_hook("post_llm_call", after_turn)
