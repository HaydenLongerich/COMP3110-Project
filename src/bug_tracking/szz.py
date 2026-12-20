"""
COMP-3110 Project - Question 3 (bonus): find bug-introducing changes.
Group: Hayden Longerich, Adam Harb, Drew VanKesteren, Ayushmaan Roy (110168184), Ayeen Ahmed

This is the SZZ method (Sliwerski, Zimmermann and Zeller, 2005), but with our
own line tracker (src/lhdiff/main.py) used to follow lines back through history:

  1. Find the bug-fix commits by looking at the commit messages (fix, bug,
     defect, "closes #12", ...). Commits that only change documentation are
     skipped, because they can't fix a bug in the code.
  2. For each bug-fix commit, map the file before the fix to the file after
     it with our tool. Old lines that the fix deleted or changed are the
     "buggy" lines. Blank lines, lines that are only brackets like "}" and
     comment lines are ignored.
  3. Trace every buggy line back through the history of its file. At each
     older commit we map the file before that commit to the file after it.
     If the line was only moved, re-indented or split/merged (same text once
     the spaces are taken out) we keep going back. The first commit where
     the line was really added or changed is the bug-introducing commit.

Normal SZZ uses `git blame` for step 3. Blame can't follow a line that was
moved inside the file or split over two lines, so it blames the commit that
moved it. Our tool follows those, which is the point of this extension.
Run with --blame to see where the two answers differ.

Usage (from the repo folder):
    python src/bug_tracking/szz.py REPO                  every bug-fix commit on HEAD
    python src/bug_tracking/szz.py REPO --limit 20       only the 20 newest bug fixes
    python src/bug_tracking/szz.py REPO --commit abc123  just this commit
    python src/bug_tracking/szz.py REPO --blame          also show what git blame says
    python src/bug_tracking/szz.py REPO --csv out.csv    also save every buggy line
    python src/bug_tracking/szz.py --classify "Fix login error (#123)"

Merges are followed into the branch a line came from, like git blame does.
"""

import argparse
import csv
import os
import re
import subprocess
import sys
import time

# the line tracker from Question 1 lives in src/lhdiff
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lhdiff"))
from main import line_mappings  # noqa: E402

# ---------------------------------------------------------------------------
# Step 1: which commits are bug fixes
# ---------------------------------------------------------------------------

# words that say a commit fixes a bug. \b stops "prefix", "fixture", "debug"
FIX_WORDS = re.compile(
    r"\b(fix(e[sd]|ing)?|bug(s|fix(es)?)?|hotfix(es)?|defects?|faults?|"
    r"regressions?|crash(es|ed|ing)?)\b", re.IGNORECASE)
# a reference to an issue: GitHub "#123" or JIRA "LANG-1234"
ISSUE = re.compile(r"(?<![\w&])#\d+\b|\b[A-Z][A-Z0-9]+-\d+\b")

# "docs: fix typo" / "style: fix indentation" (conventional commit types that
# by definition don't change what the code does)
NOT_CODE = re.compile(r"\s*(docs|doc|style)(\([^)]*\))?!?:", re.IGNORECASE)

DOC_EXTENSIONS = {".md", ".markdown", ".rst", ".txt", ".adoc", ".asciidoc"}
DOC_NAMES = {"readme", "license", "licence", "changelog", "changes", "authors",
             "contributors", "news", "history", "copying", "notice"}


def classify(message):
    """Is this commit message a bug fix? Returns (yes/no, reason).

    Like the original SZZ paper we look for keywords. An issue number on
    its own is not enough (on GitHub every merged pull request has one), but
    it makes us more sure when it comes with a keyword."""
    words = sorted({m.group(0).lower() for m in FIX_WORDS.finditer(message)})
    issues = ISSUE.findall(message)
    kind = NOT_CODE.match(message)
    if kind:
        return False, f"'{kind.group(1)}:' commit (not a code change)"
    if not words:
        return False, "no fix keyword" + (" (only an issue number)" if issues else "")
    reason = "keyword " + ", ".join(repr(w) for w in words)
    if issues:
        reason += " + issue " + ", ".join(issues[:3])
    return True, reason


def is_documentation(path):
    name = os.path.basename(path).lower()
    stem, ext = os.path.splitext(name)
    return ext in DOC_EXTENSIONS or stem in DOC_NAMES or name in DOC_NAMES


# ---------------------------------------------------------------------------
# Talking to git
# ---------------------------------------------------------------------------

