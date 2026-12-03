
import argparse
import difflib
import hashlib
import math
import re
from collections import Counter

MIN_MATCH_SCORE = 0.60
MIN_SPLIT_SCORE = 0.78
CANDIDATE_COUNT = 15
MAX_SPLIT_LINES = 4


def normalize(line):
    return " ".join(line.lower().split())


def levenshtein_similarity(a, b):
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0

    if len(b) > len(a):
        a, b = b, a

    previous = list(range(len(b) + 1))

    for i, ca in enumerate(a, 1):
        current = [i]

        for j, cb in enumerate(b, 1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (ca != cb)
            ))

        previous = current

    return 1.0 - previous[-1] / max(len(a), len(b))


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


def simhash(text):
    words = re.findall(r'\w+|[^\w\s]', text)
    tokens = words + [
        text[i:i + 3]
        for i in range(max(0, len(text) - 2))
    ]

    if not tokens:
        return 0

    weights = [0] * 64

    for token, frequency in Counter(tokens).items():
        digest = hashlib.blake2b(
            token.encode('utf-8'),
            digest_size=8
        ).digest()

        bits = int.from_bytes(digest, 'big')

        for bit in range(64):
            weights[bit] += (
                frequency if (bits >> bit) & 1
                else -frequency
            )

    return sum(
        (1 << bit)
        for bit in range(64)
        if weights[bit] > 0
    )


def hamming(a, b):
    return (a ^ b).bit_count()


def combined_similarity(old, new, i, j):
    content = levenshtein_similarity(
        normalize(old[i]),
        normalize(new[j])
    )

    surrounding = cosine_similarity(
        context(old, i),
        context(new, j)
    )

    return 0.6 * content + 0.4 * surrounding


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

    old_ctx_hash = [
        simhash(context(old, i))
        for i in range(len(old))
    ]

    new_ctx_hash = [
        simhash(context(new, j))
        for j in range(len(new))
    ]

    old_content_hash = [simhash(s) for s in old_norm]
    new_content_hash = [simhash(s) for s in new_norm]

    for i in range(len(old)):
        if not old_norm[i]:
            continue

        ranked = sorted(
            range(len(new)),
            key=lambda j: (
                0.6 * hamming(
                    old_content_hash[i],
                    new_content_hash[j]
                )
                + 0.4 * hamming(
                    old_ctx_hash[i],
                    new_ctx_hash[j]
                ),
                j
            )
        )[:CANDIDATE_COUNT]

        ranked = set(ranked) | {
            j for j, s in enumerate(new_norm)
            if s == old_norm[i]
        }

        for j in ranked:
            if not new_norm[j]:
                continue

            score = combined_similarity(old, new, i, j)

            if old_norm[i] == new_norm[j]:
                context_score = cosine_similarity(
                    context(old, i),
                    context(new, j)
                )

                candidates.append((
                    2,
                    1.0 + 0.001 * context_score,
                    i,
                    (j,)
                ))

            elif score >= MIN_MATCH_SCORE:
                candidates.append((1, score, i, (j,)))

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

    # Next, detect lines that were split
    split_candidates = []

    for i in range(len(old)):
        if i in used_old or not old_norm[i]:
            continue

        for j in range(len(new)):
            if j in used_new:
                continue

            fragments = []

            for k in range(
                j,
                min(len(new), j + MAX_SPLIT_LINES)
            ):
                if k in used_new:
                    break

                fragments.append(new_norm[k])

                if len(fragments) < 2:
                    continue

                joined = " ".join(fragments)

                score = levenshtein_similarity(
                    old_norm[i], joined
                )

                if score >= MIN_SPLIT_SCORE and all(
                    score > levenshtein_similarity(old_norm[i], fragment)
                    for fragment in fragments
                ):
                    split_candidates.append((
                        score,
                        i,
                        tuple(range(j, k + 1))
                    ))

    split_candidates.sort(
        key=lambda x: (-x[0], x[1], x[2])
    )

    for score, i, js in split_candidates:
        if i in used_old or any(
            j in used_new for j in js
        ):
            continue

        result[i] = js
        used_old.add(i)
        used_new.update(js)

    # Finally, match slightly modified lines
    for priority, score, i, js in candidates:
        if priority != 1:
            continue

        if i in used_old or any(
            j in used_new for j in js
        ):
            continue

        result[i] = js
        used_old.add(i)
        used_new.update(js)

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
