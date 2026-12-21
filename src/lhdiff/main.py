# COMP-3110 Project - Task 1: track lines between two versions of a file.
# Group: Hayden Longerich, Adam Harb, Drew VanKesteren, Ayushmaan Roy (110168184), Ameen Saeed
#
# Our version of LHDiff: preprocess, diff, simhash candidates, resolve
# conflicts, detect splits/merges, plus our own gap-filling step.
# Usage: python src/lhdiff/main.py OLD_FILE NEW_FILE

import heapq
import sys
from bisect import bisect_left
from math import sqrt

try:
    from _blake2 import blake2b
except ImportError:
    from hashlib import blake2b

# Settings for the matching steps (context size, k and score thresholds).
CONTEXT_SIZE = 4
CANDIDATE_COUNT = 15
MATCH_THRESHOLD = 0.45
SPLIT_THRESHOLD = 0.75
MAX_GROUP = 8
SPLIT_WINDOW = 30
GAP_THRESHOLD = 0.35
GAP_SIZE = 10
MIN_CONTENT = 0.2
GAP_MIN_CONTENT = 0.2
WORD_COVER = 0.9
PART_SHARE = 0.75
MIN_WORDS = 4
PAIR_LIMIT = 2_000_000


# Step 1: preprocessing - lowercase and squash whitespace.
def normalize(line):
    return " ".join(line.lower().split())


WEAK_SIZE = 2


def is_weak(norm):
    return sum(c.isalnum() for c in norm) <= WEAK_SIZE


# Similarity measures: bit-parallel edit distance (Myers/Hyyro) and cosine.
def levenshtein(a, b):
    if a == b:
        return 0
    if not a or not b:
        return len(a) + len(b)

    short = min(len(a), len(b))
    if a[0] == b[0]:
        lo, hi = 1, short
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if a[:mid] == b[:mid]:
                lo = mid
            else:
                hi = mid - 1
        a, b = a[lo:], b[lo:]
        short -= lo
    if short and a[-1] == b[-1]:
        lo, hi = 1, short
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if a[-mid:] == b[-mid:]:
                lo = mid
            else:
                hi = mid - 1
        a, b = a[:-lo], b[:-lo]

    if len(a) < len(b):
        a, b = b, a
    m = len(b)
    if m == 0:
        return len(a)

    peq = {}
    bit = 1
    for ch in b:
        peq[ch] = peq.get(ch, 0) | bit
        bit <<= 1

    mask = (1 << m) - 1
    last = 1 << (m - 1)
    pv = mask
    mv = 0
    dist = m
    get = peq.get

    for ch in a:
        eq = get(ch, 0)
        xv = eq | mv
        xh = (((eq & pv) + pv) ^ pv) | eq
        ph = mv | ~(xh | pv)
        mh = pv & xh
        if ph & last:
            dist += 1
        elif mh & last:
            dist -= 1
        ph = (ph << 1) | 1
        pv = ((mh << 1) | ~(xv | ph)) & mask
        mv = ph & xv & mask

    return dist


def text_similarity(a, b):
    if a == b:
        return 1.0
    longest = max(len(a), len(b))
    if longest == 0:
        return 1.0
    return 1.0 - levenshtein(a, b) / longest


def cosine(a, b, norm_a, norm_b):
    if norm_a == 0 or norm_b == 0:
        return 1.0 if norm_a == norm_b else 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = 0
    for word, count in a.items():
        other = b.get(word)
        if other:
            dot += count * other
    return dot / (norm_a * norm_b)


# Simhash: 64 counters packed into one integer so each token is one addition.
FIELD = 16
TOP_BITS = sum(1 << (FIELD * b + FIELD - 1) for b in range(64))
ONES = sum(1 << (FIELD * b) for b in range(64))
MAX_TOKENS = (1 << (FIELD - 1)) - 1
TO_DIGITS = bytes.maketrans(b"\x00\x01", b"01")

BYTE_SPREAD = [sum(((v >> k) & 1) << (FIELD * k) for k in range(8))
               for v in range(256)]

_spread_cache = {}


def spread_hash(token):
    value = _spread_cache.get(token)
    if value is None:
        h = int.from_bytes(
            blake2b(token.encode("utf-8"), digest_size=8).digest(), "little")
        value = 0
        for q in range(8):
            value |= BYTE_SPREAD[(h >> (8 * q)) & 255] << (8 * FIELD * q)
        _spread_cache[token] = value
    return value


