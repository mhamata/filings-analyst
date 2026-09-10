"""A bounded view of printed proxy rows, without estimating institutional totals."""
from __future__ import annotations

from dataclasses import dataclass
import re

from api.ownership_schemas import DisclosedHolder, OwnershipDisclosure

MAX_HOLDERS = 25
MAX_COLUMNS = 128
OWNER = re.compile(r"name.{0,65}beneficial.{0,20}owner", re.I)
PERCENT = re.compile(r"percent|percentage|%", re.I)
SHARES = re.compile(r"\bshares?\b", re.I)
CLASS = re.compile(r"class\s+(?!(?:of|stock|shares|common|outstanding|beneficial)\b)[a-z0-9-]+(?:\s+common\s+(?:stock|shares))?|common\s+(?:stock|shares)", re.I)
MARKERS = re.compile(r"\(\d{1,3}\)|[*†‡]")
GROUP = re.compile(r"\b(?:all|total)\b.*\b(?:directors|officers|executives|group)\b|\bas a group\b|^total$", re.I)


@dataclass(frozen=True)
class Cell:
    text: str
    row: int
    column: int


def _grid(table: OwnershipDisclosure) -> list[list[Cell | None]]:
    """Expand source spans while retaining each physical cell's exact identity."""
    if not table.rows or len(table.rows) > 100:
        raise ValueError("Source table exceeds summary bounds.")
    grid: list[list[Cell | None]] = [[None] * MAX_COLUMNS for _ in table.rows]
    width = 0
    for row_index, row in enumerate(table.rows):
        cursor = 0
        for column_index, text in enumerate(row):
            while cursor < MAX_COLUMNS and grid[row_index][cursor] is not None:
                cursor += 1
            colspan = table.colspans[row_index][column_index] if table.colspans else 1
            rowspan = table.rowspans[row_index][column_index] if table.rowspans else 1
            if colspan < 1 or rowspan < 1 or cursor + colspan > MAX_COLUMNS or row_index + rowspan > len(grid):
                raise ValueError("Source spans exceed summary bounds.")
            cell = Cell(text.strip(), row_index, column_index)
            for target_row in range(row_index, row_index + rowspan):
                for target_column in range(cursor, cursor + colspan):
                    if grid[target_row][target_column] is not None:
                        raise ValueError("Source table contains overlapping spans.")
                    grid[target_row][target_column] = cell
            cursor += colspan
            width = max(width, cursor)
    return [row[:width] for row in grid]


def _text(row: list[Cell | None], columns: list[int]) -> str:
    cells = list(dict.fromkeys(row[column] for column in columns if row[column] and row[column].text))
    # A physical value spanning two different column meanings is ambiguous.
    if any(any(value == cell and index not in columns for index, value in enumerate(row)) for cell in cells):
        raise ValueError("A value crosses source-column meanings.")
    return " ".join(cell.text for cell in cells)


def _holder_identity(name: str) -> str:
    return " ".join(re.findall(r"\w+", MARKERS.sub("", name).casefold()))


def _value_text(grid: list[list[Cell | None]], row_index: int, columns: list[int], owner_columns: list[int]) -> str:
    """A shared physical value cannot become a separate value for every owner."""
    cells = {grid[row_index][column] for column in columns if grid[row_index][column] and grid[row_index][column].text}
    for cell in cells:
        owners = {_holder_identity(_text(row, owner_columns)) for row in grid if cell in row}
        if len(owners - {""}) > 1:
            raise ValueError("A source value spans different beneficial owners.")
    return _text(grid[row_index], columns)


def _class(label: str) -> str | None:
    matches = list(dict.fromkeys(match.group(0) for match in CLASS.finditer(label)))
    specific = [value for value in matches if value.lower().startswith("class ")]
    if specific:
        # An ambiguous class is not a generic share column. Refuse the summary
        # rather than pairing two incompatible labels through a missing value.
        identifiers = {re.match(r"class\s+([a-z0-9-]+)", value, re.I).group(1).casefold() for value in specific}
        if len(identifiers) != 1:
            raise ValueError("A source header combines incompatible share classes.")
        return max(specific, key=len)
    return matches[0] if len(matches) == 1 else None


def _class_key(label: str) -> str | None:
    printed = _class(label)
    if not printed:
        return None
    specific = re.match(r"class\s+([a-z0-9-]+)", printed, re.I)
    return "class:"+specific[1].casefold() if specific else "common"


def _share_columns(shares: list[tuple[str, list[int]]], percentages: list[tuple[str, list[int]]], label: str) -> list[list[int]]:
    interest_class = _class_key(label)
    matches = []
    for share_label, columns in shares:
        share_class = _class_key(share_label)
        if re.search(r"\b(?:all\s+(?:share\s+)?classes|classes\s+of|combined|aggregate)\b", share_label, re.I):
            continue
        if share_class is not None and share_class == interest_class:
            matches.append(columns)
        elif (share_class is None and interest_class in {None, "common"}
                and len(shares) == len(percentages) == 1 and not re.search(r"\bvoting\b", label, re.I)):
            # The old single-column fallback attached all-class/unqualified
            # totals to a specific Class A/B interest. Only generic/common
            # headings can share this unqualified one-column interpretation.
            matches.append(columns)
    return matches


