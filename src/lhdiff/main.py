
import argparse
import bisect
import difflib
import hashlib
import heapq
import math
import re
from collections import Counter, defaultdict

MIN_MATCH_SCORE = 0.60
MIN_SPLIT_SCORE = 0.78
CANDIDATE_COUNT = 15
MAX_SPLIT_LINES = 8
CONTENT_WEIGHT = 0.6
CONTEXT_WEIGHT = 0.4


TOKEN = re.compile(r'\w+|[^\w\s]')
SYMBOL_SPACING = re.compile(r' ?([^\w\s]) ?')


def normalize(line):
    # Lowercase, collapse whitespace, and drop spaces next to symbols,
    # so "start= stop+1;" and "start = stop + 1;" are the same line
    line = " ".join(line.lower().split())
    return SYMBOL_SPACING.sub(r'\1', line)


def is_weak(line):
    # Lines like "}", "try {" or "else {" appear all over a file, so
    # on their own they say little about where they belong
    return len(re.findall(r'\w+', line)) <= 1


def compact(line):
    # Whitespace is dropped entirely when joining split/merged lines,
    # so "foo(" + "a, b)" lines up with "foo(a, b)"
    return "".join(line.lower().split())


def levenshtein_similarity(a, b, minimum=0.0):
    """Normalized Levenshtein similarity (1.0 = identical).

    If the similarity would be below `minimum`, the calculation stops
    early and 0.0 is returned, since the caller would reject it anyway.
    """
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0

    longest = max(len(a), len(b))
    limit = int((1.0 - minimum) * longest + 1e-9)

    if abs(len(a) - len(b)) > limit:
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

        if min(current) > limit:
            return 0.0

        previous = current

    return 1.0 - previous[-1] / longest


def similarity_bound(a_chars, a_len, b_chars, b_len):
    """Cheap upper bound on levenshtein_similarity, from character counts.

    Every character one side has and the other lacks needs at least one
    edit, so this never underestimates the real similarity.
    """
    longest = max(a_len, b_len)
    if not longest:
        return 1.0

    missing = max(
        sum((a_chars - b_chars).values()),
        sum((b_chars - a_chars).values())
    )

    return 1.0 - missing / longest


def context(lines, index):
    lo = max(0, index - 4)
    hi = min(len(lines), index + 5)

    return " ".join(
        normalize(lines[k])
        for k in range(lo, hi)
        if k != index
    )


def word_vector(text):
    counts = Counter(TOKEN.findall(text))
    norm = math.sqrt(sum(x * x for x in counts.values()))
    return counts, norm


def cosine_vectors(a, b):
    aa, norm_a = a
    bb, norm_b = b

    if not aa and not bb:
        return 1.0
    if not aa or not bb:
        return 0.0

    if len(bb) < len(aa):
        aa, bb = bb, aa

    dot = sum(value * bb.get(key, 0)
              for key, value in aa.items())

    return dot / (norm_a * norm_b)


def cosine_similarity(a, b):
    return cosine_vectors(word_vector(a), word_vector(b))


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


def find_groups(single, single_free, multi, multi_free):
    """Find lines of `single` that became a run of lines in `multi`.

    Used both ways: old -> new finds split lines, and
    new -> old finds lines that were merged together.
    Returns (score, single_index, multi_indices) tuples.
    """
    found = []
    free = set(multi_free)
    starts = sorted(k for k in free if multi[k])

    for i in single_free:
        target = single[i]
        length = len(target)

        if not length:
            continue

        target_chars = Counter(target)
        longest_allowed = length / MIN_SPLIT_SCORE
        shortest_allowed = length * MIN_SPLIT_SCORE

        for start in starts:
            joined = ""
            indices = []

            for k in range(
                start,
                min(len(multi), start + MAX_SPLIT_LINES)
            ):
                if k not in free:
                    break

                joined += multi[k]
                indices.append(k)

                if len(joined) > longest_allowed:
                    break
                if len(indices) < 2 or not multi[k]:
                    continue
                if len(joined) < shortest_allowed:
                    continue

                if similarity_bound(
                    target_chars, length,
                    Counter(joined), len(joined)
                ) < MIN_SPLIT_SCORE:
                    continue

                score = levenshtein_similarity(
                    target, joined, MIN_SPLIT_SCORE
                )

                if score < MIN_SPLIT_SCORE:
                    continue

                # Joining must beat every piece on its own, otherwise
                # it's just one edited line plus some neighbours
                if all(
                    score > levenshtein_similarity(target, multi[f])
                    for f in indices
                ):
                    found.append((score, i, tuple(indices)))

    return found


