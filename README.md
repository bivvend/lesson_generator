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
