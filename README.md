# spanish-dni-generator

```text
███████╗██████╗  █████╗ ███╗   ██╗██╗███████╗██╗  ██╗    ██╗██████╗
██╔════╝██╔══██╗██╔══██╗████╗  ██║██║██╔════╝██║  ██║    ██║██╔══██╗
███████╗██████╔╝███████║██╔██╗ ██║██║███████╗███████║    ██║██║  ██║
╚════██║██╔═══╝ ██╔══██║██║╚██╗██║██║╚════██║██╔══██║    ██║██║  ██║
███████║██║     ██║  ██║██║ ╚████║██║███████║██║  ██║    ██║██████╔╝
╚══════╝╚═╝     ╚═╝  ╚═╝╚═╝  ╚═══╝╚═╝╚══════╝╚═╝  ╚═╝    ╚═╝╚═════╝
```

A command-line tool for Spanish ID numbers: **generate** every valid-format
number, or **validate** one's control letter. Pure Python, standard library
only, and entirely offline — it never contacts any service.

- **`generate`** writes every valid-format DNI and NIE to text files, one per
  line: all 100,000,000 DNIs (`00000000T` to `99999999R`, 1 GB) and all
  30,000,000 NIEs (`X0000000T` to `Z9999999H`, 0.3 GB), each in its own file.
- **`validate`** checks that a DNI or NIE carries the correct control letter.

Generating both files takes about half a minute.

```text
DNI generator
  Output  all-dni-numbers.txt
  Range   00000000T → 99999999R
  Count   100,000,000 numbers
  Size    1.00 GB

  ███████████████░░░░░░░░░░░░░░░   52%   52,000,000 / 100,000,000   4.8M/s  ETA  11s
```

## DNI and NIE

A **DNI** (*Documento Nacional de Identidad*) number is eight digits followed
by a control letter, e.g. `12345678Z`.

A **NIE** (*Número de Identidad de Extranjero*), for foreign residents, is a
letter X, Y or Z, then seven digits, then a control letter, e.g. `X1234567L`.

Both control letters come from the same rule. Take the eight-digit value — for
a NIE, first replace the leading X, Y or Z with 0, 1 or 2 — then the letter is
its remainder modulo 23, looked up in this fixed sequence:

```text
remainder  0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22
letter     T R W A G M Y F P D X  B  N  J  Z  S  Q  V  H  L  C  K  E
```

For example 12345678 mod 23 is 14, so the DNI is `12345678Z`.

## Usage

Python 3 (tested with 3.14). Nothing to install.

### Generate

```bash
python3 main.py generate
```

writes `all-dni-numbers.txt` and `all-nie-numbers.txt` in the current folder.
To generate only one, or to choose the paths:

```bash
python3 main.py generate --only dni
python3 main.py generate --only nie
python3 main.py generate --dni-output /path/to/dni.txt --nie-output /path/to/nie.txt
```

**Behaviour**

- **Never overwrites.** If an output file already exists, the script stops
  before writing anything and changes nothing. Delete it or choose another path.
- **No partial files.** If a run is interrupted (Ctrl-C) or fails, for instance
  because the disk is full, the unfinished file is deleted; a file already
  finished is kept. Ctrl-C exits with code 130, any other error with code 1.
- **Terminal or pipe.** On a terminal it shows a live progress bar with speed
  and time left. When output is piped or redirected, it prints one plain line
  every 10% instead.
- **Colour** is used only on a terminal, and never when the
  [`NO_COLOR`](https://no-color.org) environment variable is set.
- **Banner.** `generate` prints an ASCII-art banner, but only on a terminal
  wide enough to hold it, never when output is piped. Turn it off with
  `--no-banner`.

### Validate

```bash
python3 main.py validate 12345678Z X1234567L
```

```text
✓ 12345678Z  valid DNI
✗ X1234567M  invalid NIE, letter should be L
```

It detects DNI or NIE automatically, accepts lower case and the dots, dashes or
spaces people write by hand (`12.345.678-Z`), and reports the letter each one
should carry. With no arguments it reads one ID per line from standard input:

```bash
printf '12345678Z\nX1234567L\n' | python3 main.py validate
```

The exit status is 0 only if every ID is valid, otherwise 1, so it works in
scripts and pipelines.

## Output format

- One ID per line, uppercase, no header.
- ASCII, Unix line endings (`\n`) on every platform.
- Each line is exactly 10 bytes (DNI: 8 digits + letter; NIE: prefix + 7 digits
  + letter). Line *n*, counting from 0, is the *n*-th number, so the file size
  is exactly the line count times ten, and line *n* can be read directly at
  byte offset `n × 10`.

```text
00000000T      X0000000T
00000001R      X0000001R
00000002W      X0000002W
…              …
99999999R      Z9999999H
```

## Limits

- These are every number the format allows, **not the IDs actually issued**.
  The files say nothing about whether a number belongs to anyone, and there is
  no public way to look that up: who holds which ID is protected personal data.
- **Numeric order is not the order of issue.** Lines are sorted by number, but
  a lower number does not mean an older ID: numbers are not known to have been
  issued in one nationwide sequence.

## License

[MIT](LICENSE).
