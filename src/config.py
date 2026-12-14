import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Runtime resources and generated files live outside the repository. Change
# DATA_TOPIC when working on a different unit, for example "Waves".
DATA_ROOT = Path("D:/lesson_generator_data")
DATA_INPUT_DIR = DATA_ROOT / "input"
DATA_OUTPUT_DIR = DATA_ROOT / "output"



load_dotenv(PROJECT_ROOT / ".env")

MODEL = "gpt-5.6-luna"

Y8_SPECIFICATION = "None"
GCSE_EXAM_BOARD = "Pearson Edexcel iGCSE"
GCSE_SPECIFICATION_PATH = (
    DATA_INPUT_DIR / "specifications" / "gcse_physics_specification.pdf"
)
GCSE_SPECIFICATION = "Pearson Edexcel International GCSE in Physics (4PH1)"

A_LEVEL_EXAM_BOARD = "WJEC Eduqas"
A_LEVEL_SPECIFICATION_PATH = (
    DATA_INPUT_DIR / "specifications" / "a_level_physics_specification.pdf"
)
A_LEVEL_SPECIFICATION = "WJEC Eduqas GCE A LEVEL in PHYSICS"

# Active analysis context. Edit these values for the booklet being analysed.
BOOKLET_YEAR = "Year 10"
EXAM_BOARD = GCSE_EXAM_BOARD
SPECIFICATION = GCSE_SPECIFICATION
DATA_TOPIC = "Heat"
TOPIC_INPUT_DIR = DATA_INPUT_DIR / DATA_TOPIC
TOPIC_OUTPUT_DIR = DATA_OUTPUT_DIR / DATA_TOPIC


# This is deliberately a hard-coded project setting, not an environment
# variable. Set it to None when the analysis has no specification file.
SPECIFICATION_PATH = GCSE_SPECIFICATION_PATH

PDF_DETAIL = "high"

# The addressable question, visual and mark-scheme objects are more verbose
# than the original flat analysis.
MAX_OUTPUT_TOKENS = 56000
SLIDE_MAX_OUTPUT_TOKENS = 56000
RESPONSE_POLL_INTERVAL_SECONDS = 15

BOOKLET_DIR = TOPIC_INPUT_DIR

ANALYSIS_DIR = TOPIC_OUTPUT_DIR / "analysis"
SPECIFICATION_ANALYSIS_DIR = DATA_OUTPUT_DIR / "specification"
PLANNING_OUTPUT_DIR = TOPIC_OUTPUT_DIR / "planning"
POWERPOINT_INPUT_DIR = TOPIC_INPUT_DIR
POWERPOINT_OUTPUT_DIR = TOPIC_OUTPUT_DIR / "powerpoints"
GENERATED_POWERPOINT_OUTPUT_DIR = TOPIC_OUTPUT_DIR / "generated_lessons"
SLIDE_GENERATION_PROMPT_PATH = PROJECT_ROOT / "prompts" / "slide_generation.txt"
SLIDE_VISUAL_CONFIG_PATH = PROJECT_ROOT / "prompts" / "visual_config.json"
BOOKLET_PDF_PAGE_FALLBACK = True
BOOKLET_VISUAL_DPI = 250
BOOKLET_VISUAL_PADDING = 0.015
VISUAL_CANDIDATE_LIMIT = 12
VISUAL_COVERAGE_TARGET = (40, 60)
