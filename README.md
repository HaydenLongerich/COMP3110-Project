# COMP3110-Project

A language-independent line-tracking tool, based on **LHDiff**. Given two versions of a file, it reports which lines in the old file map to which lines in the new file.

## Project Goals
1. **Line mapping:** given an old and a new version of a file, print the line mappings as two columns, old line then new line (e.g. `1 1`, `4 8`, `5 4`). Every old line gets a row; an old line with no match prints `-1` (e.g. `2 -1`), and a line split across several new lines lists them all (e.g. `3 3,4`).
2. **Evaluation:** evaluate the tool on the provided dataset and on a new dataset we contribute (at least 25 files with line-tracking ground truth).
3. **Bug tracking (extension):** use the tool to find bug-introducing changes from bug-fix commits.

## LHDiff Pipeline
1. Preprocessing: normalize each line
2. Detect unchanged lines with diff
3. Generate the candidate list with SimHash (content + context, k = 15)
4. Resolve conflicts (0.6 × content similarity + 0.4 × context similarity)
5. Detect line splits

## Repository Structure
```
COMP3110-Project/
├── src/
│   ├── lhdiff/            # Core line-mapping tool (pipeline steps 1–5)
│   └── bug_tracking/      # Goal 3: bug-introducing change detection
├── tests/                 # Unit tests
├── data/
│   ├── old_dataset/       # Provided evaluation dataset (eclipseTest)
│   └── new_dataset/       # Our contributed dataset (25+ files)
│       ├── old_versions/
│       ├── new_versions/
│       └── ground_truth/  # Expected line mappings
├── results/
│   ├── old_dataset/       # Evaluation output on the provided dataset
│   ├── new_dataset/       # Evaluation output on our dataset
│   └── bug_tracking/      # Goal 3 output
├── scripts/               # Helper scripts (run evaluation, etc.)
└── docs/
    ├── COMP-3110_Project_Introduction.pptx
    ├── report/
    └── presentation/
```

## Usage
Run everything from the repo root.

Map the lines of two file versions:
```
python src/lhdiff/main.py tests/examples/old.txt tests/examples/new.txt
```

Score the tool against a dataset (defaults to the provided Eclipse dataset; writes `results.csv` and `summary.txt`):
```
python scripts/evaluate.py
python scripts/evaluate.py data/new_dataset results/new_dataset
```
A dataset folder can use either layout:
- **Flat**, like `data/old_dataset/eclipseTest`: `NAME_1.java`, `NAME_2.java`, … and a `NAME.xml` answer file side by side. Each `<VERSION NUMBER="N">` block maps lines of `NAME_1` to `NAME_N`.
- **Split**, like `data/new_dataset`: `old_versions/NAME.ext`, `new_versions/NAME.ext` (same file name, any language) and `ground_truth/NAME.xml`. The answer file lists `<LOCATION ORIG="old line" NEW="new line"/>` entries for that one pair, with `NEW="-1"` for a deleted line.

Each line is scored as correct, change (wrong line), spurious (mapped but really deleted) or eliminate (missed), as in the LHDiff paper.

Run the tests:
```
python -m unittest tests/test_lhdiff.py tests/test_lhdiff_cli.py tests/test_evaluate.py
```

## Results
Provided Eclipse dataset (`results/old_dataset/`): **265/299 lines correct (88.6%)**. LHDiff in the paper scores 82.8% on this benchmark.