def _qualified_value(text: str, *, percentage: bool) -> bool:
    """Retain printed numbers and footnote markers, never prose footer values."""
    if not text:
        return True
    if re.fullmatch(r"[*†‡](?:\s*\(\d{1,3}\))*", text):
        return True
    numeric = MARKERS.sub("", text).strip()
    suffix = r"\s*%?" if percentage else ""
    return bool(re.fullmatch(r"[<>=~≤≥≈]?\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?" + suffix, numeric))


def _observation(table: OwnershipDisclosure, name: str, markers: list[str]) -> str | None:
    # A table-wide as-of date is not evidence of each holder's observation date.
    holder = _holder_identity(name)
    candidates = []
    for marker in markers:
        passages = re.findall(re.escape(marker) + r"\s*(.*?)(?=\(\d{1,3}\)|[*†‡]|$)", table.footnotes, re.S)
        if len(passages) != 1 or not holder:
            continue
        dates = list(re.finditer(r"\bas of\s+[A-Z][a-z]+\s+\d{1,2},?\s+\d{4}\b", passages[0], re.I))
        if len(dates) == 1:
            owner_text = passages[0][:dates[0].start()].strip().rstrip(".,:;")
            # Match a complete named observation, not a substring of Fund II
            # or Fund Advisors. More complex footnotes stay visibly qualified.
            for suffix in (" holdings", " ownership", " shares"):
                if owner_text.endswith(suffix):
                    owner_text = owner_text[:-len(suffix)]
                    break
            if _holder_identity(owner_text) == holder:
                candidates.append(dates[0][0])
    return candidates[0] if len(set(candidates)) == 1 else None


def _table_holders(table: OwnershipDisclosure) -> list[DisclosedHolder]:
    grid = _grid(table)
    owners = list(dict.fromkeys(cell for row in grid[:12] for cell in row if cell and OWNER.search(cell.text)))
    if len(owners) != 1:
        raise ValueError("A single beneficial-owner heading was not identified.")
    owner = owners[0]
    owner_columns = [index for index, cell in enumerate(grid[owner.row]) if cell == owner]
    body_start = None
    for index in range(owner.row + 1, min(len(grid), 13)):
        name = _text(grid[index], owner_columns)
        values = [cell.text for column, cell in enumerate(grid[index]) if column not in owner_columns and cell]
        if name and not OWNER.search(name) and any(re.fullmatch(r"[<>=~\s]*[\d,.]+\s*%?(?:\s*\(\d+\))*|[*†‡]", value) for value in values):
            body_start = index
            break
    if body_start is None:
        raise ValueError("The source's header and holder rows were not unambiguous.")
    groups: dict[tuple[Cell, ...], list[int]] = {}
    for column in range(len(grid[0])):
        if column in owner_columns:
            continue
        chain = tuple(dict.fromkeys(row[column] for row in grid[owner.row:body_start] if row[column] and row[column].text))
        if chain:
            groups.setdefault(chain, []).append(column)
    percentages, shares = [], []
    for chain, columns in groups.items():
        label = " · ".join(cell.text for cell in chain)
        if PERCENT.search(label):
            _class(label)
            percentages.append((label, columns))
        elif SHARES.search(label):
            _class(label)
            shares.append((label, columns))
    if not percentages or len(percentages) > 6 or len({label.casefold() for label, _columns in percentages}) != len(percentages):
        raise ValueError("Ownership or voting-interest columns were not identified.")
    records = []
    for row_index in range(body_start, len(grid)):
        name = _text(grid[row_index], owner_columns)
        if not name or OWNER.search(name) or GROUP.search(name):
            continue
        for interest_index, (label, columns) in enumerate(percentages):
            printed = _value_text(grid, row_index, columns, owner_columns)
            share_columns = _share_columns(shares, percentages, label)
            share_text = _value_text(grid, row_index, share_columns[0], owner_columns) if len(share_columns) == 1 else ""
            if not printed and not share_text:
                continue
            if not _qualified_value(printed, percentage=True) or not _qualified_value(share_text, percentage=False):
                continue
            markers = list(dict.fromkeys(MARKERS.findall(" ".join((name, printed, share_text)))))
            records.append(DisclosedHolder(id=f"{table.id}-row-{row_index}-interest-{interest_index}",
                disclosure_id=table.id, row_index=row_index, holder_name_as_printed=name,
                share_class_as_printed=_class(label), interest_label_as_printed=label,
                shares_as_printed=share_text or None, ownership_as_printed=printed or None,
                footnote_markers=markers, observation_text=_observation(table, name, markers)))
    return records


def disclosed_holders(tables: list[OwnershipDisclosure]) -> tuple[list[DisclosedHolder], list[str]]:
    records, notes = [], []
    proxies = [table for table in tables if table.form == "DEF 14A"]
    for table in proxies:
        if table.limited:
            notes.append("The proxy table is truncated; use the complete original source for holder details.")
            continue
        try:
            records.extend(_table_holders(table))
        except (ValueError, IndexError, TypeError):
            notes.append("A proxy table's columns could not be summarized unambiguously. Its printed rows remain available below.")
    if len(records) > MAX_HOLDERS:
        notes.append(f"Holder summary is limited to the first {MAX_HOLDERS} class-specific source rows; use the full table for additional rows.")
    if not proxies:
        notes.append("No supported proxy ownership table is available for a compact holder summary.")
    return records[:MAX_HOLDERS], list(dict.fromkeys(notes))