def finish_simhash(total, count):
    if count == 0 or count > MAX_TOKENS:
        return 0
    half = count // 2 + 1
    top = (total + ONES * ((1 << (FIELD - 1)) - half)) & TOP_BITS
    flags = (top >> (FIELD - 1)).to_bytes(8 * FIELD, "little")[::2]
    return int(flags.translate(TO_DIGITS), 2)


def simhash(tokens):
    tokens = tokens[:MAX_TOKENS]
    total = 0
    for token in tokens:
        total += spread_hash(token)
    return finish_simhash(total, len(tokens))


def char_grams(text):
    text = text.replace(" ", "")
    if len(text) < 3:
        return [text] if text else []
    return [text[i:i + 3] for i in range(len(text) - 2)]


# Step 2: diff - find the lines that did not change.
def unchanged_lines(a, b):
    pairs = []
    n, m = len(a), len(b)

    start = 0
    while start < n and start < m and a[start] == b[start]:
        pairs.append((start, start))
        start += 1
    end = 0
    while end < n - start and end < m - start and a[n - 1 - end] == b[m - 1 - end]:
        end += 1

    for i, j, size in matching_blocks(a, b, start, n - end, start, m - end):
        for k in range(size):
            pairs.append((i + k, j + k))

    for k in range(end):
        pairs.append((n - end + k, m - end + k))
    return pairs


def matching_blocks(a, b, alo, ahi, blo, bhi):
    where = {}
    for j in range(blo, bhi):
        where.setdefault(b[j], []).append(j)

    blocks = []
    todo = [(alo, ahi, blo, bhi)]
    whole = (blo, bhi)
    while todo:
        alo, ahi, blo, bhi = todo.pop()
        best_i, best_j, best = alo, blo, 0
        run = {}
        inside = (blo, bhi) == whole
        for i in range(alo, ahi):
            spots = where.get(a[i])
            if not spots:
                run = {}
                continue
            if not inside:
                spots = spots[bisect_left(spots, blo):bisect_left(spots, bhi)]
            new_run = {}
            get = run.get
            for j in spots:
                k = new_run[j] = get(j - 1, 0) + 1
                if k > best:
                    best_i, best_j, best = i - k + 1, j - k + 1, k
            run = new_run
        if best:
            blocks.append((best_i, best_j, best))
            if alo < best_i and blo < best_j:
                todo.append((alo, best_i, blo, best_j))
            if best_i + best < ahi and best_j + best < bhi:
                todo.append((best_i + best, ahi, best_j + best, bhi))
    blocks.sort()
    return blocks


def neighbours(nonblank, index):
    lo, hi = 0, len(nonblank)
    while lo < hi:
        mid = (lo + hi) // 2
        if nonblank[mid] < index:
            lo = mid + 1
        else:
            hi = mid
    after = lo + 1 if lo < len(nonblank) and nonblank[lo] == index else lo
    return nonblank[max(0, lo - CONTEXT_SIZE):lo] + nonblank[after:after + CONTEXT_SIZE]


class LineInfo:
    __slots__ = ("key", "content_hash", "context_hash", "context", "norm")


def describe(norm, lines):
    nonblank = [k for k in range(len(norm)) if norm[k]]
    words = {}
    hashes = {}
    infos = {}

    for index in lines:
        counts = {}
        total = 0
        size = 0
        for k in neighbours(nonblank, index):
            w = words.get(k)
            if w is None:
                w = words[k] = norm[k].split()
            h = hashes.get(k)
            if h is None:
                h = 0
                for word in w:
                    h += spread_hash(word)
                hashes[k] = h
            for word in w:
                counts[word] = counts.get(word, 0) + 1
            total += h
            size += len(w)

        content = simhash(char_grams(norm[index]))
        context = finish_simhash(total, size)
        info = LineInfo()
        info.content_hash = content
        info.context_hash = context
        info.context = counts
        info.norm = sqrt(sum(c * c for c in counts.values()))
        info.key = (content | content << 64 | content << 128
                    | context << 192 | context << 256)
        infos[index] = info
    return infos


def band_values(info):
    return (info.content_hash.to_bytes(8, "little")
            + info.context_hash.to_bytes(8, "little"))


