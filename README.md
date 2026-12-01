# COMP3110-Project

A language-independent line-tracking tool, based on **LHDiff**. Given two versions of a file, it reports which lines in the old file map to which lines in the new file.

## Project Goals
1. **Line mapping:** given an old and a new version of a file, print the line mappings (e.g. `1-1`, `4-8`, `5-4`).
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
