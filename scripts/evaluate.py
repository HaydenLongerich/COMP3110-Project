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

Split layout (dataset/), for each test file NAME:
    old_versions/NAME.ext   old version (same file name in both folders,
    new_versions/NAME.ext   any language)
    ground_truth/NAME.xml   <LOCATION ORIG="old line" NEW="new line"/>
                            entries for that one pair (a <VERSION NUMBER="2">
                            block around them is fine too)

A LOCATION can hold <ALT NEW="..."/> lines that are also accepted, e.g. for
a line that was split over several new lines.

Each expected line is scored like the LHDiff paper (Reiss's scheme):
    correct   - mapped to the right line, or correctly left unmapped (-1)
    change    - mapped to the wrong line
    spurious  - mapped, but the line was really deleted
    eliminate - left unmapped, but the line still exists (missing)
When the tool maps one old line to several new lines (a split), its first
new line is the one that is checked, the same rule the answers follow.
Accuracy (%) = correct / total ground-truth mappings x 100.

Results go to OUTPUT/results.csv (one row per file) and
OUTPUT/summary.txt (totals).

Usage (from the repo root):
    python scripts/evaluate.py                      # both datasets + results/summary.txt
    python scripts/evaluate.py dataset results/new_dataset
    python scripts/evaluate.py -v dataset results/new_dataset   # also list wrong lines
    python scripts/evaluate.py --tool other.py      # score another tool
"""

import argparse
import csv
import importlib.util
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.lhdiff.main import line_mappings, read_lines  # noqa: E402

PROVIDED = ROOT / 'data' / 'old_dataset' / 'eclipseTest'
OURS = ROOT / 'dataset'
DEFAULT_RUNS = [
    ('Provided dataset', PROVIDED, ROOT / 'results' / 'old_dataset'),
    ('New dataset', OURS, ROOT / 'results' / 'new_dataset'),
]

VERSION_PATTERN = re.compile(
    r'<VERSION\s+NUMBER\s*=\s*["\'](\d+)["\'][^>]*>(.*?)</VERSION>',
    re.S
)
LOCATION_PATTERN = re.compile(
    r'<LOCATION\s+ORIG\s*=\s*["\'](-?\d+)["\']\s+NEW\s*=\s*["\'](-?\d+)["\']'
    r'\s*(?:/>|>(.*?)</LOCATION>)',
    re.S
)
ALT_PATTERN = re.compile(r'<ALT\s+NEW\s*=\s*["\'](-?\d+)["\']')
COMMENT_PATTERN = re.compile(r'<!--.*?-->', re.S)
OUTCOMES = ('correct', 'change', 'spurious', 'eliminate')


def parse_locations(text):
    """[(old line, accepted new lines)] from LOCATION entries, 1-based."""
    expected = []
    for orig, new, inner in LOCATION_PATTERN.findall(text):
        accepted = {int(new)} | {int(alt) for alt in ALT_PATTERN.findall(inner or '')}
        expected.append((int(orig), accepted))
    return expected


def score(mapping, expected):
    """Count outcomes for expected (orig, new) pairs, 1-based lines.

    `mapping` is {old line: set of new lines}, also 1-based. `new` is one
    line number or a set of accepted ones.
    """
    counts = dict.fromkeys(OUTCOMES, 0)
    for orig, new in expected:
        accepted = set(new) if isinstance(new, (set, frozenset, list, tuple)) else {new}
        got = mapping.get(orig)
        counts[outcome(got, accepted)] += 1
    return counts


def outcome(got, accepted):
    if -1 in accepted:
        return 'spurious' if got else 'correct'
    if not got:
        return 'eliminate'
    return 'correct' if min(got) in accepted else 'change'


def find_cases(dataset):
    # Two layouts are supported:
    #   flat (eclipseTest): NAME_1.java, NAME_2.java, NAME.xml in one folder
    #   split (dataset/): old_versions/NAME.java, new_versions/NAME.java,
    #                     ground_truth/NAME.xml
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

        text = COMMENT_PATTERN.sub('', answers.read_text(encoding='utf-8', errors='replace'))
        versions = VERSION_PATTERN.findall(text)
        if versions:   # only the answers (version 2), not the list of tracked lines
            text = ''.join(body for number, body in versions if number != '1')

        yield name, '-', old, new, parse_locations(text)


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

        text = COMMENT_PATTERN.sub('', answers.read_text(encoding='utf-8', errors='replace'))

        for version, body in VERSION_PATTERN.findall(text):
            if version == '1':
                continue  # version 1 is the original file itself

            changed = original.with_name(
                f'{name}_{version}{original.suffix}'
            )

            if not changed.exists():
                print(f'skipping {name} v{version}: no {changed.name}')
                continue

            yield name, version, original, changed, parse_locations(body)


def _extension(dataset, name):
    matches = sorted(dataset.glob(f'{name}_1.*'))
    return matches[0].suffix if matches else ''


def evaluate(dataset, output, mapper=None, verbose=False):
    """Score one dataset, write OUTPUT/results.csv and OUTPUT/summary.txt.
    Returns 0, or 1 when the folder had no test cases."""
    totals = run(dataset, output, mapper, verbose)
    return 0 if totals else 1


def run(dataset, output, mapper=None, verbose=False):
    """Like evaluate(), but returns the totals (None if nothing was found)."""
    mapper = mapper or line_mappings
    rows = []
    totals = dict.fromkeys(OUTCOMES, 0)
    total_time = 0.0

    for name, version, old_path, new_path, expected in find_cases(dataset):
        old, new = read_lines(old_path), read_lines(new_path)
        started = time.perf_counter()
        result = mapper(old, new)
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
        if verbose:
            for orig, accepted in expected:
                got = mapping.get(orig)
                kind = outcome(got, accepted)
                if kind != 'correct':
                    want = '/'.join(str(a) for a in sorted(accepted))
                    have = ','.join(str(g) for g in sorted(got)) if got else '-1'
                    print(f'    line {orig}: expected {want}, got {have} ({kind})')

    if not rows:
        print(f'No test cases found in {dataset}')
        return None

    lines = sum(totals.values())
    wrong = lines - totals['correct']
    summary = [
        f'Dataset: {_short(dataset).as_posix()}',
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
        f'Total: {lines}   Correct: {totals["correct"]}   Incorrect: {wrong}'
        f'   Accuracy: {100 * totals["correct"] / lines:.2f}%',
        f'Total time: {total_time:.2f}s',
    ]

    if output is None:          # scoring another tool: don't touch results/
        print()
        print('\n'.join(summary))
        return totals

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
    print(f'\nSaved to {_short(output / "results.csv")} and {_short(output / "summary.txt")}')
    return totals


def summary_table(results):
    """The table the project description asks for: one row per dataset and
    a combined row. `results` is [(name, totals)]."""
    rows = [(name, sum(t.values()), t['correct']) for name, t in results]
    if len(rows) > 1:
        rows.append(('Combined dataset', sum(r[1] for r in rows), sum(r[2] for r in rows)))
    lines = [f"{'Dataset':20s}{'Total':>7s}{'Correct':>10s}{'Incorrect':>12s}{'Accuracy':>11s}"]
    for name, total, correct in rows:
        lines.append(f'{name:20s}{total:7d}{correct:10d}{total - correct:12d}'
                     f'{100 * correct / total:10.2f}%')
    return '\n'.join(lines) + '\n'


def load_mapper(path):
    spec = importlib.util.spec_from_file_location('tool_under_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.line_mappings


def _percent(part, whole):
    return f'{100 * part / whole:.1f}' if whole else '0.0'


def _short(path):
    return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path


def main():
    parser = argparse.ArgumentParser(
        description='Score the line-mapping tool against a dataset.'
    )
    parser.add_argument(
        'dataset', nargs='?', type=Path,
        help='dataset folder: flat like eclipseTest, or with old_versions/, '
             'new_versions/ and ground_truth/ (default: both datasets)'
    )
    parser.add_argument(
        'output', nargs='?', type=Path,
        help='folder to write results.csv and summary.txt'
    )
    parser.add_argument('--tool', type=Path,
                        help='score another tool (a .py file with line_mappings)')
    parser.add_argument('-v', '--verbose', action='store_true',
                        help='list every line the tool got wrong')
    args = parser.parse_args()
    mapper = load_mapper(args.tool) if args.tool else None

    if args.dataset:
        output = args.output.resolve() if args.output else None
        if output is None and not args.tool:
            output = (ROOT / 'results' / args.dataset.resolve().name).resolve()
        return evaluate(args.dataset.resolve(), output, mapper, args.verbose)

    # no dataset given: both datasets, then the combined table
    results = []
    for name, dataset, output in DEFAULT_RUNS:
        print(f'\n===== {name} =====')
        totals = run(dataset, None if args.tool else output, mapper, args.verbose)
        if totals:
            results.append((name, totals))
    if not results:
        return 1
    table = summary_table(results)
    if not args.tool:
        (ROOT / 'results' / 'summary.txt').write_text(table, encoding='utf-8')
    print('\n' + table)
    return 0


if __name__ == '__main__':
    sys.exit(main())
