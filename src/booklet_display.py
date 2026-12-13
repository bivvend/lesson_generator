import re


INTERNAL = re.compile(r"\b[\w.-]+:S\d+-E\d+(?:-Q\d+)?\b")
PLACEHOLDER = re.compile(r"\{\{booklet:([^{}\n]+)\}\}")
SHORT_QUESTION = re.compile(r"\bQ\d{3,}\b")
REFERENCE_TOKEN = r"(?:\{\{booklet:[^{}\n]+\}\}|[\w.-]+:S\d+-E\d+(?:-Q\d+)?\b|\bQ\d{3,}\b)"
REFERENCE_LIST = re.compile(
    rf"(?:\*\*{REFERENCE_TOKEN}\*\*|{REFERENCE_TOKEN})"
    rf"(?: *(?:, *(?:and +)?|and +)(?:\*\*{REFERENCE_TOKEN}\*\*|{REFERENCE_TOKEN}))*"
)
PAGE_CITATION = re.compile(
    r"\b(?:booklet\s+)?(?:pages?\s+|pp?\.?\s*)(\d+)(?:\s*[-–]\s*(\d+))?(?!\w)", re.I
)
QUESTION_CITATION = re.compile(
    r"\bquestions?\s+(\d+(?:\([a-zivx]+\))*)(?:\s*[-–]\s*(\d+))?", re.I
)
REPEATED_PAGE = re.compile(
    r"(?P<ref>\b[\w.-]+:S\d+-E\d+\b)(?P<close>\*\*|__)?"
    r"\s+on\s+(?:booklet\s+)?(?:page|p\.)\s+(?P<page>\d+)\b", re.I
)


def resolve_booklet_references(analyses: dict, *, pdf_fallback: bool) -> dict:
    references = {}
    multiple = len(analyses) > 1
    for booklet_id, analysis in analyses.items():
        title = analysis.get("title") or "Booklet"
        label = title if multiple else "Booklet"
        printed = {
            page["pdf_page_number"]: page.get("printed_page_number")
            for page in analysis.get("pages", [])
        }
        for section in analysis.get("sections", []):
            for element in section.get("elements", []):
                for item in [element, *element.get("questions", [])]:
                    if not item.get("id"):
                        continue
                    is_question = item is not element
                    sources = item.get("source_references") or []
                    student_sources = [
                        source for source in sources
                        if source["role"] in {"content", "question", "visual"}
                    ]
                    question_sources = [
                        source for source in student_sources if source["role"] == "question"
                    ]
                    chosen = question_sources if is_question and question_sources else student_sources
                    pdf_pages = sorted({source["pdf_page_number"] for source in chosen})
                    if not sources:
                        excluded = set((item.get("mark_scheme") or {}).get("pdf_page_numbers", []))
                        pdf_pages = sorted(set(item.get("pdf_page_numbers", [])) - excluded)
                    pages = [str(printed[p]) for p in pdf_pages if printed.get(p) not in (None, "")]
                    missing = [p for p in pdf_pages if printed.get(p) in (None, "")]
                    display = label
                    if pages:
                        display += " " + page_label(pages)
                    if missing and pdf_fallback:
                        pdf_label = "PDF " + page_label([str(p) for p in missing])
                        display += f" ({pdf_label})" if pages else f" {pdf_label}"
                    number = item.get("question_number") if is_question else None
                    if number:
                        if not re.match(r"^(?:q(?:uestion)?\.?\s*)?\d", str(number), re.I):
                            display += f" – {number}"
                        else:
                            number = re.sub(r"^q(?:uestion)?\.?\s*", "", str(number), flags=re.I)
                            display += f", Question {number}"
                    elif element.get("title"):
                        display += f" – {element['title']}"
                    subpart = item.get("subpart")
                    if not subpart and number:
                        part_match = re.search(r"(\([a-zivx]+\)(?:\([a-zivx]+\))*)$", str(number), re.I)
                        subpart = part_match[1] if part_match else None
                    elif subpart and number and not str(number).endswith(str(subpart)):
                        display += f" ({str(subpart).strip('()')})"
                    reference = f"{booklet_id}:{item['id']}"
                    references[reference] = {
                        "id": reference, "booklet_title": title,
                        "title": element.get("title"), "display_reference": display,
                        "printed_pages": pages, "pdf_pages": pdf_pages,
                        "pdf_fallback_pages": missing if pdf_fallback else [],
                        "question_number": number, "subpart": subpart,
                        "source_references": student_sources,
                        "question_markdown": item.get("question_markdown"),
                        "answer_markdown": item.get("answer_markdown") or item.get("original_answer_markdown") or item.get("model_answer_markdown"),
                        "answer_source": item.get("answer_source"),
                        "page_uncertainty": bool(missing or not pdf_pages),
                    }
    return references


def page_label(pages: list[str]) -> str:
    pages = list(dict.fromkeys(pages))
    if len(pages) == 1:
        return f"p. {pages[0]}"
    if all(p.isdecimal() for p in pages):
        numbers = list(map(int, pages))
        if numbers == list(range(numbers[0], numbers[-1] + 1)):
            return f"pp. {pages[0]}–{pages[-1]}"
    return "pp. " + ", ".join(pages)


def join_labels(labels: list[str]) -> str:
    if len(labels) < 2:
        return "".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def question_label(item: dict) -> str:
    number = str(item.get("question_number") or "").strip()
    part = str(item.get("subpart") or "").strip()
    if part:
        part = part if part.startswith("(") else f"({part})"
        if not number.endswith(part):
            number += part
    return re.sub(r"\s+(?=\()", "", number)


