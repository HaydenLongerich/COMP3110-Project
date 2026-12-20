"""Extra experiments for the report (Task 3).

    python scripts/experiments.py            # all of them
    python scripts/experiments.py ablation   # one of: ablation, tokenize,
                                             #   heldout, kinds

ablation  turn off one step of the tool at a time and score both datasets
tokenize  split lines into tokens before comparing them (LHDiff slides 46-47)
heldout   pick the settings using one dataset only, then score the other one
kinds     accuracy for each kind of ground-truth line (unchanged text,
          edited, deleted, split)

Nothing in src/ is changed. Each experiment swaps a setting or a step of the
tool for the run and puts it back afterwards. Results go to
results/experiments/.
"""

import contextlib
import io
import itertools
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

import evaluate as ev                     # noqa: E402
import src.lhdiff.main as tool            # noqa: E402

DATASETS = [('Provided', ev.PROVIDED), ('New', ev.OURS)]
OUT = ROOT / 'results' / 'experiments'


@contextlib.contextmanager
def swapped(**changes):
    """Replace names in the tool's module for the length of a `with`."""
    saved = {name: getattr(tool, name) for name in changes}
    for name, value in changes.items():
        setattr(tool, name, value)
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(tool, name, value)


def accuracy(dataset):
    """(correct, total) for the tool as it is set up right now."""
    with contextlib.redirect_stdout(io.StringIO()):
        totals = ev.run(dataset, None, tool.line_mappings)
    lines = sum(totals.values())
    return totals['correct'], lines


def both():
    return [accuracy(path) for _, path in DATASETS]


def row(label, results):
    cells = [f'{c}/{t} ({100 * c / t:.2f}%)' for c, t in results]
    c = sum(r[0] for r in results)
    t = sum(r[1] for r in results)
    cells.append(f'{100 * c / t:.2f}%')
    return f'{label:<34} ' + '  '.join(f'{x:<18}' for x in cells)


def header():
    return f'{"":<34} ' + '  '.join(f'{x:<18}' for x in ('Provided', 'New', 'Combined'))


# ---------------------------------------------------------------------------
# Ablation: one step off at a time
# ---------------------------------------------------------------------------

def ablation():
    nothing = lambda *args, **kwargs: None    # noqa: E731
    runs = [
        ('Full tool', {}),
        ('No step 2 (diff of unchanged lines)', {'unchanged_lines': lambda a, b: []}),
        ('No simhash shortlist (all pairs)', {'CANDIDATE_COUNT': 10 ** 9}),
        ('No context (context score fixed)', {'cosine': lambda *args: 1.0}),
        ('No weak-line rule', {'is_weak': lambda norm: False}),
        ('No step 5 (split/merge)', {'detect_splits_and_merges': nothing}),
        ('No step 6 (gap filling)', {'fill_gaps': nothing}),
        ('Only steps 1-4', {'detect_splits_and_merges': nothing, 'fill_gaps': nothing}),
    ]
    lines = ['Ablation: accuracy with one part of the tool turned off', '', header()]
    for label, changes in runs:
        with swapped(**changes):
            lines.append(row(label, both()))
    return lines


# ---------------------------------------------------------------------------
# Tokenization (LHDiff slides 46-47)
# ---------------------------------------------------------------------------

TOKEN = re.compile(r'[A-Za-z_][A-Za-z0-9_]*|\d+|\S')


def tokenized(line):
    # "int sum=0;" and "int sum = 0 ;" both become "int sum = 0 ;"
    return ' '.join(TOKEN.findall(line.lower()))


def split_words(line):
    # also split camelCase and snake_case names: "lineReader" -> "line reader"
    line = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', line).replace('_', ' ')
    return tokenized(line)


def tokenize():
    lines = ['Tokenization: how each line is normalized before comparing',
             '', header()]
    for label, func in [('Whitespace + lower case (ours)', tool.normalize),
                        ('Tokenized (operators split off)', tokenized),
                        ('Tokenized + split identifiers', split_words)]:
        with swapped(normalize=func):
            lines.append(row(label, both()))
    return lines


# ---------------------------------------------------------------------------
# Held-out: choose the settings on one dataset, score the other
# ---------------------------------------------------------------------------

