"""
COMP-3110 Project - Question 1: track lines between two versions of a file.
Group: Hayden Longerich, Adam Harb, Drew VanKesteren, Ayushmaan Roy (110168184), Ayeen Ahmed

This is our version of LHDiff (language-independent hybrid line mapping),
following the five steps from the project slides:

  1. Preprocess   - every line is lowercased and runs of whitespace become
                    one space.
  2. Diff         - a diff of the normalized lines finds the unchanged lines.
                    Old lines it reports as deleted go in the "left list" and
                    new lines it reports as added go in the "right list".
  3. Candidates   - for every left line we make a simhash of its content and
                    of its context (4 lines above and 4 below), and keep the
                    k=15 right lines with the smallest combined hamming
                    distance.
  4. Resolve      - for each left line and its candidates we work out the
                    real score 0.6 * content + 0.4 * context, where content
                    is normalized Levenshtein similarity and context is
                    cosine similarity. The best pairs above the threshold
                    are mapped, best score first, so every line is used once.
  5. Line splits  - a left line that was split over several new lines is
                    found by joining the new lines one at a time while the
                    similarity keeps going up. We also do the same thing the
                    other way around for lines that were merged together
                    (several old lines -> one new line).

Things we added on top of the slides:
  - Merges (many old lines -> one new line), as described in step 5 above.
  - Splits with edits: when a line was split and its pieces were also
    changed (e.g. one import of three names becomes three imports), the
    joined pieces no longer look like the old line. Step 5 then also
    accepts neighbouring pieces that are made of the old line's words, if
    together they cover at least 90% of those words.
  - Step 6, gap filling: an old line still unmapped after step 5 that sits
    in a small gap between mapped lines can match a line in that same gap
    with a lower score (it was probably just edited a lot).
  - Steps 4 and 6 also need the text itself to be at least a little alike
    (0.2 Levenshtein similarity), so a line is never matched only because
    the lines around it agree.
  - Speed: a bit-parallel edit distance, simhashes packed so one XOR +
    popcount scores a pair, edit distances only worked out when needed
    (lazy heap), and moved blocks matched up front. These give the same
    answers, just faster. Only for very big files (over 2 million line
    pairs to compare) do we switch to simhash bands (LSH), which can miss
    a candidate now and then.

Usage:
    python src/lhdiff/main.py old_file new_file

For every line of the old file it prints the matching line of the new file
(line numbers start at 1), or -1 if the line has no match in the new file:
    Old file line    New file line
    1 1
    2 3
    3 -1
A line that was split over several new lines lists all of them, first one
first, e.g. "40 20,21,22".

From Python, track_lines(old_path, new_path) gives the same mapping as a
list of (old line, new line, other new lines of a split).
"""

# Only small built-in modules are imported. The project is ranked on speed and
# argparse, difflib and hashlib together added about 40 ms to every run, more
# than the matching itself takes for most files.
import heapq
import sys
from bisect import bisect_left
from math import sqrt

try:
    from _blake2 import blake2b        # the C code behind hashlib.blake2b
except ImportError:                    # some other Python build
    from hashlib import blake2b

CONTEXT_SIZE = 4          # lines above and below used as context
CANDIDATE_COUNT = 15      # k from the slides
MATCH_THRESHOLD = 0.45    # minimum combined score to map a changed line
SPLIT_THRESHOLD = 0.75    # minimum similarity for a split or merge
MAX_GROUP = 8             # most lines one split/merge can cover
SPLIT_WINDOW = 30         # how far step 5 looks from where a line should be
GAP_THRESHOLD = 0.35      # lower score accepted inside a small gap (step 6)
GAP_SIZE = 10             # biggest gap (in new lines) step 6 will fill
MIN_CONTENT = 0.2         # step 4 also needs at least this much text similarity
                          # (in a tiny file every line has the same context,
                          #  so context alone must not be enough)
GAP_MIN_CONTENT = 0.2     # step 6 also needs at least this much text similarity
WORD_COVER = 0.9         # a split with edits must keep this share of the old line's words
PART_SHARE = 0.75         # ... and most words of each piece must come from the old line
MIN_WORDS = 4             # ... and the old line needs at least this many different words
PAIR_LIMIT = 2_000_000    # above this many pairs, use simhash bands (LSH)


