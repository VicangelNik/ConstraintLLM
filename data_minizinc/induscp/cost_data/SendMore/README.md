# Problem SendMore

Cryptarithmetic puzzle `word1 + word2 = word3`: distinct letters take distinct digits, leading letters are non-zero.
Added as a small custom problem (not part of the original IndusCP release).

## Statement

The exact `SendMore` problem statement given to the LLM, from `data_minizinc/induscp/statements.json`
(../../statements.json from this file):

**Problem Description:**
This is a cryptarithmetic (alphametic) puzzle. Each distinct letter in three given words stands for a distinct decimal
digit (0-9). Replacing the letters by their digits must make the addition word1 + word2 = word3 hold as an ordinary
arithmetic equation. The first letter of each word cannot be 0.

**Input Format:**
A MiniZinc data file (.dzn) with these parameters (the words are given as lists of integer letter ids, not strings):

- `L`: int, the number of distinct letters in the puzzle.
- `w1`, `w2`, `w3`: arrays of int, word1, word2, word3 written as letter ids, most significant (leftmost) letter first.
  Each distinct letter has an id in 1..L (numbered in order of first appearance); the same letter always has the same
  id.
  The puzzle is word1 + word2 = word3. Each puzzle has exactly one solution.
  Example (SEND + MORE = MONEY, with S=1, E=2, N=3, D=4, M=5, O=6, R=7, Y=8):

```
L = 8;
w1 = [1, 2, 3, 4];
w2 = [5, 6, 7, 2];
w3 = [5, 6, 3, 2, 8];
```

**Output Format:**
The program must solve the model and then print the numeric value of word3 under the solution, on a line of the form
`my answer is <value>` (for example, if word3 evaluates to 1234 the line is `my answer is 1234`). Print only digits
after `my answer is`, with no trailing period or other text on that line.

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
