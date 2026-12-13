import re
from dataclasses import dataclass

from .equation_renderer import equation_rows


MATH = re.compile(r"(?<!\\)(?:\$\$(.+?)\$\$|\\\[(.+?)\\\]|\$([^\n$]+?)\$|\\\(([^\n]+?)\\\))", re.S)
TOKEN = re.compile(r"\ue000(\d+)\ue001")


@dataclass
class Block:
    kind: str
    text: str = ""
    rows: list[list[str]] | None = None


def parse_markdown(text: str, title: str) -> tuple[list[Block], list[str]]:
    maths: list[str] = []

    def protect(match: re.Match) -> str:
        expression = next(value for value in match.groups() if value is not None)
        first = len(maths)
        rows = equation_rows(expression) or [expression]
        maths.extend(rows)
        tokens = [f"\ue000{index}\ue001" for index in range(first, len(maths))]
        if match[1] is not None or match[2] is not None or len(tokens) > 1:
            return "\n" + "\n".join(tokens) + "\n"
        return tokens[0]

    lines = MATH.sub(protect, text).splitlines()
    blocks: list[Block] = []

    def title_key(value: str) -> str:
        return re.sub(r"[^\w]+", " ", value.casefold()).strip()

    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line:
            continue
        if "|" in line and index < len(lines) and re.fullmatch(r"\s*\|?[\s:| -]*-{3,}[\s:| -]*", lines[index]):
            rows = [[cell.strip() for cell in line.strip("|").split("|")]]
            index += 1
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                rows.append([cell.strip() for cell in lines[index].strip().strip("|").split("|")])
                index += 1
            blocks.append(Block("table", rows=rows))
        elif match := TOKEN.fullmatch(line):
            blocks.append(Block("math", maths[int(match[1])]))
        elif heading := re.fullmatch(r"#{1,6}\s+(.+?)\s*#*", line):
            key = title_key(heading[1])
            if re.sub(r"^lesson \d+ ", "", key) != title_key(title):
                blocks.append(Block("heading", heading[1]))
        elif bullet := re.match(r"[-*+•]\s+(.+)", line):
            blocks.append(Block("bullet", bullet[1]))
        else:
            blocks.append(Block("text", re.sub(r"^>\s*", "", line)))
    return blocks, maths