# The main algorithm: maps old lines to new lines (0-based).
def line_mappings(old, new):
    a = [normalize(x) for x in old]
    b = [normalize(x) for x in new]
    n, m = len(a), len(b)

    result = {}
    new_used = [False] * m

    # Step 2: map unchanged lines
    for i, j in unchanged_lines(a, b):
        result[i] = (j,)
        new_used[j] = True

    left = [i for i in range(n) if i not in result and a[i]]
    right = [j for j in range(m) if not new_used[j] and b[j]]
    if not left or not right:
        return sorted(result.items())

    # Moved blocks with identical text and context are matched up front
    nonblank_a = [i for i in range(n) if a[i]]
    nonblank_b = [j for j in range(m) if b[j]]
    left_exact = {}
    for i in left:
        key = (a[i],) + tuple(a[k] for k in neighbours(nonblank_a, i))
        left_exact.setdefault(key, []).append(i)
    right_exact = {}
    for j in right:
        key = (b[j],) + tuple(b[k] for k in neighbours(nonblank_b, j))
        right_exact.setdefault(key, []).append(j)
    for key, olds in left_exact.items():
        news = right_exact.get(key)
        if news and len(news) == 1 and len(olds) == 1:
            result[olds[0]] = (news[0],)
            new_used[news[0]] = True
    left = [i for i in left if i not in result]
    right = [j for j in right if not new_used[j]]
    if not left or not right:
        return sorted(result.items())

    # Step 3: simhash candidates (k closest right lines)
    left_info, right_info = describe(a, left), describe(b, right)
    right_keys = [right_info[j].key for j in right]
    shift = len(right).bit_length()
    low = (1 << shift) - 1

    bands = None
    if len(left) * len(right) > PAIR_LIMIT:
        bands = {}
        for r, j in enumerate(right):
            info = right_info[j]
            for band, value in enumerate(band_values(info)):
                bands.setdefault((band, value), []).append(r)

    by_text = {}
    for j in right:
        by_text.setdefault(b[j], []).append(j)

    above = [-1] * n
    below = [m] * n
    last = -1
    for i in range(n):
        if i in result:
            last = result[i][0]
        above[i] = last
    last = m
    for i in range(n - 1, -1, -1):
        if i in result:
            last = result[i][0]
        below[i] = last

    # Step 4: resolve conflicts, best combined score first
    heap = []
    for i in left:
        info = left_info[i]
        lk = info.key
        if bands is not None:
            pool = set()
            for band, value in enumerate(band_values(info)):
                pool.update(bands.get((band, value), ()))
            keys = [((lk ^ right_keys[r]).bit_count() << shift) | r for r in pool]
            keys.sort()
            candidates = {right[key & low] for key in keys[:CANDIDATE_COUNT]}
        elif len(right) > CANDIDATE_COUNT:
            keys = [((lk ^ rk).bit_count() << shift) | r for r, rk in enumerate(right_keys)]
            keys.sort()
            candidates = {right[key & low] for key in keys[:CANDIDATE_COUNT]}
        else:
            candidates = set(right)
        same = by_text.get(a[i], ())
        if len(same) <= CANDIDATE_COUNT:
            candidates.update(same)

        length = len(a[i])
        weak = is_weak(a[i])
        for j in candidates:
            if weak and not above[i] < j < below[i]:
                continue
            other = right_info[j]
            context_score = cosine(info.context, other.context, info.norm, other.norm)
            size = len(b[j])
            bound = 0.6 * min(length, size) / max(length, size) + 0.4 * context_score
            if bound >= MATCH_THRESHOLD:
                heap.append((-bound, i, j, context_score))
    heapq.heapify(heap)

    while heap:
        negative, i, j, context_score = heapq.heappop(heap)
        if i in result or new_used[j]:
            continue
        if context_score is not None:
            content = text_similarity(a[i], b[j])
            score = 0.6 * content + 0.4 * context_score
            if score >= MATCH_THRESHOLD and content >= MIN_CONTENT:
                heapq.heappush(heap, (-score, i, j, None))
            continue
        result[i] = (j,)
        new_used[j] = True

    # Step 5: line splits and merges
    detect_splits_and_merges(a, b, result, new_used, set(left))

    # Step 6 (ours): fill small gaps
    fill_gaps(a, b, result, new_used, left_info, right_info)

    return sorted(result.items())