def line_mappings(old, new):
    old_norm = [normalize(x) for x in old]
    new_norm = [normalize(x) for x in new]

    used_old = set()
    used_new = set()
    result = {}

    def assign(olds, news):
        for i in olds:
            result[i] = news
        used_old.update(olds)
        used_new.update(news)

    def is_free(olds, news):
        return not (
            any(i in used_old for i in olds)
            or any(j in used_new for j in news)
        )

    # Step 2: unchanged lines, found with diff
    matcher = difflib.SequenceMatcher(
        None, old_norm, new_norm, autojunk=False
    )

    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            i = block.a + offset
            j = block.b + offset

            # Blank lines are kept too: when diff lines them up
            # between unchanged code, they really are the same line
            assign((i,), (j,))

    # Diff matches are in order, so each unmatched old line has a
    # matching "gap" in the new file between its nearest anchors
    anchor_old = sorted(result)
    anchor_new = [result[i][0] for i in anchor_old]

    def in_gap(i, j):
        k = bisect.bisect_left(anchor_old, i)
        lo = anchor_new[k - 1] if k else -1
        hi = anchor_new[k] if k < len(anchor_old) else len(new)
        return lo < j < hi

    def allowed(i, j):
        # A weak line like "}" may only match inside its own gap,
        # not some lookalike hundreds of lines away
        return not is_weak(old_norm[i]) or in_gap(i, j)

    old_ctx = [word_vector(context(old, i)) for i in range(len(old))]
    new_ctx = [word_vector(context(new, j)) for j in range(len(new))]

    # Identical lines that moved, best surrounding context first
    positions = defaultdict(list)
    for j, line in enumerate(new_norm):
        if line and j not in used_new:
            positions[line].append(j)

    moved = []
    for i, line in enumerate(old_norm):
        if i in used_old or not line:
            continue

        for j in positions.get(line, ()):
            if not allowed(i, j):
                continue
            moved.append((
                cosine_vectors(old_ctx[i], new_ctx[j]), i, j
            ))

    moved.sort(key=lambda x: (-x[0], x[1], x[2]))

    for _, i, j in moved:
        if is_free((i,), (j,)):
            assign((i,), (j,))

    # Step 5: one line split into several, or several merged into one
    old_compact = [compact(x) for x in old]
    new_compact = [compact(x) for x in new]

    free_old = [i for i in range(len(old)) if i not in used_old]
    free_new = [j for j in range(len(new)) if j not in used_new]

    groups = [
        (score, (i,), js)
        for score, i, js in find_groups(
            old_compact, free_old, new_compact, free_new
        )
    ] + [
        (score, ins, (j,))
        for score, j, ins in find_groups(
            new_compact, free_new, old_compact, free_old
        )
    ]

    groups.sort(key=lambda x: (-x[0], x[1], x[2]))

    for _, olds, news in groups:
        if is_free(olds, news):
            assign(olds, news)

    # Steps 3-4: slightly modified lines. SimHash shortlists the
    # CANDIDATE_COUNT closest unmatched lines, then the real
    # content + context score picks between them.
    free_old = [
        i for i in range(len(old))
        if i not in used_old and old_norm[i]
    ]
    free_new = [
        j for j in range(len(new))
        if j not in used_new and new_norm[j]
    ]

    old_content_hash = {i: simhash(old_norm[i]) for i in free_old}
    new_content_hash = {j: simhash(new_norm[j]) for j in free_new}
    old_ctx_hash = {i: simhash(context(old, i)) for i in free_old}
    new_ctx_hash = {j: simhash(context(new, j)) for j in free_new}

    edited = []

    for i in free_old:
        options = free_new
        if is_weak(old_norm[i]):
            options = [j for j in free_new if in_gap(i, j)]

        ranked = heapq.nsmallest(
            CANDIDATE_COUNT,
            options,
            key=lambda j: (
                CONTENT_WEIGHT * hamming(
                    old_content_hash[i], new_content_hash[j]
                )
                + CONTEXT_WEIGHT * hamming(
                    old_ctx_hash[i], new_ctx_hash[j]
                ),
                j
            )
        )

        for j in ranked:
            surrounding = cosine_vectors(old_ctx[i], new_ctx[j])

            # Content score this pair needs to reach the threshold
            needed = (
                MIN_MATCH_SCORE - CONTEXT_WEIGHT * surrounding
            ) / CONTENT_WEIGHT

            content = levenshtein_similarity(
                old_norm[i], new_norm[j], max(0.0, needed)
            )

            score = (
                CONTENT_WEIGHT * content
                + CONTEXT_WEIGHT * surrounding
            )

            if score >= MIN_MATCH_SCORE:
                edited.append((score, i, j))

    edited.sort(key=lambda x: (-x[0], x[1], x[2]))

    for _, i, j in edited:
        if is_free((i,), (j,)):
            assign((i,), (j,))

    return sorted(result.items())


def main():
    parser = argparse.ArgumentParser(
        description="Print which lines of OLD map to which lines of NEW."
    )
    parser.add_argument('old', help="old version of the file")
    parser.add_argument('new', help="new version of the file")

    args = parser.parse_args()

    with open(args.old, encoding='utf-8', errors='replace') as file:
        old = file.read().splitlines()

    with open(args.new, encoding='utf-8', errors='replace') as file:
        new = file.read().splitlines()

    result = dict(line_mappings(old, new))

    # Every old line gets a row; -1 means it has no match in the new file
    for i in range(len(old)):
        if i in result:
            numbers = ",".join(
                str(j + 1) for j in result[i]
            )
        else:
            numbers = "-1"

        # Two columns: old line, then new line(s) or -1
        print(f"{i + 1} {numbers}")


if __name__ == '__main__':
    main()
