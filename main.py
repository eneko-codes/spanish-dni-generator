#!/usr/bin/env python3
"""
Generate or validate Spanish ID numbers (DNI and NIE).

A DNI (Documento Nacional de Identidad) number is eight digits plus a control
letter, e.g. 12345678Z. A NIE (Número de Identidad de Extranjero), for foreign
residents, is a letter X, Y or Z, then seven digits, then a control letter,
e.g. X1234567L.

Both control letters come from the same rule: take the eight-digit value
(for a NIE, replace the leading X/Y/Z with 0/1/2 first) modulo 23, and look it
up in a fixed table.

  generate   write every valid-format DNI and/or NIE to a file
  validate   check the control letter of one or more DNIs or NIEs

These are every number the format allows, not the IDs actually issued.
"""

import argparse
import contextlib
import math
import os
import re
import shutil
import sys
import time
from typing import Callable, NamedTuple, NoReturn, Optional, TextIO

# The control letter is CONTROL_LETTERS[value % 23]: the remainder indexes this
# fixed order, which is not alphabetical.
CONTROL_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
# A NIE's leading letter stands for a digit when computing its control letter.
NIE_PREFIXES = "XYZ"
NIE_PREFIX_VALUE = {letter: value for value, letter in enumerate(NIE_PREFIXES)}

# Every line is the same width: DNI = 8 digits + letter + newline, NIE = prefix
# + 7 digits + letter + newline. Both are 10 bytes, so a file's size is exactly
# its line count times ten, and line n can be read at byte offset n * 10.
BYTES_PER_LINE = 10
# Big enough that writing dominates the loop overhead, small enough to give
# about a hundred progress updates over the DNI run.
CHUNK_SIZE = 1_000_000
# Shell convention for a process stopped by SIGINT (128 + 2).
EXIT_INTERRUPTED = 130


def control_letter(value: int) -> str:
    """Return the control letter for an eight-digit value (0 to 99,999,999)."""
    return CONTROL_LETTERS[value % 23]


def format_dni(number: int) -> str:
    """Return a DNI from its number, e.g. format_dni(1) == '00000001R'."""
    return f"{number:08d}{control_letter(number)}"


def format_nie(number: int) -> str:
    """Return a NIE from a value 0..29,999,999, e.g. format_nie(0) == 'X0000000T'.

    The value's top digit (0, 1 or 2) chooses the prefix X, Y or Z, and the
    whole value is also what the control letter is computed from.
    """
    prefix = NIE_PREFIXES[number // 10_000_000]
    return f"{prefix}{number % 10_000_000:07d}{control_letter(number)}"


class Kind(NamedTuple):
    """One ID family: how many there are, how to format one, where it is written."""

    name: str
    total: int
    formatter: Callable[[int], str]
    default_output: str

    @property
    def first(self) -> str:
        return self.formatter(0)

    @property
    def last(self) -> str:
        return self.formatter(self.total - 1)

    @property
    def size_gigabytes(self) -> float:
        return self.total * BYTES_PER_LINE / 1e9


DNI = Kind("DNI", 100_000_000, format_dni, "all-dni-numbers.txt")
NIE = Kind("NIE", 30_000_000, format_nie, "all-nie-numbers.txt")


def format_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes}m {seconds:02d}s"