# Step 6: match leftover lines inside small gaps between mapped lines.
def fill_gaps(a, b, result, new_used, left_info, right_info):
    n, m = len(a), len(b)
    above = [-1] * n
    last = -1
    for i in range(n):
        above[i] = last
        if i in result:
            last = max(result[i])
    below = [m] * n
    last = m
    for i in range(n - 1, -1, -1):
        below[i] = last
        if i in result:
            last = min(result[i])

    found = []
    for i in range(n):
        if i in result or i not in left_info:
            continue
        lo, hi = above[i], below[i]
        if hi - lo - 1 < 1 or hi - lo - 1 > GAP_SIZE:
            continue
        info = left_info[i]
        for j in range(lo + 1, hi):
            if new_used[j] or j not in right_info:
                continue
            other = right_info[j]
            content = text_similarity(a[i], b[j])
            if content < GAP_MIN_CONTENT:
                continue
            score = 0.6 * content + 0.4 * cosine(info.context, other.context, info.norm, other.norm)
            if score >= GAP_THRESHOLD:
                found.append((score, i, j))

    found.sort(key=lambda f: (-f[0], f[1], f[2]))
    for score, i, j in found:
        if i in result or new_used[j]:
            continue
        result[i] = (j,)
        new_used[j] = True


def squash(text):
    return text.replace(" ", "")


_bigram_cache = {}


def bigrams(text):
    grams = _bigram_cache.get(text)
    if grams is None:
        grams = _bigram_cache[text] = {text[k:k + 2] for k in range(len(text) - 1)}
    return grams


def could_be_part(piece, whole):
    if len(piece) < 2:
        return piece in whole
    grams = bigrams(piece)
    return len(grams & bigrams(whole)) >= 0.6 * len(grams)


# Helpers for step 5: join neighbouring lines while similarity improves.
def grow(target, pieces, start, free, lo, hi):
    first = last = start
    joined = pieces[start]
    best = text_similarity(target, joined)
    while last - first + 1 < MAX_GROUP:
        options = []
        if last + 1 < hi and free(last + 1) and pieces[last + 1]:
            text = joined + pieces[last + 1]
            options.append((text_similarity(target, text), first, last + 1, text))
        if first - 1 >= lo and free(first - 1) and pieces[first - 1]:
            text = pieces[first - 1] + joined
            options.append((text_similarity(target, text), first - 1, last, text))
        if not options:
            break
        score, new_first, new_last, text = max(options)
        if score <= best:
            break
        best, first, last, joined = score, new_first, new_last, text
    return first, last, best


_words_cache = {}


def words(text):
    found = _words_cache.get(text)
    if found is None:
        found = _words_cache[text] = frozenset(
            "".join(c if c.isalnum() or c == "_" else " " for c in text).split())
    return found


def grow_by_words(target, pieces, start, free, lo, hi):
    goal = words(target)
    covered = words(pieces[start]) & goal
    first = last = start
    while last - first + 1 < MAX_GROUP:
        options = []
        for k in (last + 1, first - 1):
            if lo <= k < hi and free(k) and pieces[k]:
                piece = words(pieces[k])
                shared = piece & goal
                if piece and len(shared) >= PART_SHARE * len(piece):
                    gain = len(shared - covered)
                    if gain:
                        options.append((gain, -k, k, shared))
        if not options:
            break
        _, _, k, shared = max(options)
        covered |= shared
        first, last = min(first, k), max(last, k)
    return first, last, len(covered) / len(goal)


