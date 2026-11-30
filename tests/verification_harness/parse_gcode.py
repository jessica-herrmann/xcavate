"""Tokenize an X-CAVATE G-code file into normalized Move records.

Every non-blank, non-comment line becomes one ``Move`` record, including
non-motion lines (``G90``, ``G92``, Aerotech ``Enable``/``BRAKE``/``DWELL``,
``$COM=..``).  Only records with ``cmd == "G1"`` are motion; comparisons
between pipelines are made on those (see ``compare.py``).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Move:
    line_no: int
    cmd: str
    x: float | None
    y: float | None
    z: float | None
    a: float | None
    b: float | None
    f: float | None
    e: float | None
    p: float | None
    raw: str
    # Distance mode in force for this line: False = absolute (G90),
    # True = relative (G91).  Set by a preceding ``G90``/``G91`` line or by a
    # ``G90``/``G91`` word that prefixes the command on the same line
    # (``G91 G1 A0.5 F0.25``).
    relative: bool = False


def _strip_comment(line: str) -> str:
    idx = line.find(";")
    if idx >= 0:
        line = line[:idx]
    return line.strip()


def _coerce(token: str) -> tuple[str, float] | None:
    """Split a G-code token like 'X1.5' into ('X', 1.5). Return None if malformed."""
    if not token:
        return None
    head, rest = token[0].upper(), token[1:]
    if not rest:
        return None
    try:
        return head, float(rest)
    except ValueError:
        return None


def _tokenize(line: str) -> list[str]:
    return line.split()


def parse_text(text: str) -> list[Move]:
    moves: list[Move] = []
    relative = False  # G90 (absolute) until a G91 is seen
    for line_no, raw in enumerate(text.splitlines(), start=1):
        clean = _strip_comment(raw)
        if not clean:
            continue
        tokens = _tokenize(clean)
        if not tokens:
            continue
        cmd = tokens[0].upper()
        if cmd == "G90":
            relative = False
        elif cmd == "G91":
            relative = True
        arg_start = 1
        if len(tokens) >= 2:
            second = tokens[1]
            if (
                len(second) >= 2
                and second[0].upper() in ("G", "M")
                and second[1:].replace(".", "").isdigit()
            ):
                cmd = second.upper()
                arg_start = 2
        coords: dict[str, float | None] = {
            "X": None, "Y": None, "Z": None, "A": None, "B": None,
            "F": None, "E": None, "P": None,
        }
        for tok in tokens[arg_start:]:
            parsed = _coerce(tok)
            if parsed is None:
                continue
            head, val = parsed
            if head in coords:
                coords[head] = val
        moves.append(Move(
            line_no=line_no,
            cmd=cmd,
            x=coords["X"], y=coords["Y"], z=coords["Z"],
            a=coords["A"], b=coords["B"],
            f=coords["F"], e=coords["E"], p=coords["P"],
            raw=raw.strip(),
            relative=relative,
        ))
    return moves


def parse(path: str | Path) -> list[Move]:
    return parse_text(Path(path).read_text())
