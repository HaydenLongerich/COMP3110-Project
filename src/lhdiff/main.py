
import argparse
import difflib
import math
from collections import Counter

def normalize(line):
    return " ".join(line.lower().split())


def context(lines, index):
    lo = max(0, index - 4)
    hi = min(len(lines), index + 5)

    return " ".join(
        normalize(lines[k])
        for k in range(lo, hi)
        if k != index
    )


def cosine_similarity(a, b):
    aa = Counter(a.split())
    bb = Counter(b.split())

    if not aa and not bb:
        return 1.0
    if not aa or not bb:
        return 0.0

    dot = sum(value * bb.get(key, 0)
              for key, value in aa.items())

    norm_a = math.sqrt(sum(x * x for x in aa.values()))
    norm_b = math.sqrt(sum(x * x for x in bb.values()))

    return dot / (norm_a * norm_b)


def line_mappings(old, new):
    old_norm = [normalize(x) for x in old]
    new_norm = [normalize(x) for x in new]

    candidates = []

    matcher = difflib.SequenceMatcher(
        None, old_norm, new_norm, autojunk=False
    )

    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            i = block.a + offset
            j = block.b + offset

            if old_norm[i]:
                candidates.append((3, 1.0, i, (j,)))

    positions = {}
    for j, line in enumerate(new_norm):
        if line:
            positions.setdefault(line, []).append(j)

    for i, line in enumerate(old_norm):
        for j in positions.get(line, ()):
            score = cosine_similarity(context(old, i), context(new, j))
            candidates.append((2, 1.0 + 0.001 * score, i, (j,)))

    candidates.sort(
        key=lambda x: (-x[0], -x[1], x[2], x[3])
    )

    used_old = set()
    used_new = set()
    result = {}

    # First, match identical lines
    for priority, score, i, js in candidates:
        if priority < 2:
            continue

        if i in used_old or any(
            j in used_new for j in js
        ):
            continue

        used_old.add(i)
        used_new.update(js)
        result[i] = js

    return sorted(result.items())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        'old', nargs='?', default='old.txt'
    )
    parser.add_argument(
        'new', nargs='?', default='new.txt'
    )

    args = parser.parse_args()

    with open(args.old, encoding='utf-8') as file:
        old = file.read().splitlines()

    with open(args.new, encoding='utf-8') as file:
        new = file.read().splitlines()

    for i, indices in line_mappings(old, new):
        numbers = ", ".join(
            str(j + 1) for j in indices
        )
        print(f"{i + 1} - {numbers}")


if __name__ == '__main__':
    main()
