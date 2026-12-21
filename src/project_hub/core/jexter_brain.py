"""Optional local brain for BIT: turns natural requests into validated commands or chat.

Runs the downloaded llama-completion.exe on a local GGUF model. No network here, and
anything the model suggests is parsed back through BIT's fixed command set: the
brain can never invent shell commands, scripts, or free-form actions.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .jexter import (
    _ALIASES,
    Command,
    known_open_target,
    parse_command,
)
from .jexter_downloads import (
    active_brain,
    brain_exe,
    brain_model_path,
)

_ALLOWED_KINDS = {
    "open", "focus", "close", "list_windows", "lock", "screenshot", "help", "find", "web",
}
_MAX_STEPS = 5
_HISTORY_CHARS = 140
_SYSTEM = (
    "You are BIT, a local Windows command router. Reply with CMD: lines or one SAY: line.\n"
    "If the user greets or chats and also asks for actions, write one short SAY: line first, "
    "then one CMD: line per step (at most 5).\n"
    "Use CMD: only when the user asks to open an app, folder, website or file, find a folder or "
    "file, switch to or close a window, list windows, take a screenshot, lock the PC, or show help.\n"
    "Actions: open notepad|calculator|paint|explorer|settings|task manager|cmd|powershell|"
    "control panel|chrome|edge|word|excel|<website>|<name> folder|<path>; find <name>; "
    "switch to <window>; close <window>; list windows; screenshot; lock pc; help; "
    "search the web for <words>\n"
    "For several steps write one CMD: line per step, in order, at most 5.\n"
    "Earlier turns of this conversation come first. Use them to understand follow-ups: if the "
    "user says the thing is a website or an online service, search the web for its name.\n"
    "For anything else reply: SAY: <one short friendly sentence>. Never invent facts. "
    "When unsure, use SAY:."
)
_SHOTS = (
    ("open the calculator please", "CMD: open calculator"),
    ("close the notepad window", "CMD: close notepad"),
    ("switch to chrome", "CMD: switch to chrome"),
    ("lock my computer", "CMD: lock pc"),
    ("open edge browser then open facebook", "CMD: open edge\nCMD: open facebook"),
    (
        "good day bit, can you open my edge browser and search for facebook",
        "SAY: Good day! Opening Edge and Facebook for you.\nCMD: open edge\nCMD: open facebook",
    ),
    ("open files explorer, edge and word", "CMD: open explorer\nCMD: open edge\nCMD: open word"),
    ("can you find my downloads folder", "CMD: find downloads folder"),
    ("open my projects folder", "CMD: open projects folder"),
    ("open app store connect", "CMD: open app store connect"),
    ("it's a website", "CMD: search the web for app store connect"),
    ("okay", "SAY: Okay! What would you like me to do?"),
    ("good morning bit", "SAY: Good morning! How can I help?"),
    ("play some music", "SAY: I cannot play music, but I can open apps."),
    ("what time is it?", "SAY: I cannot check the time yet."),
    ("what is the weather?", "SAY: I cannot check the weather."),
)
_ACTION_RE = re.compile(
    r"\b(?:open|launch|start|run|close|quit|exit|switch|focus|show|list|find|locate|where|"
    r"search|look\s+up|web\s?site|online|"
    r"screenshot|screen\s?shot|capture|screen|lock|secur|away|afk|"
    r"minimi[sz]e|maximi[sz]e|bring|go\s+to|help|commands?|windows?)\b",
    re.IGNORECASE,
)
_PREFIX_RE = re.compile(r"^\s*(CMD|SAY)\s*:\s*(.*)$", re.IGNORECASE)
_WAKE_NOISE_RE = re.compile(r"\A(?:hey|hi|hello|ok|okay|yo)[\s,]+bit\b[\s,!.:;-]*", re.IGNORECASE)


class BrainError(Exception):
    """The local brain could not run or answer; the message is safe to show the user."""


class BrainCancelled(BrainError):
    """The user navigated away or closed the app while the brain was running."""


@dataclass(frozen=True)
class BrainResult:
    command: Command | None = None
    reply: str = ""
    commands: tuple[Command, ...] = ()  # every step in order; `command` is the first one


def _clean_input(text: str) -> str:
    cleaned = " ".join(text.split())[:500]
    cleaned = cleaned.replace("<|", "<").replace("|>", ">")
    return _WAKE_NOISE_RE.sub("", cleaned).strip()


def build_prompt(text: str, history: Sequence[tuple[str, str]] = ()) -> str:
    """ChatML prompt with a few examples, the recent conversation, and thinking disabled.

    history: (role, text) pairs, role "user" or "jexter", oldest first; empty after
    "Clear conversation".
    """
    parts = [f"<|im_start|>system\n{_SYSTEM}<|im_end|>\n"]
    for user, answer in _SHOTS:
        parts.append(
            f"<|im_start|>user\n{user}<|im_end|>\n"
            f"<|im_start|>assistant\n<think>\n\n</think>\n\n{answer}<|im_end|>\n"
        )
    for role, content in history:
        content = _clean_input(content)[:_HISTORY_CHARS]
        if not content:
            continue
        if role == "user":
            parts.append(f"<|im_start|>user\n{content}<|im_end|>\n")
        else:
            parts.append(
                f"<|im_start|>assistant\n<think>\n\n</think>\n\nSAY: {content}<|im_end|>\n"
            )
    parts.append(
        f"<|im_start|>user\n{_clean_input(text)}<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    return "".join(parts)


def _target_terms(target: str) -> set[str]:
    folded = target.casefold()
    terms = set(re.findall(r"[a-z0-9]+", folded))
    ident = _ALIASES.get(folded)
    if ident is None:
        for alias, value in _ALIASES.items():
            if folded == alias or folded.endswith(" " + alias):
                ident = value
                break
    if ident is not None:
        for alias, value in _ALIASES.items():
            if value == ident:
                terms.update(re.findall(r"[a-z0-9]+", alias))
    else:
        path = Path(os.path.expandvars(target)).expanduser()
        terms.update(re.findall(r"[a-z0-9]+", path.stem.casefold()))
    return {term for term in terms if len(term) >= 2 or term.isdigit()}


def _plausible(user_text: str, command: Command) -> bool:
    """Reject wildly mismatched brain commands (tiny models sometimes guess)."""
    if command.kind == "help":
        return True
    low = " ".join(user_text.casefold().split()).rstrip(".!?,;: ")
    if _ACTION_RE.search(low):
        return True
    if command.kind in {"open", "focus", "close"}:
        return any(
            re.search(rf"\b{re.escape(term)}\b", low)
            for term in _target_terms(command.target)
        )
    return False


def _validate_command(user_text: str, body: str) -> Command | None:
    body = " ".join(body.strip().split())
    if not body:
        return None
    candidate = parse_command(body)
    if candidate is None or candidate.kind == "unknown":
        candidate = parse_command(f"open {body}")
    if candidate is None or candidate.kind not in _ALLOWED_KINDS:
        return None
    if candidate.kind == "open" and not known_open_target(candidate.target):
        return None
    if not _plausible(user_text, candidate):
        return None
    return candidate


def _clean_output(output: str) -> str:
    cleaned = output.replace("[end of text]", "").replace("<|im_end|>", "")
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    for line in lines:
        if _PREFIX_RE.match(line):
            return line
    return lines[0] if lines else ""


def _clean_say(text: str) -> str:
    text = " ".join(text.split()).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


def _resolve(user_text: str, output: str) -> BrainResult:
    cleaned = output.replace("[end of text]", "").replace("<|im_end|>", "")
    say = ""
    bodies: list[str] = []
    saw_prefix = False
    for raw_line in cleaned.splitlines():
        found = _PREFIX_RE.match(raw_line.strip())
        if not found:
            continue
        saw_prefix = True
        kind, body = found.group(1).upper(), found.group(2).strip()
        if kind == "SAY":
            if not say and body:
                say = _clean_say(body)
        else:
            bodies.append(body)
    if saw_prefix:
        if not bodies:
            return BrainResult(reply=say) if say else BrainResult()
        if len(bodies) > _MAX_STEPS:
            return BrainResult(reply=say)
        steps = [_validate_command(user_text, body) for body in bodies]
        if not all(steps):  # a half-valid plan is never run; keep any reply
            return BrainResult(reply=say)
        return BrainResult(command=steps[0], commands=tuple(steps), reply=say)
    line = _clean_output(output)
    if not line:
        return BrainResult()
    match = _PREFIX_RE.match(line)
    if match:
        kind, body = match.group(1).upper(), match.group(2).strip()
        if kind == "CMD":
            candidate = _validate_command(user_text, body)
            return BrainResult(
                command=candidate,
                commands=(candidate,) if candidate is not None else (),
            )
        return BrainResult(reply=_clean_say(body))
    candidate = _validate_command(user_text, line)
    if candidate is not None:
        return BrainResult(command=candidate, commands=(candidate,))
    return BrainResult(reply=_clean_say(line))


def _llama_command(exe: Path, model_path: Path, prompt: str) -> list[str]:
    return [
        str(exe),
        "-m",
        str(model_path),
        "-p",
        prompt,
        "-no-cnv",
        "--temp",
        "0",
        "-n",
        "160",
        "--no-display-prompt",
        "--simple-io",
        "--offline",
        "-c",
        "1536",
        "-t",
        str(min(8, os.cpu_count() or 4)),
        "--no-warmup",
    ]


def _stop_process(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        proc.communicate(timeout=2)
        return
    except (subprocess.TimeoutExpired, OSError, ValueError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.communicate(timeout=1)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        pass


def _complete(
    prompt: str,
    exe: Path,
    model_path: Path,
    *,
    timeout: float,
    cancelled: Callable[[], bool] | None,
) -> str:
    creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(
            _llama_command(exe, model_path, prompt),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creation,
        )
    except OSError as exc:
        raise BrainError(f"Couldn't start the local brain: {exc}") from exc
    deadline = time.monotonic() + timeout
    while True:
        if cancelled is not None and cancelled():
            _stop_process(proc)
            raise BrainCancelled("The local brain request was stopped.")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _stop_process(proc)
            raise BrainError("The local brain took too long and was stopped.")
        try:
            stdout, stderr = proc.communicate(timeout=min(0.1, remaining))
            break
        except subprocess.TimeoutExpired:
            continue
    if proc.returncode != 0:
        detail = ((stderr or "").strip().splitlines() or ["no details"])[-1]
        raise BrainError(f"The local brain failed: {detail}")
    return stdout or ""


def interpret(
    text: str,
    *,
    timeout: float = 180,
    cancelled: Callable[[], bool] | None = None,
    base: Path | None = None,
    history: Sequence[tuple[str, str]] = (),
) -> BrainResult:
    """Ask the local brain about a line without a deterministic command."""
    exe = brain_exe(base)
    if not exe.is_file():
        raise BrainError("The local brain isn't installed yet. Open BIT setup first.")
    model = active_brain(base)
    if model is None:
        raise BrainError("No brain model is selected. Open BIT setup first.")
    prompt = build_prompt(text, history)
    output = _complete(
        prompt,
        exe,
        brain_model_path(model, base),
        timeout=timeout,
        cancelled=cancelled,
    )
    return _resolve(text, output)