def compact_questions(labels: list[str]) -> str:
    if not labels:
        return ""
    chunks = []
    index = 0
    while index < len(labels):
        start = index
        label = labels[index]
        if re.fullmatch(r"[1-9]\d*", label):
            while (index + 1 < len(labels)
                   and labels[index + 1] == str(int(label) + index + 1 - start)):
                index += 1
            if index - start >= 2:
                chunks.append(f"{label}–{labels[index]}")
            else:
                chunks.extend(labels[start:index + 1])
        elif match := re.fullmatch(r"(\d+)((?:\([^)]+\))+)", label):
            parts = [match[2]]
            while index + 1 < len(labels) and labels[index + 1].startswith(match[1] + "("):
                index += 1
                parts.append(labels[index][len(match[1]):])
            chunks.append(join_labels([match[1] + parts[0], *parts[1:]]))
        else:
            chunks.append(label)
        index += 1
    roots = {re.match(r"\d+", label)[0] for label in labels}
    return ("question " if len(roots) == 1 else "questions ") + join_labels(chunks)


def format_booklet_group(ids: list[str], references: dict) -> str:
    groups = {}
    distinct_booklets = {reference.split(":", 1)[0] for reference in references}
    for reference in dict.fromkeys(ids):
        item = references.get(reference)
        if not item:
            continue
        key = (reference.split(":", 1)[0], tuple(item["printed_pages"]), tuple(item["pdf_fallback_pages"]))
        groups.setdefault(key, []).append(item)
    phrases = []
    for (_, printed, fallback), items in groups.items():
        questions, activities = [], []
        for item in items:
            number = question_label(item)
            if re.fullmatch(r"\d+[a-z]?(?:\([^)]+\))*", number, re.I):
                questions.append(number)
            else:
                activities.append(number or item.get("title") or "the booklet task")
        questions = list(dict.fromkeys(questions))
        labels = list(dict.fromkeys(activities))
        if questions:
            labels.append(compact_questions(questions))
        phrase = join_labels(labels)
        if printed:
            phrase += " on " + page_label(list(printed)).replace(". ", "", 1)
        if fallback:
            pdf = "PDF " + page_label([str(page) for page in fallback]).replace(". ", "", 1)
            phrase += f" ({pdf})" if printed else f" on {pdf}"
        if len(distinct_booklets) > 1:
            phrase += f" in {items[0]['booklet_title']}"
        phrases.append(phrase)
    return join_labels(phrases)


def placeholder_ids(text: str) -> list[str]:
    return [ref.strip() for group in PLACEHOLDER.findall(text) for ref in group.split(",")]


def render_booklet_text(text: str, selected: list[str], references: dict) -> tuple[str, list[str]]:
    warnings = []

    def replace(reference: str) -> str:
        item = references.get(reference)
        if not item:
            warnings.append(f"Unresolved booklet reference: {reference}")
            return "booklet task (ask your teacher)"
        if item["page_uncertainty"]:
            warnings.append(f"Printed page not confirmed for {reference}: {item['display_reference']}")
        return item["display_reference"]

    def remove_repeat(match: re.Match) -> str:
        item = references.get(match["ref"])
        if item and item["printed_pages"] == [match["page"]]:
            return match["ref"] + (match["close"] or "")
        return match[0]

    text = REPEATED_PAGE.sub(remove_repeat, text)
    def replace_list(match: re.Match) -> str:
        ids = []
        for token in re.findall(REFERENCE_TOKEN, match[0]):
            if token.startswith("{{"):
                ids.extend(placeholder_ids(token))
            elif SHORT_QUESTION.fullmatch(token):
                matches = [ref for ref in selected if ref.endswith("-" + token)]
                ids.append(matches[0] if len(matches) == 1 else token)
            else:
                ids.append(token)
        if len(ids) == 1 and not match[0].lstrip("*").startswith("{{"):
            return replace(ids[0])
        for reference in dict.fromkeys(ids):
            if reference not in references or references[reference]["page_uncertainty"]:
                replace(reference)
        resolved = format_booklet_group(ids, references)
        if any(reference not in references for reference in ids):
            return join_labels([part for part in (resolved, "the other booklet task") if part])
        return resolved

    return REFERENCE_LIST.sub(replace_list, text), warnings


def reference_warnings(text: str, selected: list[str], references: dict) -> list[str]:
    """Check numeric citations in legacy prose; structured placeholders are exact."""
    items = [references[ref] for ref in selected if ref in references]
    pages = {p for item in items for p in item["printed_pages"]}
    warnings = []
    page_matches = list(PAGE_CITATION.finditer(text))
    for match in page_matches:
        start, end = int(match[1]), int(match[2] or match[1])
        if start > end or sum(start <= int(p) <= end for p in pages if p.isdecimal()) != end - start + 1:
            warnings.append(f"Unverified printed page citation: {match[0]}")
    for match in QUESTION_CITATION.finditer(text):
        numbers = {str(item["question_number"]) for item in items}
        for page in page_matches:
            if page.end() <= match.start() and re.fullmatch(r"\s*[,;:–-]?\s*", text[page.end():match.start()]):
                start, end = int(page[1]), int(page[2] or page[1])
                numbers = {
                    str(item["question_number"]) for item in items
                    if any(p.isdecimal() and start <= int(p) <= end for p in item["printed_pages"])
                }
        if match[2]:
            start, end = int(re.match(r"\d+", match[1])[0]), int(match[2])
            valid = start <= end and sum(start <= int(n) <= end for n in numbers if n.isdecimal()) == end - start + 1
        else:
            valid = match[1] in numbers
        if not valid:
            warnings.append(f"Unverified booklet question citation: {match[0]}")
    return warnings
