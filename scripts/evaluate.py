"""Score the line-mapping tool against a dataset with known answers.

Two dataset layouts are supported. The script picks the split layout
when the folder has a ground_truth/ subfolder, otherwise the flat one.

Flat layout (data/old_dataset/eclipseTest), for each test file NAME:
    NAME_1.java, NAME_2.java, ...   versions of the file
    NAME.xml                        expected mappings, one <VERSION> per
                                    version, each listing
                                    <LOCATION ORIG="old line" NEW="new line"/>
                                    (NEW="-1" means the line was deleted)
    Version N's answers map lines of NAME_1 to lines of NAME_N.

Split layout (data/new_dataset), for each test file NAME:
    old_versions/NAME.ext   old version (same file name in both folders,
    new_versions/NAME.ext   any language)
    ground_truth/NAME.xml   <LOCATION ORIG="old line" NEW="new line"/>
                            entries for that one pair, no <VERSION> needed

Each expected line is scored like the LHDiff paper (Reiss's scheme):
    correct   - mapped to the right line, or correctly left unmapped
    change    - mapped to the wrong line
    spurious  - mapped, but the line was really deleted
    eliminate - left unmapped, but the line still exists

Results go to OUTPUT/results.csv (one row per file) and
OUTPUT/summary.txt (totals).

Usage (from the repo root):
    python scripts/evaluate.py
    python scripts/evaluate.py data/new_dataset results/new_dataset
"""

import argparse
import csv
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.lhdiff.main import line_mappings  # noqa: E402

VERSION_PATTERN = re.compile(
    r'<VERSION\s+NUMBER\s*=\s*["\'](\d+)["\'][^>]*>(.*?)</VERSION>',
    re.S
)
LOCATION_PATTERN = re.compile(
    r'ORIG\s*=\s*["\'](-?\d+)["\']\s+NEW\s*=\s*["\'](-?\d+)["\']'
)
OUTCOMES = ('correct', 'change', 'spurious', 'eliminate')


def read_lines(path):
    with open(path, encoding='utf-8', errors='replace') as file:
        return file.read().splitlines()


def score(mapping, expected):
    """Count outcomes for expected (orig, new) pairs, 1-based lines.

    `mapping` is {old line: set of new lines}, also 1-based.
    """
    counts = dict.fromkeys(OUTCOMES, 0)

    for orig, new in expected:
        got = mapping.get(orig)

        if new == -1:
            counts['spurious' if got else 'correct'] += 1
        elif not got:
            counts['eliminate'] += 1
        elif new in got:
            counts['correct'] += 1
        else:
            counts['change'] += 1

    return counts


def find_cases(dataset):
    # Two layouts are supported:
    #   flat (eclipseTest): NAME_1.java, NAME_2.java, NAME.xml in one folder
    #   split (new_dataset): old_versions/NAME.java, new_versions/NAME.java,
    #                        ground_truth/NAME.xml
    if (dataset / 'ground_truth').is_dir():
        yield from _split_cases(dataset)
    else:
        yield from _flat_cases(dataset)


def _split_cases(dataset):
    """Yield (name, '-', old path, new path, expected pairs)."""
    for answers in sorted((dataset / 'ground_truth').glob('*.xml')):
        name = answers.stem
        old = _single_match(dataset / 'old_versions', name)
        new = _single_match(dataset / 'new_versions', name)

        if not old or not new:
            print(f'skipping {name}: needs exactly one old_versions/{name}.*'
                  f' and one new_versions/{name}.*')
            continue

        text = answers.read_text(encoding='utf-8', errors='replace')
        expected = [
            (int(orig), int(new_line))
            for orig, new_line in LOCATION_PATTERN.findall(text)
        ]

        yield name, '-', old, new, expected


def _single_match(folder, name):
    matches = [
        path for path in folder.glob(f'{name}.*')
        if path.is_file()
    ]
    return matches[0] if len(matches) == 1 else None


