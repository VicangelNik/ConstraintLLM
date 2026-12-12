# Problem SendMore

Cryptarithmetic puzzle `word1 + word2 = word3`: distinct letters take distinct digits, leading letters are non-zero.
Added as a small custom problem (not part of the original IndusCP release).

## Statement

The exact `SendMore` problem statement given to the LLM, from `data/induscp/statements.json` (../../statements.json from
this file):

**Problem Description:**
This is a cryptarithmetic (alphametic) puzzle. Each distinct letter in three given words stands for a distinct decimal
digit (0-9). Replacing the letters by their digits must make the addition word1 + word2 = word3 hold as an ordinary
arithmetic equation. The first letter of each word cannot be 0.

**Input Format:**
A JSON object with one field `words`: a list of three lowercase strings [word1, word2, word3]. The puzzle is word1 +
word2 = word3. Each puzzle has exactly one solution.

**Output Format:**
The program must solve the model and then print the numeric value of word3 under the solution, on a line of the form
`my answer is <value>` (for example, if word3 evaluates to 1234 the line is `my answer is 1234`). Print only digits
after `my answer is`, with no trailing period or other text on that line.

## Data

`{"words": [word1, word2, word3]}` (0: SEND+MORE=MONEY, 1: TO+GO=OUT, 2: BASE+BALL=GAMES, 3: CROSS+ROADS=DANGER)

## Output

Satisfaction problem, so the expected output (`N.out`) is the numeric value of word3, printed as `my answer is <value>`
(read by `extract_cost` in `run_code.py`).

## Execution

python SendMore.py -data=0.json -solve

## Model

constraints: AllDifferent, Sum