# ---------------------------------------------------------------------------
# Step 1: preprocessing
# ---------------------------------------------------------------------------

def normalize(line):
    return " ".join(line.lower().split())


WEAK_SIZE = 2             # a line with this many letters/digits or fewer is "weak"


def is_weak(norm):
    """A line with almost nothing in it, like "}", ");", "else" or "end".
    It looks the same everywhere, so where it is matters more than what it
    says."""
    return sum(c.isalnum() for c in norm) <= WEAK_SIZE


# ---------------------------------------------------------------------------
# Similarity measures
# ---------------------------------------------------------------------------

def levenshtein(a, b):
    """Edit distance using the bit-parallel method (Myers 1999 / Hyyro 2001).

    Each column of the normal dynamic programming table is kept as bits of
    one Python integer, so we only loop over the characters of one string.
    This gives the same answer as the usual table but runs a lot faster.
    """
    if a == b:
        return 0
    if not a or not b:
        return len(a) + len(b)

    # a common start or end doesn't change the distance, so cut it off first
    # (similar lines usually share most of their text)
    short = min(len(a), len(b))
    if a[0] == b[0]:
        lo, hi = 1, short
        while lo < hi:                      # binary search on the prefix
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

    # Only the low m bits matter. &, |, ^, + and << never move high bits
    # down, so we only have to cut pv and mv back to m bits each round.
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
    """Normalized Levenshtein similarity between 0 and 1."""
    if a == b:
        return 1.0
    longest = max(len(a), len(b))
    if longest == 0:
        return 1.0
    return 1.0 - levenshtein(a, b) / longest


def cosine(a, b, norm_a, norm_b):
    """Cosine similarity of two word count dictionaries."""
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


# ---------------------------------------------------------------------------
# Simhash
#
# A normal 64 bit simhash keeps 64 counters: for every token, counter b goes
# up if bit b of the token's hash is 1 and down if it is 0, and the final
# bit b is 1 when the counter ends up positive.
#
# To avoid a Python loop over 64 bits for every token, we keep all 64
# counters inside one big integer, 16 bits per counter ("spread" form). Then
# adding a token is one integer addition. A counter is positive when more
# than half of the tokens had that bit set, which we can test for all 64
# counters at once by adding a constant and looking at the top bit of every
# 16 bit field. Those 64 top bits are then packed into a normal 64 bit int.
# ---------------------------------------------------------------------------

FIELD = 16
TOP_BITS = sum(1 << (FIELD * b + FIELD - 1) for b in range(64))
ONES = sum(1 << (FIELD * b) for b in range(64))
MAX_TOKENS = (1 << (FIELD - 1)) - 1
TO_DIGITS = bytes.maketrans(b"\x00\x01", b"01")

# spread form of every possible byte, so a 64 bit hash takes 8 lookups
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
    """Turn the summed spread hashes of `count` tokens into a 64 bit simhash."""
    if count == 0 or count > MAX_TOKENS:
        return 0
    half = count // 2 + 1                       # counter must be above half
    top = (total + ONES * ((1 << (FIELD - 1)) - half)) & TOP_BITS
    # one 0/1 byte per counter -> a string of 64 binary digits -> an int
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


# ---------------------------------------------------------------------------
# Step 2: diff
# ---------------------------------------------------------------------------

def unchanged_lines(a, b):
    """Pairs (i, j) of lines that the diff says are unchanged."""
    pairs = []
    n, m = len(a), len(b)

    # common start and end of the files first, this is the usual case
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
    """Blocks of lines that are the same in a[alo:ahi] and b[blo:bhi].

    This is the same method Python's difflib.SequenceMatcher uses (without
    its "junk" rules): take the longest run of equal lines, then do the same
    thing on the part before it and the part after it. We wrote it out here
    so we don't have to import difflib, which is slow to load."""
    where = {}                          # line text -> positions in b
    for j in range(blo, bhi):
        where.setdefault(b[j], []).append(j)

    blocks = []
    todo = [(alo, ahi, blo, bhi)]
    whole = (blo, bhi)
    while todo:
        alo, ahi, blo, bhi = todo.pop()
        best_i, best_j, best = alo, blo, 0
        run = {}                        # run[j] = equal lines ending at (i, j)
        inside = (blo, bhi) == whole    # then every position is in range
        for i in range(alo, ahi):
            spots = where.get(a[i])
            if not spots:
                run = {}
                continue
            if not inside:              # only the positions in [blo, bhi)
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


