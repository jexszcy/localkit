# ToolKits: product context

Written without an interview, from the repository and the owner's requests. Lines marked
(inferred) are assumptions to confirm or correct.

## What it is

A Windows desktop hub of 13 small tools that run locally: file organising, renaming, duplicates,
archives, notes, conversion, PDF and image work, cleanup, maintenance, monitoring, passwords,
and a local assistant. No accounts, no cloud, no telemetry.

## Register

product (app UI; the person is completing a task)

## Platform

Windows 10/11 desktop, PySide6 widgets. Minimum window 1020 x 700.

## Who uses it (inferred)

The owner and people like them: comfortable with Windows, using a tool occasionally, wanting it
done in a few steps without reading instructions, and without worrying about losing files.

## Principles

- Show what will happen before files change; never overwrite; confirm permanent deletion.
- One click from any tool to any other.
- Say plainly when a result will be less than the original (for example "text only").
- Flat and modern (owner's request): tone and hairlines separate things, not shadows.

## Accessibility (inferred target)

Keyboard reachable, visible focus, text contrast of at least 4.5:1, motion off when Windows
animations are off.
