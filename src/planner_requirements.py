"""Display the original workbook entries alongside the plan."""

FIELDS = {
    "contents": "Contents",
    "experiment": "Experiment",
    "notes": "Notes",
    "homework_to_set": "Homework to set",
    "homework_to_collect": "Homework to collect",
    "data_to_collect": "Data to collect",
    "data_for_progress_grades": "Data for progress grades",
}


def workbook_entries(slot):
    return {
        label: text for field, label in FIELDS.items()
        if (text := getattr(slot, field, None))
    }


def no_homework(text):
    return bool(text and text.strip().casefold().rstrip(".") in {"none", "no homework", "n/a", "-", "—"})