GRID = {
    'MATCH_THRESHOLD': [0.35, 0.40, 0.45, 0.50, 0.55],
    'SPLIT_THRESHOLD': [0.65, 0.75, 0.85],
    'GAP_THRESHOLD': [0.25, 0.35, 0.45],
    'CONTEXT_SIZE': [2, 4, 6],
}


def heldout():
    names = list(GRID)
    scores = []                      # (settings, provided, new)
    for values in itertools.product(*GRID.values()):
        settings = dict(zip(names, values))
        with swapped(**settings):
            provided, new = both()
        scores.append((settings, provided, new))

    def best(index):
        # highest accuracy on one dataset; ties go to the setting nearest ours
        ours = {n: getattr(tool, n) for n in names}
        def distance(s):
            return sum(GRID[n].index(s[n]) != GRID[n].index(ours[n]) for n in names)
        return max(scores, key=lambda s: (s[index][0], -distance(s[0])))

    current = both()
    lines = [f'Held-out check: {len(scores)} settings tried '
             f'({", ".join(f"{n} in {v}" for n, v in GRID.items())})', '']

    def show(s):
        return ', '.join(f'{n}={v}' for n, v in s.items())

    for tune, test, index, other in [('Provided', 'New', 1, 2), ('New', 'Provided', 2, 1)]:
        chosen = best(index)
        c, t = chosen[other]
        c0, t0 = current[other - 1]
        lines += [f'Tuned on {tune} only -> {show(chosen[0])}',
                  f'  {tune} (tuning set): {chosen[index][0]}/{chosen[index][1]}'
                  f' ({100 * chosen[index][0] / chosen[index][1]:.2f}%)',
                  f'  {test} (never seen): {c}/{t} ({100 * c / t:.2f}%)'
                  f'   vs {100 * c0 / t0:.2f}% with our settings', '']

    news = sorted(100 * s[2][0] / s[2][1] for s in scores)
    provided = sorted(100 * s[1][0] / s[1][1] for s in scores)
    lines += [f'Spread over all settings: Provided {provided[0]:.2f}-{provided[-1]:.2f}%,'
              f' New {news[0]:.2f}-{news[-1]:.2f}%']
    return lines


# ---------------------------------------------------------------------------
# Accuracy by kind of line
# ---------------------------------------------------------------------------

def kind_of(old_text, new_lines, accepted):
    if -1 in accepted:
        return 'Deleted'
    if len(accepted) > 1:
        return 'Split (has ALT)'
    j = min(accepted) - 1
    if 0 <= j < len(new_lines) and tool.normalize(old_text) == tool.normalize(new_lines[j]):
        return 'Same text (kept or moved)'
    return 'Edited'


def kinds():
    order = ['Same text (kept or moved)', 'Edited', 'Deleted', 'Split (has ALT)']
    lines = ['Accuracy by kind of ground-truth line', '',
             f'{"Kind":<28}' + ''.join(f'{d:<22}' for d, _ in DATASETS)]
    table = {}
    for dname, path in DATASETS:
        counts = {k: [0, 0] for k in order}
        for _, _, old_path, new_path, expected in ev.find_cases(path):
            old, new = tool.read_lines(old_path), tool.read_lines(new_path)
            mapping = {i + 1: {j + 1 for j in js} for i, js in tool.line_mappings(old, new)}
            for orig, accepted in expected:
                kind = kind_of(old[orig - 1] if orig <= len(old) else '', new, accepted)
                counts[kind][1] += 1
                if ev.outcome(mapping.get(orig), accepted) == 'correct':
                    counts[kind][0] += 1
        table[dname] = counts
    for k in order:
        cells = []
        for dname, _ in DATASETS:
            c, t = table[dname][k]
            cells.append(f'{c}/{t} ({100 * c / t:.1f}%)' if t else '-')
        lines.append(f'{k:<28}' + ''.join(f'{x:<22}' for x in cells))
    return lines


EXPERIMENTS = {'ablation': ablation, 'tokenize': tokenize,
               'heldout': heldout, 'kinds': kinds}


def main(argv):
    chosen = argv[1:] or list(EXPERIMENTS)
    OUT.mkdir(parents=True, exist_ok=True)
    for name in chosen:
        if name not in EXPERIMENTS:
            print(f'unknown experiment {name!r}; pick from {", ".join(EXPERIMENTS)}')
            return 2
        text = '\n'.join(EXPERIMENTS[name]()) + '\n'
        (OUT / f'{name}.txt').write_text(text, encoding='utf-8')
        print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
