# Lesson generation pipeline

The repository currently contains two separate workflows:

- `main.py`: booklet analysis. This workflow is being refined independently.
- `analyse_planning.py`: deterministic planner/SoW extraction followed by
  optional AI lesson allocation.

## Planning extraction

Install the spreadsheet dependency:

```powershell
pip install -r requirements.txt
```

Generate and inspect the planning context without using API tokens:

```powershell
python analyse_planning.py `
  --class 10-O `
  --topic Heat `
  --booklet-analysis D:/lesson_generator_data/output/Heat/analysis/shc_booklet/analysis.json `
  --extract-only
```

The command writes `planning_context.json` and `metadata.json` to
`D:/lesson_generator_data/output/Heat/planning` by default. The planner and
Scheme of Work are shared inputs read from `D:/lesson_generator_data/input`,
so they can still be overridden with `--planner` and `--sow`. Multiple booklet
analyses can be supplied by repeating `--booklet-analysis`.

Teacher constraints and preferences can be configured in
`src/planning_config.py`, or supplied for one run by repeating
`--planning-instruction`, for example:

```powershell
python analyse_planning.py --planning-instruction "Do not use mini whiteboards."
```

Default single and double lesson lengths are also configured in
`src/planning_config.py` using `SINGLE_LESSON_MINUTES` and
`DOUBLE_LESSON_MINUTES`.

To generate a lesson plan after reviewing the extracted context, omit
`--extract-only`. Add `--specification-analysis` when a reusable structured
specification analysis is available.

The personal planner is treated as authoritative for actual lesson dates,
availability and teacher-entered constraints. SoW rows are selected from
explicitly configured worksheets in `src/planning_config.py`; historical
worksheets are not selected by the model. The original Excel files are never
modified or sent to the model.

Runtime data is kept outside the repository using the layout:

```text
D:/lesson_generator_data/
  input/
    Planner-Spring27.xlsx
    statement_of_work.xlsx
    specifications/
    Heat/
      <booklet PDFs>
  output/
    specification/
    Heat/
      analysis/
      planning/
```

Change `DATA_ROOT` or `DATA_TOPIC` in `src/config.py` when using a different
external location or topic.

## PowerPoint resource analysis

PowerPoint analysis is a separate workflow and does not generate or modify
presentations. Put source presentations in the configured topic input folder
and run deterministic extraction first:

```powershell
python analyse_powerpoints.py `
  --input-dir D:/lesson_generator_data/input/Heat `
  --topic Heat `
  --booklet-analysis D:/lesson_generator_data/output/Heat/analysis/shc_booklet/analysis.json `
  --extract-only
```

Extraction writes presentation metadata, original embedded image assets and
rendered slide previews to `D:/lesson_generator_data/output/Heat/powerpoints`.
Remove `--extract-only` to run independent AI batches of 12 slides and create
`resource_catalogue.json`. Unchanged presentations and completed batches are
reused by source hash. PowerPoint COM rendering requires Microsoft PowerPoint
and `pywin32`; without it, structural extraction still completes but rendered
previews are unavailable. Animation metadata, embedded media, equation
fidelity and complex composite-diagram interpretation may be incomplete.

## Lesson PowerPoint generation

After a lesson plan and resource catalogue exist, generate one lesson as an
editable presentation:

```powershell
python generate_powerpoints.py `
  --topic Heat `
  --class 10-O `
  --lesson 7
