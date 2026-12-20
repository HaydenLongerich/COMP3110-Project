# COMP-3110 Project - Task 2: build the ground-truth XML for our dataset.
# Group: Hayden Longerich, Adam Harb, Drew VanKesteren, Ayushmaan Roy (110168184), Ayeen Ahmed
#
# Turns dataset/truth_notes.txt into one XML file per pair in dataset/ground_truth.
# Usage: python scripts/build_xml.py [--show]

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "dataset")
NOTES = os.path.join(DATA, "truth_notes.txt")
OLD = os.path.join(DATA, "old_versions")
NEW = os.path.join(DATA, "new_versions")
OUT = os.path.join(DATA, "ground_truth")


def read_lines(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        text = f.read().replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


# Reads the hand-written answers from truth_notes.txt.
def parse_notes():
    tests = []
    current = None
    for number, raw in enumerate(open(NOTES, encoding="utf-8"), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("["):
            current = {"file": line.strip("[]"), "comments": [], "rows": []}
            tests.append(current)
        elif line.startswith("#"):
            if current is not None:
                current["comments"].append(line.lstrip("# "))
        else:
            orig, answers = line.split()
            current["rows"].append((int(orig), [int(x) for x in answers.split(",")], number))
    return tests


# Checks the answers and writes the XML files.
def main():
    show = "--show" in sys.argv
    tests = parse_notes()
    problems = 0
    total = 0

    for n, test in enumerate(tests, 1):
        stem, ext = os.path.splitext(test["file"])
        old = read_lines(os.path.join(OLD, test["file"]))
        new = read_lines(os.path.join(NEW, test["file"]))
        seen = set()
        if show:
            print(f"\n===== {test['file']}")
        for orig, answers, note_line in test["rows"]:
            total += 1
            if orig in seen:
                print(f"{test['file']}: old line {orig} listed twice (notes line {note_line})")
                problems += 1
            seen.add(orig)
            if not 1 <= orig <= len(old) or not old[orig - 1].strip():
                print(f"{test['file']}: old line {orig} is missing or blank (notes line {note_line})")
                problems += 1
                continue
            if -1 in answers and len(answers) > 1:
                print(f"{test['file']}: old line {orig} can't be both deleted and kept (notes line {note_line})")
                problems += 1
            for a in answers:
                if a != -1 and (not 1 <= a <= len(new) or not new[a - 1].strip()):
                    print(f"{test['file']}: new line {a} is missing or blank (notes line {note_line})")
                    problems += 1
            if show:
                print(f"  {orig:5d}  {old[orig - 1].strip()[:95]}")
                for a in answers:
                    text = new[a - 1].strip()[:95] if a > 0 else "(deleted)"
                    print(f"    -> {a:5d}  {text}")

        xml = [f'<TEST NAME="{stem}" FILE="{test["file"]}">']
        for comment in test["comments"]:
            xml.append(f"  <!-- {comment.replace('--', '-')} -->")
        for orig, answers, _ in test["rows"]:
            if len(answers) == 1:
                xml.append(f'  <LOCATION ORIG="{orig}" NEW="{answers[0]}" />')
            else:
                xml.append(f'  <LOCATION ORIG="{orig}" NEW="{answers[0]}" >')
                for alt in answers[1:]:
                    xml.append(f'    <ALT NEW="{alt}"/>')
                xml.append("  </LOCATION>")
        xml.append("</TEST>")
        with open(os.path.join(OUT, f"{stem}.xml"), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(xml) + "\n")

    print(f"\n{len(tests)} tests, {total} tracked lines, {problems} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
