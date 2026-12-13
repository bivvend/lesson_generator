from .config import DATA_INPUT_DIR, PLANNING_OUTPUT_DIR


PLANNER_PATH = DATA_INPUT_DIR / "Planner-Spring27.xlsx"
SOW_PATH = DATA_INPUT_DIR / "statement_of_work.xlsx"

# Default lesson lengths used when extracting planner slots. These are kept
# configurable because schools may use different single/double periods.
SINGLE_LESSON_MINUTES = 35
DOUBLE_LESSON_MINUTES = 75
ADMINISTRATION_MINUTES = 0
DISMISSAL_MINUTES = 3
QUESTION_MINUTES = 3
MINUTES_PER_MARK = 1
MAX_HOMEWORK_MINUTES = 30

# Explicit source selection: historical sheets are never chosen by the LLM.
SOW_YEAR_CONFIG = {
    "Year 8": {
        "worksheet": "Y8",
        "columns": {
            "topic": "B",
            "subtopic": "C",
            "content": "D",
            "notes": "E",
        },
    },
    "Year 10": {
        "worksheet": "IGCSE SoW",
        "columns": {
            "topic": "F",
            "subtopic": "G",
            "content": "H",
            "assessment": "H",
        },
    },
}

RETRIEVAL_WORKSHEET = "Ret. Prac. Suggestions"

# Teacher-defined planning constraints and preferences. These are included in
# the planning context and sent to the lesson-planning agent. Add one string
# per instruction, for example: "Do not use mini whiteboards."
PLANNING_INSTRUCTIONS: list[str] = [
    "Do not use mini whiteboards.",
    "No exit tickets.",
    "For homework planning, there needs to be meaningful feedback every 2 weeks. Examples include collecting in the booklets, marking some questions and then returning books.",
    "Only one homework per week must be set. Every week must have a homework, but each lesson does not need homework.",
    "Booklet tasks are used for homework. No other printout must be planned.",
    "Students cannot do booklet tasks as homework if they do not have the booklets. Set Educake quizzes in those weeks.",
    "An end-of-topic test review (EOTT) counts as meaningful feedback.",
    "More than 1 day is needed to mark books, so booklets cannot be returned the next day.",
    "Other non-meaningful homework will be online Educake quizzes. Educake is an online platform, so ideally the week books are collected should include an Educake quiz as homework.",
    "The final homework before the EOTT is always completing the revision mat for GCSE and Year 8 students.",
    "The lesson including the EOTT must include a chance for students to revise before the test.",
]