```

Use `--all-lessons` to process the complete plan, `--plan-only` to create and
validate `slide_plan.json` without rendering, or `--render-only` to render an
existing slide plan without an API call. Add `--force` to regenerate existing
plans even when their inputs have not changed. Normal generation automatically
rebuilds slides when the lesson inputs change.
Generated lessons are stored below
`D:/lesson_generator_data/output/Heat/generated_lessons/<class>/` with the
slide plan, editable PowerPoint, metadata and validation results.

The generation prompt is editable at `prompts/slide_generation.txt` and
renderer settings are in `prompts/visual_config.json`. The initial renderer
uses editable text boxes, native lists and tables, and local images.
Simple mathematics remains editable; complex expressions use 300 DPI
MathText images. Use a separate display block for each calculation step.
Boxed answers retain the maths without the border. Unsupported expressions
are flagged on the slide and kept verbatim in the speaker notes and validation log.

Booklet citations use the printed page and original question label.
If the printed page is unknown, `BOOKLET_PDF_PAGE_FALLBACK` in
`src/config.py` controls whether a labelled PDF page is shown instead.
Validation reports uncertain or unverified citations. Use `--render-only`
to apply rendering fixes to a saved plan without another API call.

Use one `{{booklet:ID1,ID2}}` placeholder for a set of assigned questions.
The renderer groups verified references by booklet and page and only uses
a number range when every question in it is assigned. Edit
`prompts/teaching_style.txt` to refine projected language independently of
the slide generation instructions.

### Booklet-first topic planning

Planning makes one model request. Each response is saved under `drafts/`
with its metadata and input context before review. A valid draft becomes
the published plan; if review fails, `planning_failure.json` points to
the saved draft and the last published plan and context remain untouched.
PowerPoint generation uses the same deterministic review.

Review `topic_plan.md`, `booklet_coverage.json`, `homework_summary.json`
and `planning_validation.json` before generating slides. Individual lesson
reports are saved alongside the topic plan. To recheck a saved plan without
an API call, pass `--review-plan PATH` to the planning workflow with the same
source workbook and booklet arguments. The coverage figure counts planned
pupil work, not actual pupil completion or teacher-only modelling.

Edit `prompts/lesson_planning_style.txt` for teaching preferences and
`src/planning_config.py` for question timing, homework and dismissal
assumptions. Review unclear optional activities, source references, required
equipment and departmental requirements before teaching. Unallocated items
are reported, not automatically moved to homework.

The lesson reports show **Teacher’s workbook entries** alongside each lesson
so the teacher can check how the plan uses them. The model does not have to
generate workbook bindings or repeat the worksheet text verbatim.

The renderer does not copy whole slides or support
animations, interactive elements, embedded media, advanced templates or
native editable PowerPoint equations.

The slide generator reuses catalogue images and reviewed crops. It does
not draw new illustrations or charts. Editable Markdown tables and
equation rendering are unchanged.

### Booklet visual extraction

Booklet analysis now identifies useful scientific visuals and extracts them
locally into the booklet analysis directory. A normal analysis run writes
`analysis.json`, `metadata.json`, `assets/` and `visual_preview.html` below
`D:/lesson_generator_data/output/<topic>/analysis/<booklet>/`. Region-based
visuals use the model's normalised top-left bounding box and are rendered at
`BOOKLET_VISUAL_DPI` with `BOOKLET_VISUAL_PADDING` in `src/config.py`.
Standalone embedded images are extracted at their original resolution where
possible. Visuals without a usable region or complete embedded image are
retained in the analysis with an extraction warning rather than failing the
whole run.

If the analysis already exists and only the PDF extraction settings need to
change, avoid another API request with:

```powershell
python main.py D:/lesson_generator_data/input/Heat/shc_booklet.pdf `
  --extract-visuals `
  --analysis-json D:/lesson_generator_data/output/Heat/analysis/shc_booklet/analysis.json
```

During PowerPoint generation, extracted booklet visuals are merged into the
existing resource catalogue using IDs such as `shc_booklet:V001`. The same
image renderer is used for booklet and PowerPoint assets; the source PDF and
original presentations are never modified. Vector/composite visuals need a
bounding box from a fresh booklet analysis to be cropped completely; without
one, the extraction reports the limitation instead of guessing a crop.

Visual selection ranks booklet and specification matches alongside concept,
activity and source-slide text. Set the candidate limit and soft coverage target
in `src/config.py`. Validation reports which visuals were offered, selected,
rendered or unavailable; equation images do not count toward coverage.

For composites, place a reviewed `visual_regions.json` next to the resource
catalogue, or pass `--visual-regions PATH`. Map a resource ID to
`[left, top, right, bottom]` in fractions of the source preview. Review the
region against the preview before using it: the renderer crops the existing
PowerPoint-rendered PNG and does not assume its component shapes can be
reused independently. Source presentations and extracted originals stay unchanged.
