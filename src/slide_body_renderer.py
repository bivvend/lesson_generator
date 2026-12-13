import math
import re
from dataclasses import dataclass
from io import BytesIO

from pptx.dml.color import RGBColor
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from .equation_renderer import editable_math, equation_png
from .slide_markdown import TOKEN, Block


FORMATTING = re.compile(
    r"\*\*(?=\S)[^*\n]+?(?<=\S)\*\*|(?<!\w)__(?=[^\s_])[^_\n]+?(?<=\S)__(?!\w)"
    r"|\*(?=\S)[^*\n]+?(?<=\S)\*|(?<!\w)_(?=[^\s_])[^_\n]+?(?<=\S)_(?!\w)|"
    + TOKEN.pattern
)


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    baseline: int = 0


@dataclass
class Row:
    kind: str
    runs: list[Run] | None = None
    cells: list[list[list[Run]]] | None = None
    image: tuple[BytesIO, float, float] | None = None
    number: int | None = None


class SlideBodyRenderer:
    def __init__(self, config: dict, slide_id: str, warnings: list[str]):
        self.config = config
        self.slide_id = slide_id
        self.warnings = warnings
        self.failed_equations: list[str] = []

    def _runs(self, text: str, maths: list[str], bold: bool = False, italic: bool = False):
        offset = 0
        for match in FORMATTING.finditer(text):
            if match.start() > offset:
                yield Run(text[offset:match.start()], bold, italic)
            token = match[0]
            if token_match := TOKEN.fullmatch(token):
                expression = maths[int(token_match[1])]
                runs = editable_math(expression)
                if runs is None:
                    yield expression
                else:
                    yield from (Run(run.text, bold, italic, run.baseline) for run in runs)
            else:
                is_bold = token.startswith(("**", "__"))
                trim = 2 if is_bold else 1
                yield from self._runs(token[trim:-trim], maths, bold or is_bold, italic or not is_bold)
            offset = match.end()
        if offset < len(text):
            yield Run(text[offset:], bold, italic)

    def _equation(self, expression: str) -> Row:
        try:
            return Row("equation", image=equation_png(
                expression, dpi=self.config.get("math_dpi", 300),
                size=self.config.get("math_size_pt", 22),
                font=self.config.get("math_font", "stix"),
            ))
        except (ImportError, RuntimeError, ValueError, OSError) as exc:
            self.warnings.append(f"{self.slide_id}: cannot render equation {expression!r}: {exc}")
            self.failed_equations.append(expression)
            return Row("text", [Run("[Equation unavailable — see teacher notes]", italic=True)])

    def prepare(self, blocks: list[Block], maths: list[str]) -> list[Row]:
        rows = []
        for block in blocks:
            if block.kind == "math":
                native = editable_math(block.text)
                if native is None:
                    rows.append(self._equation(block.text))
                else:
                    rows.append(Row("math", [Run(run.text, baseline=run.baseline) for run in native]))
            elif block.kind == "table":
                cells = []
                equations = []
                for line in block.rows:
                    cell_row = []
                    for cell in line:
                        runs = []
                        for item in self._runs(cell, maths):
                            if isinstance(item, Run):
                                runs.append(item)
                            else:
                                equations.append(item)
                                runs.append(Run(f"Equation {len(equations)} below"))
                        cell_row.append(runs)
                    cells.append(cell_row)
                rows.append(Row("table", cells=cells))
                for number, expression in enumerate(equations, start=1):
                    rows.extend((Row("text", [Run(f"Equation {number}")]), self._equation(expression)))
            else:
                runs = []
                kind = block.kind
                ordered = re.match(r"^(\d{1,5})[.)]\s+(.+)$", block.text) if kind == "text" else None
                number = int(ordered[1]) if ordered and 1 <= int(ordered[1]) <= 32767 else None
                content = ordered[2] if number else block.text
                for item in self._runs(content, maths, bold=kind == "heading"):
                    if isinstance(item, Run):
                        runs.append(item)
                    else:
                        if runs:
                            rows.append(Row(kind, runs, number=number))
                            runs = []
                        rows.append(self._equation(item))
                        kind = "text"
                        number = None
                if runs:
                    rows.append(Row(kind, runs, number=number))
        return rows

    @staticmethod
    def _text_height(runs: list[Run], width: float, size: float) -> float:
        text = "".join(run.text for run in runs)
        # Conservative estimate for wrapping in Office; no dependency on local fonts.
        capacity = max(1, (width - 0.18) * 72 / (size * 0.58))
        lengths = [len(word) for word in text.split()]
        lines, used = 1, 0
        for length in lengths:
            if used and used + 1 + length > capacity:
                lines += 1
                used = 0
            if length > capacity:
                lines += math.ceil(length / capacity) - 1
                length %= capacity
            used += length + bool(used)
        return lines * size * 1.28 / 72 + 0.07

    def _size(self, row: Row, size: float) -> float:
        return size + 2 if row.kind in {"heading", "math"} else size

    def _table_heights(self, row: Row, width: float, size: float) -> list[float]:
        columns = max(map(len, row.cells))
        return [
            max(self._text_height(cell, width / columns, size) for cell in line)
            for line in row.cells
        ]

    def draw(self, slide, rows: list[Row], left: float, top: float, width: float, height: float):
        if not rows:
            return
        nominal = self.config["body_size_pt"]
        minimum = min(nominal, self.config.get("minimum_body_size_pt", 14))
        gap = 0.055

        def dimensions(size):
            for row in rows:
                if row.image:
                    _, w, h = row.image
                    scale = min(1, (width - 0.04) / w, height / h, size / nominal)
                    yield h * scale
                elif row.cells:
                    yield sum(self._table_heights(row, width, size))
                else:
                    yield self._text_height(row.runs, width - (0.20 if row.kind == "bullet" or row.number else 0), self._size(row, size))

        size = nominal
        while True:
            heights = list(dimensions(size))
            if sum(heights) + gap * (len(rows) - 1) <= height or size <= minimum:
                break
            size = max(minimum, size - 0.5)
        if sum(heights) + gap * (len(rows) - 1) > height:
            self.warnings.append(f"{self.slide_id}: content exceeds the available area at {size:g} pt; extra content moved to teacher notes.")
        bottom = top + height
        for index, (row, row_height) in enumerate(zip(rows, heights)):
            if top + row_height > bottom + 0.001:
                return index
            if row.image:
                data, image_width, image_height = row.image
                data.seek(0)
                slide.shapes.add_picture(
                    data, Inches(left + 0.04), Inches(top),
                    height=Inches(row_height),
                    width=Inches(image_width * row_height / image_height),
                )
            elif row.cells:
                columns = max(map(len, row.cells))
                table = slide.shapes.add_table(
                    len(row.cells), columns, Inches(left), Inches(top),
                    Inches(width), Inches(row_height),
                ).table
                for row_index, cell_height in enumerate(self._table_heights(row, width, size)):
                    table.rows[row_index].height = Inches(cell_height)
                    for column_index, runs in enumerate(row.cells[row_index]):
                        cell = table.cell(row_index, column_index)
                        cell.margin_top = cell.margin_bottom = Inches(0.02)
                        cell.margin_left = cell.margin_right = Inches(0.08)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = RGBColor.from_string("E4EEF7" if row_index == 0 else "F5F8FB")
                        cell.text_frame.word_wrap = True
                        self._paragraph(cell.text_frame.paragraphs[0], runs, size, header=row_index == 0)
            else:
                frame = slide.shapes.add_textbox(
                    Inches(left), Inches(top), Inches(width), Inches(row_height)
                ).text_frame
                frame.word_wrap = True
                frame.margin_left = frame.margin_right = Inches(0.07)
                frame.margin_top = frame.margin_bottom = Inches(0.025)
                self._paragraph(frame.paragraphs[0], row.runs, self._size(row, size), bullet=row.kind == "bullet", number=row.number)
            top += row_height + gap
        return None

    def _paragraph(self, paragraph, runs: list[Run], size: float, *, bullet=False, header=False, number=None):
        paragraph.space_before = paragraph.space_after = Pt(0)
        if bullet or number:
            properties = paragraph._p.get_or_add_pPr()
            properties.set("marL", str(Inches(0.2)))
            properties.set("indent", str(-Inches(0.15)))
            marker = OxmlElement("a:buAutoNum" if number else "a:buChar")
            if number:
                marker.set("type", "arabicPeriod")
                marker.set("startAt", str(number))
            else:
                marker.set("char", "•")
            properties.append(marker)
        for item in runs:
            run = paragraph.add_run()
            run.text = item.text
            run.font.name = self.config["font_family"]
            run.font.size = Pt(size)
            run.font.bold = item.bold or header
            run.font.italic = item.italic
            run.font.color.rgb = RGBColor.from_string(self.config["body_colour"])
            if item.baseline:
                run._r.get_or_add_rPr().set("baseline", str(item.baseline))