# ---------------------------------------------------------------------------
# The main algorithm
# ---------------------------------------------------------------------------

def neighbours(nonblank, index):
    """Line numbers of the 4 non-blank lines above and the 4 below `index`."""
    lo, hi = 0, len(nonblank)
    while lo < hi:                       # binary search for index's position
        mid = (lo + hi) // 2
        if nonblank[mid] < index:
            lo = mid + 1
        else:
            hi = mid
    after = lo + 1 if lo < len(nonblank) and nonblank[lo] == index else lo
    return nonblank[max(0, lo - CONTEXT_SIZE):lo] + nonblank[after:after + CONTEXT_SIZE]


class LineInfo:
    """What steps 3 and 4 need to know about one changed line."""
    __slots__ = ("key", "content_hash", "context_hash", "context", "norm")


def describe(norm, lines):
    """Simhash key, context word counts and context length for each line."""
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
        # content hash 3 times and context hash 2 times side by side, so the
        # popcount of one XOR is 3 * content distance + 2 * context distance,
        # which is the slides' 0.6 / 0.4 weighting times 5
        info.key = (content | content << 64 | content << 128
                    | context << 192 | context << 256)
        infos[index] = info
    return infos


def band_values(info):
    """The 8 bytes of the content simhash and the 8 bytes of the context
    simhash, used as LSH bands for very big files."""
    return (info.content_hash.to_bytes(8, "little")
            + info.context_hash.to_bytes(8, "little"))


def line_mappings(old, new):
    """Map lines of `old` to lines of `new` (both are lists of strings).

    Returns a sorted list of (old index, tuple of new indexes), 0-based.
    Old lines that are missing from the result were deleted.
    """
    a = [normalize(x) for x in old]
    b = [normalize(x) for x in new]
    n, m = len(a), len(b)

    result = {}               # old index -> tuple of new indexes
    new_used = [False] * m

    # Step 2: unchanged lines
    for i, j in unchanged_lines(a, b):
        result[i] = (j,)
        new_used[j] = True

    left = [i for i in range(n) if i not in result and a[i]]
    right = [j for j in range(m) if not new_used[j] and b[j]]
    if not left or not right:
        return sorted(result.items())

    # Moved code: a changed line whose text and whole context (4 lines above
    # and below) are exactly the same as one right line would score a
    # perfect 1.0 in step 4 and be mapped first anyway. When that pair is
    # the only one with that text and context we map it now, so blocks of
    # moved code don't make steps 3 and 4 slow.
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

    # Step 3: simhash of content and context, and the k closest right lines
    left_info, right_info = describe(a, left), describe(b, right)
    right_keys = [right_info[j].key for j in right]
    shift = len(right).bit_length()
    low = (1 << shift) - 1

    # Comparing every left line with every right line is fine for normal
    # files. For huge ones we only compare lines whose simhash agrees on at
    # least one 8 bit band (locality sensitive hashing), so the work stays
    # small. Similar lines have close simhashes, so they almost always
    # share a band.
    bands = None
    if len(left) * len(right) > PAIR_LIMIT:
        bands = {}
        for r, j in enumerate(right):
            info = right_info[j]
            for band, value in enumerate(band_values(info)):
                bands.setdefault((band, value), []).append(r)

    by_text = {}              # exact same text is always a candidate
    for j in right:
        by_text.setdefault(b[j], []).append(j)

    # Where each changed old line should land: between the new lines of the
    # closest unchanged lines above and below it (from step 2).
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

    # Step 4: score the candidates and resolve conflicts, best score first.
    # The edit distance is the slow part, so every pair first goes in the
    # heap with an upper bound on its score (the content part can't be
    # higher than the shorter length over the longer one). Only when a pair
    # reaches the top of the heap and both lines are still free do we work
    # out its real score and put it back. This gives the same result as
    # scoring every pair first and then sorting them.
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
            # distance in the high bits, position in the low bits, so a
            # plain sort of integers puts the closest lines first
            keys = [((lk ^ rk).bit_count() << shift) | r for r, rk in enumerate(right_keys)]
            keys.sort()
            candidates = {right[key & low] for key in keys[:CANDIDATE_COUNT]}
        else:
            candidates = set(right)
        same = by_text.get(a[i], ())
        if len(same) <= CANDIDATE_COUNT:      # not for "}" in a big file
            candidates.update(same)

        length = len(a[i])
        weak = is_weak(a[i])
        for j in candidates:
            # a line like "}" or "else" looks the same everywhere, so it may
            # only match inside the gap between its mapped neighbours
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
        if context_score is not None:            # only a bound so far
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