# Step 5: one old line -> several new lines (split) and the reverse (merge).
def detect_splits_and_merges(a, b, result, new_used, changed_old):
    n, m = len(a), len(b)
    sa = [squash(x) for x in a]
    sb = [squash(x) for x in b]
    mapped_old = [False] * n
    for i in result:
        mapped_old[i] = True

    def new_free(k):
        return not new_used[k]

    def old_free(k):
        return not mapped_old[k]

    for i in sorted(changed_old):
        if i not in result or len(result[i]) != 1 or not sa[i]:
            continue
        j = result[i][0]
        alone = text_similarity(sa[i], sb[j])
        if alone == 1.0:
            continue

        first, last, score = grow(sa[i], sb, j, new_free, 0, m)
        if last > first and score > alone and score >= SPLIT_THRESHOLD:
            result[i] = tuple(range(first, last + 1))
            for k in range(first, last + 1):
                new_used[k] = True
            continue

        goal = words(a[i])
        if len(goal) >= MIN_WORDS and len(words(b[j]) & goal) < WORD_COVER * len(goal):
            first, last, cover = grow_by_words(a[i], b, j, new_free, 0, m)
            if last > first and cover >= WORD_COVER:
                result[i] = tuple(range(first, last + 1))
                for k in range(first, last + 1):
                    new_used[k] = True
                continue

        first, last, score = grow(sb[j], sa, i, old_free, 0, n)
        if last > first and score > alone and score >= SPLIT_THRESHOLD:
            for k in range(first, last + 1):
                result[k] = (j,)
                mapped_old[k] = True

    def make_gap():
        new_of_old = [-1] * n
        for i, js in result.items():
            new_of_old[i] = js[0]
        above = [(-1, -1)] * n
        below = [(n, m)] * n
        anchor = (-1, -1)
        for i in range(n):
            above[i] = anchor
            if new_of_old[i] >= 0:
                anchor = (i, new_of_old[i])
        anchor = (n, m)
        for i in range(n - 1, -1, -1):
            below[i] = anchor
            if new_of_old[i] >= 0:
                anchor = (i, new_of_old[i])

        def gap(i):
            k, lo = above[i]
            hi = below[i][1]
            if hi <= lo:
                lo, hi = max(-1, lo - SPLIT_WINDOW), min(m, lo + SPLIT_WINDOW)
            lo += 1
            if hi - lo > 2 * SPLIT_WINDOW:
                guess = min(max(lo + (i - k - 1), lo), hi - 1)
                lo, hi = max(lo, guess - SPLIT_WINDOW), min(hi, guess + SPLIT_WINDOW)
            return lo, hi
        return gap

    gap = make_gap()

    found = []
    for i in range(n):
        if mapped_old[i] or not sa[i]:
            continue
        lo, hi = gap(i)
        for j in range(lo, hi):
            if new_used[j] or not sb[j] or len(sb[j]) >= len(sa[i]):
                continue
            if not could_be_part(sb[j], sa[i]):
                continue
            first, last, score = grow(sa[i], sb, j, new_free, j, hi)
            if last > first and score >= SPLIT_THRESHOLD:
                found.append((score, i, first, last))
    found.sort(key=lambda f: (-f[0], f[1], f[2]))
    for score, i, first, last in found:
        if mapped_old[i] or any(new_used[k] for k in range(first, last + 1)):
            continue
        result[i] = tuple(range(first, last + 1))
        mapped_old[i] = True
        for k in range(first, last + 1):
            new_used[k] = True

    gap = make_gap()
    found = []
    for i in range(n):
        if mapped_old[i] or not sa[i]:
            continue
        lo, hi = gap(i)
        for j in range(lo, hi):
            if new_used[j] or not sb[j] or len(sa[i]) >= len(sb[j]):
                continue
            if not could_be_part(sa[i], sb[j]):
                continue
            first, last, score = grow(sb[j], sa, i, old_free, i, n)
            if last > first and score >= SPLIT_THRESHOLD:
                found.append((score, first, last, j))
    found.sort(key=lambda f: (-f[0], f[1], f[3]))
    for score, first, last, j in found:
        if new_used[j] or any(mapped_old[k] for k in range(first, last + 1)):
            continue
        for k in range(first, last + 1):
            result[k] = (j,)
            mapped_old[k] = True
        new_used[j] = True


def read_lines(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        text = f.read()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


# Command line: the method the project asks for, printing and main().
def track_lines(old_path, new_path):
    old = read_lines(old_path)
    new = read_lines(new_path)
    found = dict(line_mappings(old, new))
    rows = []
    for i in range(len(old)):
        js = found.get(i)
        if js:
            rows.append((i + 1, js[0] + 1, tuple(j + 1 for j in js[1:])))
        else:
            rows.append((i + 1, -1, ()))
    return rows


def print_mapping(old_path, new_path, out=None):
    out = out or sys.stdout
    lines = ["Old file line    New file line"]
    for old_line, new_line, more in track_lines(old_path, new_path):
        lines.append(f"{old_line} {','.join(str(j) for j in (new_line,) + more)}")
    out.write("\n".join(lines) + "\n")


USAGE = """usage: python src/lhdiff/main.py OLD_FILE NEW_FILE

Prints, for every line of OLD_FILE, which line of NEW_FILE it matches
(line numbers start at 1). -1 means the line has no matching line in the
new file. A line that was split over several new lines lists all of them,
first one first, e.g. "40 20,21,22".
"""


def main(argv):
    if len(argv) == 2 and argv[1] in ("-h", "--help"):
        sys.stdout.write(USAGE)
        return 0
    if len(argv) != 3:
        sys.stderr.write(USAGE)
        return 2

    try:
        print_mapping(argv[1], argv[2])
    except OSError as error:
        sys.stderr.write(f"main.py: error: can't read {error.filename}: {error.strerror}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