def _flat_cases(dataset):
    """Yield (name, version, old path, new path, expected pairs)."""
    for answers in sorted(dataset.glob('*.xml')):
        name = answers.stem
        original = dataset / f'{name}_1{_extension(dataset, name)}'

        if not original.exists():
            continue

        text = answers.read_text(encoding='utf-8', errors='replace')

        for version, body in VERSION_PATTERN.findall(text):
            if version == '1':
                continue  # version 1 is the original file itself

            changed = original.with_name(
                f'{name}_{version}{original.suffix}'
            )

            if not changed.exists():
                print(f'skipping {name} v{version}: no {changed.name}')
                continue

            expected = [
                (int(orig), int(new))
                for orig, new in LOCATION_PATTERN.findall(body)
            ]

            yield name, version, original, changed, expected


def _extension(dataset, name):
    matches = sorted(dataset.glob(f'{name}_1.*'))
    return matches[0].suffix if matches else ''


def evaluate(dataset, output):
    rows = []
    totals = dict.fromkeys(OUTCOMES, 0)
    total_time = 0.0

    for name, version, old_path, new_path, expected in find_cases(dataset):
        started = time.perf_counter()
        result = line_mappings(read_lines(old_path), read_lines(new_path))
        seconds = time.perf_counter() - started

        mapping = {
            i + 1: {j + 1 for j in js}
            for i, js in result
        }
        counts = score(mapping, expected)

        for key in OUTCOMES:
            totals[key] += counts[key]
        total_time += seconds

        rows.append({
            'file': name,
            'version': version,
            'lines': len(expected),
            **counts,
            'percent_correct': _percent(counts['correct'], len(expected)),
            'seconds': f'{seconds:.2f}',
        })

        label = name if version == '-' else f'{name} v{version}'
        print(f"{label}: {counts['correct']}/{len(expected)}"
              f" correct ({seconds:.2f}s)")

    if not rows:
        print(f'No test cases found in {dataset}')
        return 1

    lines = sum(totals.values())
    summary = [
        f'Dataset: {dataset.relative_to(ROOT) if dataset.is_relative_to(ROOT) else dataset}',
        f'Test cases: {len(rows)}',
        f'Lines checked: {lines}',
        '',
        f"Correct:   {totals['correct']:>5}  "
        f"({_percent(totals['correct'], lines)}%)",
        f"Change:    {totals['change']:>5}  "
        f"({_percent(totals['change'], lines)}%)",
        f"Spurious:  {totals['spurious']:>5}  "
        f"({_percent(totals['spurious'], lines)}%)",
        f"Eliminate: {totals['eliminate']:>5}  "
        f"({_percent(totals['eliminate'], lines)}%)",
        '',
        f'Total time: {total_time:.1f}s',
    ]

    output.mkdir(parents=True, exist_ok=True)

    with open(output / 'results.csv', 'w', newline='',
              encoding='utf-8') as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    (output / 'summary.txt').write_text(
        '\n'.join(summary) + '\n', encoding='utf-8'
    )

    print()
    print('\n'.join(summary))
    print(f'\nSaved to {output / "results.csv"} and {output / "summary.txt"}')
    return 0


def _percent(part, whole):
    return f'{100 * part / whole:.1f}' if whole else '0.0'


def main():
    parser = argparse.ArgumentParser(
        description='Score the line-mapping tool against a dataset.'
    )
    parser.add_argument(
        'dataset', nargs='?',
        default=ROOT / 'data' / 'old_dataset' / 'eclipseTest',
        type=Path,
        help='dataset folder: flat like eclipseTest, or with '
             'old_versions/, new_versions/ and ground_truth/'
    )
    parser.add_argument(
        'output', nargs='?',
        default=ROOT / 'results' / 'old_dataset',
        type=Path, help='folder to write results.csv and summary.txt'
    )
    args = parser.parse_args()

    return evaluate(args.dataset.resolve(), args.output.resolve())


if __name__ == '__main__':
    sys.exit(main())