class Git:
    def __init__(self, repo):
        self.repo = repo
        # one long running "git cat-file" reads every file version we need,
        # starting a new git process each time would be far slower
        self.cat = subprocess.Popen(["git", "-C", repo, "cat-file", "--batch"],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.cache = {}

    def close(self):
        if self.cat.poll() is None:
            self.cat.stdin.close()
            self.cat.wait()
        self.cat.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def run(self, *args):
        done = subprocess.run(["git", "-C", self.repo, *args],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.decode("utf-8", "replace").strip())
        return done.stdout.decode("utf-8", "replace")

    def lines(self, commit, path):
        """The lines of `path` at `commit`, or None if it isn't there or is binary."""
        key = (commit, path)
        if key in self.cache:
            return self.cache[key]
        self.cat.stdin.write(f"{commit}:{path}\n".encode("utf-8"))
        self.cat.stdin.flush()
        header = self.cat.stdout.readline().split()
        if len(header) < 3 or header[1] != b"blob":
            result = None
        else:
            data = self.cat.stdout.read(int(header[2]))
            self.cat.stdout.read(1)                     # newline after the data
            if b"\0" in data[:8000]:
                result = None                           # binary file
            else:
                # split on \n only, like git does, so our line numbers are
                # the same as git's (a lone \r stays part of its line)
                result = data.decode("utf-8", "replace").split("\n")
                if result and result[-1] == "":
                    result.pop()
                result = [x[:-1] if x.endswith("\r") else x for x in result]
        if len(self.cache) > 2000:
            self.cache.clear()
        self.cache[key] = result
        return result

    def commits(self, rev):
        """(hash, date, subject, full message) of every non-merge commit, newest first."""
        out = self.run("log", "--no-merges", "--date=short",
                       "--format=%x1e%H%x1f%ad%x1f%s%x1f%B", rev)
        result = []
        for record in out.split("\x1e")[1:]:
            sha, date, subject, body = record.split("\x1f", 3)
            result.append((sha, date, subject, body.strip()))
        return result

    def changed_files(self, commit):
        """(path before, path after) of files the commit modified or renamed."""
        out = self.run("diff-tree", "--no-commit-id", "-r", "-M", "--name-status",
                       f"{commit}^", commit)
        files = []
        for row in out.splitlines():
            parts = row.split("\t")
            if parts[0] == "M":
                files.append((parts[1], parts[1]))
            elif parts[0].startswith("R") and len(parts) == 3:
                files.append((parts[1], parts[2]))
        return files

    def last_change(self, commit, path):
        """The newest commit at or before `commit` that changed `path`, and
        its parents. On a merge, git follows the side the file came from,
        so this finds the real commit and not the merge."""
        key = ("last", commit, path)
        if key not in self.cache:
            out = self.run("log", "-1", "--format=%H %P", commit, "--", path).split()
            self.cache[key] = (out[0], out[1:]) if out else (None, [])
        return self.cache[key]

    def path_in_parent(self, commit, parent, path):
        """What `path` was called in `parent` (it may have been renamed in
        `commit`), or None if the file didn't exist there."""
        if self.lines(parent, path) is not None:
            return path
        out = self.run("diff-tree", "-r", "-M", "--name-status", parent, commit)
        for row in out.splitlines():
            parts = row.split("\t")
            if parts[0].startswith("R") and len(parts) == 3 and parts[2] == path:
                return parts[1]
        return None

    def subject(self, commit):
        return self.run("log", "-1", "--format=%ad %s", "--date=short", commit).strip()

    def blame(self, commit, path):
        """What `git blame -w` (normal SZZ) says for each line (0-based).
        The porcelain format always gives the full 40-letter hash (the
        normal format cuts one letter off root/boundary commits)."""
        out = self.run("blame", "-w", "--porcelain", commit, "--", path)
        owners = {}
        for row in out.split("\n"):
            parts = row.split(" ")
            if len(parts) >= 3 and len(parts[0]) == 40 and parts[1].isdigit() and parts[2].isdigit():
                owners[int(parts[2]) - 1] = parts[0]
        return [owners.get(k, "") for k in range(max(owners) + 1)] if owners else []


# ---------------------------------------------------------------------------
# Step 2: the lines a fix deleted or changed
# ---------------------------------------------------------------------------

def squash(text):
    """The line with all whitespace taken out (case is kept)."""
    return "".join(text.split())


def worth_tracking(line):
    """Skip blank lines, lines that are only brackets/punctuation and lines
    that are only a comment, like the improved SZZ versions do."""
    text = line.strip()
    if not text or not any(c.isalnum() for c in text):
        return False
    # comment starts: // and /* (C, Java, JS), "* " inside a /* */ block,
    # "-- " (SQL, Lua), <!-- (HTML). Not plain "*" or "--", because
    # "*ptr = 0;" and "--count;" are real C code.
    if text.startswith(("//", "/*", "*/", "* ", "-- ", "<!--")) or text == "*":
        return False
    if text.startswith("#") and (len(text) == 1 or not text[1].isalpha()):
        return False                     # "# comment", but keep "#include"
    return True


def buggy_lines(before, after):
    """Lines of `before` (0-based) that are deleted or changed in `after`."""
    mapping = dict(line_mappings(before, after))
    found = []
    for i, line in enumerate(before):
        if not worth_tracking(line):
            continue
        targets = mapping.get(i)
        if targets is None:
            found.append(i)                                  # deleted
        elif squash(line) != squash("".join(after[j] for j in targets)):
            # changed (a line that was only split up is not counted)
            merged = [k for k, js in mapping.items() if js == targets]
            if len(merged) < 2 or squash("".join(before[k] for k in sorted(merged))) \
                    != squash("".join(after[j] for j in targets)):
                found.append(i)
    return found


# ---------------------------------------------------------------------------
# Step 3: follow the buggy lines back to the commit that last changed them
# ---------------------------------------------------------------------------

def trace_back(git, start, path, wanted, max_steps=500):
    """For each line number in `wanted` (0-based, in `path` at commit
    `start`), find the commit that last really added or changed it.
    Returns {line: (commit, path, line number in that commit, 0-based)}.

    We jump from version to version of the file: from a version, git gives
    the last commit that changed the file. We map that commit's parent's
    version onto it with our tool. A line that is still there with the same
    text (maybe moved or split) is followed into the parent; any other line
    was added or changed by this commit. A merge has two parents, so a line
    is followed into whichever parent already had it."""
    found = {}
    work = [(start, path, git.lines(start, path), {line: line for line in wanted})]
    steps = 0
    while work:
        at, path, current, tracked = work.pop()
        commit, parents = git.last_change(at, path)
        if commit is None:                       # can't happen for a real file
            for line, now in tracked.items():
                found[line] = (at, path, now)
            continue
        steps += 1
        left = dict(tracked)
        for parent in parents if steps <= max_steps else []:
            if not left:
                break
            old_path = git.path_in_parent(commit, parent, path)
            before = git.lines(parent, old_path) if old_path else None
            if before is None:
                continue                          # file added (or binary)
            kept = unchanged(before, current, left)
            if kept:
                work.append((parent, old_path, before, kept))
                for line in kept:
                    del left[line]
        for line, now in left.items():            # added or changed here
            found[line] = (commit, path, now)
    return found


def unchanged(before, current, tracked):
    """Which tracked lines of `current` are still in `before` with the same
    text (spaces don't count, and a line that was split or merged counts as
    the same if the joined text is the same). Returns {line: line in before}."""
    mapping = line_mappings(before, current)
    came_from = {}                                # new line -> old lines
    for old_line, targets in mapping:
        for j in targets:
            came_from.setdefault(j, []).append(old_line)
    kept = {}
    for line, now in tracked.items():
        olds = came_from.get(now)
        if not olds:
            continue
        targets = mapping_targets(mapping, olds)
        if squash("".join(before[k] for k in olds)) == squash("".join(current[j] for j in targets)):
            kept[line] = olds[0]
    return kept


def mapping_targets(mapping, olds):
    wanted = set(olds)
    targets = set()
    for old_line, js in mapping:
        if old_line in wanted:
            targets.update(js)
    return sorted(targets)


# ---------------------------------------------------------------------------
# Putting it together
# ---------------------------------------------------------------------------

def analyse_fix(git, fix, use_blame=False):
    """All buggy lines of one bug-fix commit and where each one came from."""
    rows = []
    for before_path, after_path in git.changed_files(fix):
        if is_documentation(after_path):
            continue
        before = git.lines(f"{fix}^", before_path)
        after = git.lines(fix, after_path)
        if before is None or after is None:
            continue
        lines = buggy_lines(before, after)
        if not lines:
            continue
        origins = trace_back(git, f"{fix}^", before_path, lines)
        owners = git.blame(f"{fix}^", before_path) if use_blame else None
        for line in lines:
            commit, path, at = origins[line]
            rows.append({
                "file": before_path,
                "line": line + 1,
                "text": before[line].strip(),
                "introduced_by": commit,
                "introduced_in": path,
                "introduced_line": at + 1,
                "blame": owners[line] if owners and line < len(owners) else "",
            })
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Find bug-introducing commits from bug-fix commits (SZZ with our line tracker).")
    parser.add_argument("repo", nargs="?", help="path to a git repository")
    parser.add_argument("--rev", default="HEAD", help="branch or range to look at (default HEAD)")
    parser.add_argument("--commit", action="append", help="analyse this commit (can repeat)")
    parser.add_argument("--limit", type=int, help="only the newest N bug-fix commits")
    parser.add_argument("--blame", action="store_true", help="compare with git blame")
    parser.add_argument("--csv", help="write every buggy line to this CSV file")
    parser.add_argument("--classify", metavar="MESSAGE",
                        help="only say if MESSAGE looks like a bug fix")
    args = parser.parse_args(argv)

    if args.classify is not None:
        yes, reason = classify(args.classify)
        print(f"{'bug fix' if yes else 'not a bug fix'}: {reason}")
        return 0
    if not args.repo:
        parser.error("give a repository (or --classify MESSAGE)")

    if not os.path.isdir(args.repo):
        parser.error(f"{args.repo} is not a folder")
    check = subprocess.run(["git", "-C", args.repo, "rev-parse", "--verify", "-q", "HEAD"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check.returncode != 0:
        parser.error(f"{args.repo} is not a git repository with any commits")
    with Git(args.repo) as git:
        return report(git, args)


def report(git, args):
    started = time.perf_counter()
    if args.commit:
        fixes = [(git.run("rev-parse", c).strip(), "", "", "") for c in args.commit]
    else:
        fixes = [c for c in git.commits(args.rev) if classify(c[2] + "\n" + c[3])[0]]
        if args.limit:
            fixes = fixes[:args.limit]

    all_rows = []
    blamed = {}
    agree = differ = 0
    for n, (sha, date, subject, body) in enumerate(fixes, 1):
        if not subject:
            date, subject = git.subject(sha).split(" ", 1)
        try:
            rows = analyse_fix(git, sha, args.blame)
        except RuntimeError as error:                 # e.g. the very first commit
            print(f"\n[{n}/{len(fixes)}] {sha[:10]} skipped: {error}")
            continue
        print(f"\n[{n}/{len(fixes)}] fix {sha[:10]} {date} {subject[:70]}")
        if not rows:
            print("    no buggy lines (only added code, docs, or comments changed)")
        by_commit = {}
        for row in rows:
            row["fix"] = sha
            by_commit.setdefault(row["introduced_by"], []).append(row)
            if args.blame:
                if row["blame"] == row["introduced_by"]:
                    agree += 1
                else:
                    differ += 1
        for commit, group in by_commit.items():
            blamed[commit] = blamed.get(commit, 0) + 1
            print(f"    <- {commit[:10]} {git.subject(commit)[:70]}  ({len(group)} line(s))")
            for row in group[:5]:
                note = ""
                if args.blame and row["blame"] != commit:
                    note = f"   [git blame: {row['blame'][:10]}]"
                print(f"         {row['file']}:{row['line']}  {row['text'][:60]}{note}")
            if len(group) > 5:
                print(f"         ... {len(group) - 5} more")
        all_rows.extend(rows)

    seconds = time.perf_counter() - started
    print("\n" + "=" * 70)
    print(f"bug-fix commits analysed: {len(fixes)}")
    print(f"buggy lines traced:       {len(all_rows)}")
    print(f"bug-introducing commits:  {len(blamed)}")
    if args.blame and all_rows:
        print(f"same answer as git blame: {agree} of {agree + differ} lines "
              f"({100.0 * agree / (agree + differ):.1f}%)")
    top = sorted(blamed.items(), key=lambda kv: -kv[1])[:5]
    if top:
        print("commits that introduced the most fixed bugs:")
        for commit, count in top:
            print(f"    {count:3d} fix(es)  {commit[:10]} {git.subject(commit)[:60]}")
    print(f"time: {seconds:.1f} s")

    if args.csv:
        fields = ["fix", "file", "line", "text", "introduced_by", "introduced_in",
                  "introduced_line", "blame"]
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(all_rows)
        print(f"saved {len(all_rows)} rows to {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