def fill_gaps(a, b, result, new_used, left_info, right_info):
    """Our extra step after LHDiff's five. If an old line is still unmapped
    but sits between two mapped lines, and the new file has unmapped lines
    in the same small gap, the line most likely became one of those, even
    when it was edited too much to pass MATCH_THRESHOLD on its own. So inside
    a gap we accept a lower score. Lines mapped by the earlier steps are
    never changed here."""
    n, m = len(a), len(b)
    above = [-1] * n            # new line of the closest mapped line above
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
            if content < GAP_MIN_CONTENT:      # the text has to look a bit alike,
                continue                       # not just the lines around it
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
    """Cheap test: most 2-letter pieces of `piece` must appear in `whole`.
    Saves doing an edit distance for lines that can't be part of each other."""
    if len(piece) < 2:
        return piece in whole
    grams = bigrams(piece)
    return len(grams & bigrams(whole)) >= 0.6 * len(grams)


def grow(target, pieces, start, free, lo, hi):
    """Join neighbouring free pieces to pieces[start] (on either side) while
    the joined text keeps getting closer to `target`.
    Returns (first, last, similarity) of the best group."""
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
    """The set of names and numbers in a line ("a.b(c)" -> {"a", "b", "c"})."""
    found = _words_cache.get(text)
    if found is None:
        found = _words_cache[text] = frozenset(
            "".join(c if c.isalnum() or c == "_" else " " for c in text).split())
    return found


def grow_by_words(target, pieces, start, free, lo, hi):
    """Like grow(), but for a split where the pieces were also edited, e.g.
    "import { A, B } from './x'" -> "import A from './x/A'" and
    "import B from './x/B'". The joined text is too different for edit
    distance, so instead we add neighbouring free pieces that are made of the
    old line's words and bring in words that no chosen piece has yet.
    Returns (first, last, share of the old line's words covered)."""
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

    # (a) A changed line mapped in step 4 may only be one part of a split
    #     (old i -> new j-1, j, j+1 ...) or of a merge (old i-1, i, ... -> new j).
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

        # split with edits: the pieces still hold the old line's words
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

    # (b) The slides' step 5: an old line and new lines that are all still
    #     unmapped. We only look between the nearest mapped lines around it,
    #     because a split or merge stays in the same place in the file, and
    #     at most SPLIT_WINDOW lines from where the line should be.
    def make_gap():
        new_of_old = [-1] * n
        for i, js in result.items():
            new_of_old[i] = js[0]
        above = [(-1, -1)] * n        # (old line, new line) of the anchor above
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
            if hi <= lo:              # crossing anchors (moved code): look nearby
                lo, hi = max(-1, lo - SPLIT_WINDOW), min(m, lo + SPLIT_WINDOW)
            lo += 1
            if hi - lo > 2 * SPLIT_WINDOW:
                guess = min(max(lo + (i - k - 1), lo), hi - 1)
                lo, hi = max(lo, guess - SPLIT_WINDOW), min(hi, guess + SPLIT_WINDOW)
            return lo, hi
        return gap

    gap = make_gap()

    # splits: one unmapped old line -> several unmapped new lines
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

    # merges: several unmapped old lines -> one unmapped new line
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


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def read_lines(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        text = f.read()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def track_lines(old_path, new_path):
    """The method the project asks for: takes the paths of the old and the
    new file and returns, for every line of the old file, a tuple
    (old line, new line, other new lines). Line numbers start at 1. The new
    line is -1 when the old line has no matching line in the new file. When
    an old line was split over several new lines, the new line is the first
    one and the rest are in "other new lines" (otherwise that is empty)."""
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
    """Prints the mapping of every old line as a two column table."""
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
