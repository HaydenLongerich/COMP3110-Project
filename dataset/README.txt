COMP-3110 Project - our new dataset (Task 2)
Group: Hayden Longerich, Adam Harb, Drew VanKesteren, Ayushmaan Roy (110168184), Ayeen Ahmed

  old_versions/NAME.ext   a file before a change
  new_versions/NAME.ext   the same file after it (same name in both folders)
  ground_truth/NAME.xml   where each tracked old line ended up in the new file:
                            <LOCATION ORIG="old line" NEW="new line" />
                          NEW="-1" means the line was deleted, and an
                          <ALT NEW=".."/> inside a LOCATION is another accepted
                          answer (used for split lines and fair ties).

31 file pairs in 7 languages (Java, Python, JavaScript, TypeScript, C, C++,
HTML). Two groups of pairs:

1. 26 pairs from real commits in public open-source projects (google/gson,
   apache/commons-lang, junit-team/junit4, psf/requests, pallets/flask,
   expressjs/express, DaveGamble/cJSON). SOURCES.txt gives the project,
   commit and path of each one. Their 451 answers were written by hand from
   the diffs; truth_notes.txt has every answer plus a short note on what
   changed in each file, and scripts/build_xml.py turns it into the XML.

2. 5 pairs added by Drew VanKesteren (NcursesSnake.cpp, Portfolio.html,
   SnakeGame.py, TicTacToe.java, TodoApp.tsx). Each has 10 answers. TodoApp.xml
   was written by hand as its own file; the other four are in truth_notes.txt.

Answers follow the same rules everywhere: an edited line maps to where it is
now, a line that is really gone gets -1, a split line gets its first piece
(other pieces as ALT), merged lines all point at the one new line, and lines
with no clear answer are left out instead of guessed.

Kinds of change in here: additions, deletions, edits, moved lines and moved
functions, renamed variables and methods, extract/inline method, if/else <->
switch, lines split and merged, reordered statements, and copied code that
has to be told apart.