class Style:
    """ANSI colours for one stream, off when it is not a terminal or NO_COLOR is set."""

    def __init__(self, stream: TextIO) -> None:
        # https://no-color.org: any non-empty NO_COLOR value disables colour.
        self.enabled = stream.isatty() and not os.environ.get("NO_COLOR")
        self.accent_code = self._accent_code()

    @staticmethod
    def _accent_code() -> str:
        # A purple that stays readable on light and dark backgrounds. Use the
        # richest form the terminal advertises and fall back gracefully, so it
        # looks right everywhere: truecolor, then 256-colour, then the basic
        # magenta that every terminal supports.
        if os.environ.get("COLORTERM") in ("truecolor", "24bit"):
            return "38;2;157;124;216"  # medium purple #9d7cd8
        if "256color" in os.environ.get("TERM", ""):
            return "38;5;98"  # xterm-256 medium purple
        return "35"  # ANSI magenta

    def _apply(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.enabled else text

    def bold(self, text: str) -> str:
        return self._apply("1", text)

    def dim(self, text: str) -> str:
        return self._apply("2", text)

    def red(self, text: str) -> str:
        return self._apply("31", text)

    def green(self, text: str) -> str:
        return self._apply("32", text)

    def accent(self, text: str) -> str:
        return self._apply(self.accent_code, text)


class Progress:
    """A live progress bar on a terminal, or a line every 10% when output is piped."""

    BAR_MAXIMUM_WIDTH = 30
    BAR_MINIMUM_WIDTH = 10

    def __init__(self, total: int, stream: TextIO, style: Style) -> None:
        self.total = total
        self.stream = stream
        self.style = style
        self.interactive = stream.isatty()
        self.started = time.monotonic()
        self.next_milestone = total // 10
        self.bar_drawn = False

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def update(self, done: int) -> None:
        if self.interactive:
            self._draw_bar(done)
        elif done >= self.next_milestone:
            self.stream.write(f"  {done / self.total:4.0%}  {done:>11,} / {self.total:,}\n")
            self.stream.flush()
            self.next_milestone += self.total // 10

    def _draw_bar(self, done: int) -> None:
        elapsed = self.elapsed()
        rate = done / elapsed if elapsed > 0 else 0
        remaining = (self.total - done) / rate if rate > 0 else 0
        # Whole seconds: a decimal that changes on every redraw is just flicker.
        # "done" keeps the ETA's width, so the line does not jump at the end.
        time_left = f"ETA {math.ceil(remaining):>3}s" if done < self.total else "    done"
        statistics = (
            f"{done / self.total:4.0%}  {done:>11,} / {self.total:,}"
            f"  {rate / 1e6:4.1f}M/s  {time_left}"
        )
        # A line wider than the terminal wraps, and "\r" then only rewinds the
        # last row, so the bar shrinks to keep the whole line on one row.
        columns = shutil.get_terminal_size().columns
        width = max(self.BAR_MINIMUM_WIDTH, min(self.BAR_MAXIMUM_WIDTH, columns - len(statistics) - 6))
        filled = width * done // self.total
        bar = self.style.accent("█" * filled) + self.style.dim("░" * (width - filled))
        # \033[K clears what is left of the previous, possibly longer, line.
        self.stream.write(f"\r\033[K  {bar}  {statistics}")
        self.stream.flush()
        self.bar_drawn = True

    def close(self) -> None:
        """End the bar's line so that later output starts on a fresh one."""
        if self.bar_drawn:
            self.stream.write("\n")
            self.stream.flush()
            self.bar_drawn = False


# Figlet "ANSI Shadow" wordmark, shown at the top of a generate run.
BANNER = r"""
███████╗██████╗  █████╗ ███╗   ██╗██╗███████╗██╗  ██╗    ██╗██████╗
██╔════╝██╔══██╗██╔══██╗████╗  ██║██║██╔════╝██║  ██║    ██║██╔══██╗
███████╗██████╔╝███████║██╔██╗ ██║██║███████╗███████║    ██║██║  ██║
╚════██║██╔═══╝ ██╔══██║██║╚██╗██║██║╚════██║██╔══██║    ██║██║  ██║
███████║██║     ██║  ██║██║ ╚████║██║███████║██║  ██║    ██║██████╔╝
╚══════╝╚═╝     ╚═╝  ╚═╝╚═╝  ╚═══╝╚═╝╚══════╝╚═╝  ╚═╝    ╚═╝╚═════╝
"""
BANNER_TAGLINE = "Generate every valid-format DNI & NIE, or validate one — offline"


def print_banner(style: Style) -> None:
    """Print the wordmark, but only on a terminal wide enough to hold it."""
    lines = BANNER.strip("\n").splitlines()
    width = max(len(BANNER_TAGLINE), *(len(line) for line in lines))
    # Every glyph is a single-width character, so len() is the column count.
    # Skip the banner rather than let it wrap on a narrow terminal.
    if not sys.stdout.isatty() or shutil.get_terminal_size().columns < width:
        return
    print(style.accent("\n".join(lines)))
    print(style.dim(BANNER_TAGLINE))
    print()


def fail(message: str, exit_code: int = 1) -> NoReturn:
    style = Style(sys.stderr)
    print(f"{style.red('✗')} {message}", file=sys.stderr)
    sys.exit(exit_code)


def write_ids(output: TextIO, kind: Kind, progress: Progress) -> None:
    letters = CONTROL_LETTERS
    for start in range(0, kind.total, CHUNK_SIZE):
        end = min(start + CHUNK_SIZE, kind.total)
        # These mirror format_dni / format_nie, inlined because two function
        # calls per line cost about 30% of the DNI run (21 s against 27 s).
        if kind is DNI:
            output.writelines(f"{n:08d}{letters[n % 23]}\n" for n in range(start, end))
        else:
            prefixes = NIE_PREFIXES
            output.writelines(
                f"{prefixes[n // 10_000_000]}{n % 10_000_000:07d}{letters[n % 23]}\n"
                for n in range(start, end)
            )
        progress.update(end)


def generate_one(kind: Kind, path: str, style: Style) -> Progress:
    """Write every ID of one kind to ``path``. Returns the finished Progress."""
    # Mode "x" refuses to replace an existing file: a gigabyte of output is
    # never overwritten by accident. newline="\n" keeps Unix line endings on
    # every platform, so the file is always exactly the size announced.
    output = open(path, "x", encoding="ascii", newline="\n")
    print(style.bold(f"{kind.name} generator"))
    print(f"  {style.dim('Output')}  {path}")
    print(f"  {style.dim('Range ')}  {kind.first} → {kind.last}")
    print(f"  {style.dim('Count ')}  {kind.total:,} numbers")
    print(f"  {style.dim('Size  ')}  {kind.size_gigabytes:.2f} GB")
    print()
    progress = Progress(kind.total, sys.stdout, style)
    try:
        with output:
            write_ids(output, kind, progress)
    finally:
        # Even on an interrupt, end the bar's line so the error starts cleanly.
        progress.close()
    print()
    print(
        f"{style.green('✓')} Wrote {kind.total:,} {kind.name}s ({kind.size_gigabytes:.2f} GB) "
        f"to {style.bold(path)} in {format_duration(progress.elapsed())}"
    )
    return progress


def generate_command(arguments: argparse.Namespace) -> None:
    style = Style(sys.stdout)
    if not arguments.no_banner:
        print_banner(style)
    if arguments.only == "dni":
        plan = [(DNI, arguments.dni_output)]
    elif arguments.only == "nie":
        plan = [(NIE, arguments.nie_output)]
    else:
        plan = [(DNI, arguments.dni_output), (NIE, arguments.nie_output)]

    if len({path for _, path in plan}) != len(plan):
        fail("The DNI and NIE output paths must differ.")
    # Check both up front, so a bad second path is caught before the long first
    # file is written rather than after.
    for _, path in plan:
        if os.path.exists(path):
            fail(f"{path} already exists. Delete it or choose another path.")

    completed: list[str] = []
    started = time.monotonic()
    current = plan[0][1]
    try:
        for index, (kind, current) in enumerate(plan):
            if index:
                print()
            generate_one(kind, current, style)
            completed.append(current)
    except (KeyboardInterrupt, OSError) as error:
        # A partial file would look like a complete list, and it was created by
        # this run, so it is never anyone else's data: delete what did not finish
        # and name what, if anything, was kept whole.
        removed = [path for _, path in plan if path not in completed]
        for path in removed:
            with contextlib.suppress(FileNotFoundError):
                os.remove(path)
        detail = f"Removed the unfinished {'file' if len(removed) == 1 else 'files'}."
        if completed:
            detail += f" Kept {', '.join(completed)}."
        if isinstance(error, KeyboardInterrupt):
            fail(f"Interrupted. {detail}", EXIT_INTERRUPTED)
        fail(f"Could not write {current}: {error.strerror or error}. {detail}")

    if len(completed) > 1:
        total = sum(kind.total for kind, _ in plan)
        gigabytes = total * BYTES_PER_LINE / 1e9
        print()
        print(
            f"{style.green('✓')} All done: {total:,} numbers, {gigabytes:.2f} GB, "
            f"in {format_duration(time.monotonic() - started)}"
        )


class Verdict(NamedTuple):
    text: str
    kind: Optional[str]  # "DNI", "NIE", or None when the format is wrong
    valid: bool
    expected: Optional[str]  # the letter it should carry, or None


DNI_FORMAT = re.compile(r"\A(\d{8})([A-Z])\Z")
NIE_FORMAT = re.compile(r"\A([XYZ])(\d{7})([A-Z])\Z")


def check(text: str) -> Verdict:
    """Classify a DNI or NIE and say whether its control letter is correct."""
    # Accept the dots, dashes and spaces people write by hand: 12.345.678-Z.
    cleaned = re.sub(r"[\s.\-]", "", text).upper()
    match = DNI_FORMAT.match(cleaned)
    if match:
        expected = control_letter(int(match.group(1)))
        return Verdict(text, "DNI", match.group(2) == expected, expected)
    match = NIE_FORMAT.match(cleaned)
    if match:
        value = NIE_PREFIX_VALUE[match.group(1)] * 10_000_000 + int(match.group(2))
        expected = control_letter(value)
        return Verdict(text, "NIE", match.group(3) == expected, expected)
    return Verdict(text, None, False, None)


def validate_command(arguments: argparse.Namespace) -> None:
    style = Style(sys.stdout)
    identifiers = arguments.ids
    if not identifiers:
        # With no arguments, read one ID per line from stdin, so a file can be
        # piped in. But only when stdin is piped: on a bare terminal, reading
        # would just block and look like a hang, so explain how to use it.
        if sys.stdin.isatty():
            fail("No DNI or NIE given. Pass them as arguments (validate 12345678Z) or pipe a list in.")
        identifiers = [line.strip() for line in sys.stdin if line.strip()]
    if not identifiers:
        fail("No DNI or NIE found in the input.")

    width = min(max(len(identifier) for identifier in identifiers), 20)
    all_valid = True
    for text in identifiers:
        verdict = check(text)
        label = f"{text:<{width}}"
        if verdict.kind is None:
            all_valid = False
            print(f"{style.red('✗')} {label}  not a DNI or NIE")
        elif verdict.valid:
            print(f"{style.green('✓')} {label}  valid {verdict.kind}")
        else:
            all_valid = False
            print(f"{style.red('✗')} {label}  invalid {verdict.kind}, letter should be {verdict.expected}")

    sys.exit(0 if all_valid else 1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    generate = subcommands.add_parser(
        "generate",
        help="write every valid-format DNI and/or NIE to a file",
        description="Write every valid-format DNI and/or NIE to a file (both by default).",
    )
    generate.add_argument(
        "--only",
        choices=["dni", "nie"],
        help="generate only DNIs or only NIEs (default: both, to separate files)",
    )
    generate.add_argument(
        "--dni-output", default=DNI.default_output, metavar="PATH",
        help="path for the DNI file (default: %(default)s)",
    )
    generate.add_argument(
        "--nie-output", default=NIE.default_output, metavar="PATH",
        help="path for the NIE file (default: %(default)s)",
    )
    generate.add_argument(
        "--no-banner", action="store_true",
        help="do not print the ASCII-art banner",
    )
    generate.set_defaults(func=generate_command)

    validate = subcommands.add_parser(
        "validate",
        help="check the control letter of one or more DNIs or NIEs",
        description="Check the control letter of each DNI or NIE. Exit status is 0 only if all are valid.",
    )
    validate.add_argument(
        "ids", nargs="*", metavar="ID",
        help="DNIs or NIEs to check (default: read one per line from stdin)",
    )
    validate.set_defaults(func=validate_command)

    return parser


def main() -> None:
    arguments = build_parser().parse_args()
    arguments.func(arguments)


if __name__ == "__main__":
    main()
