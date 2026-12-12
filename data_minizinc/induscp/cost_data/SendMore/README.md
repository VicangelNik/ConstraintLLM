# Problem SendMore

Cryptarithmetic puzzle `word1 + word2 = word3`: distinct letters take distinct digits, leading letters are non-zero.
Added as a small custom problem (not part of the original IndusCP release).

## Data

Each `N.dzn` (MiniZinc data format, `%` starts a comment) holds one puzzle, with the words as lists of letter ids
(MiniZinc cannot index the characters of a string):

- `L`: number of distinct letters
- `w1`, `w2`, `w3`: the three words as letter ids, most significant letter first; each distinct letter has an id in
  `1..L`, numbered in order of first appearance (SEND + MORE = MONEY: S=1, E=2, N=3, D=4, M=5, O=6, R=7, Y=8)

The comments at the top of each file give the puzzle and its letter-id mapping.

| File | Puzzle                 | Answer |
|------|------------------------|--------|
| 0    | SEND + MORE = MONEY    | 10652  |
| 1    | TO + GO = OUT          | 102    |
| 2    | BASE + BALL = GAMES    | 14938  |
| 3    | CROSS + ROADS = DANGER | 158746 |

## Output

Satisfaction problem, so the expected output (`N.out`) is the numeric value of word3, printed as `my answer is <value>`
(read by `extract_cost` in `run_code.py`).

## Execution

minizinc --solver gecode SendMore.mzn 0.dzn

## Model

constraints: AllDifferent, Sum
