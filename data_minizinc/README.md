# Data Layout

## `induscp/`

- `statements.json`: latest problem statements and metadata
- `problem_list.txt`: released problem list
- `cost_data/<problem_name>/`: problem-specific code, inputs and optional outputs

## `knowledge_base.json`

- retrieval knowledge base used by `RAG` and `CARM` and `TOT`
- source file for open-source release: `data/csp_train_data4.json`
- current size: 149 entries; 5 have MiniZinc code (table below), the rest still have PyCSP3 code

## MiniZinc models and their source in `knowledge_base.json`

| Problem            | Source                                                                                                                     | Checked with Gecode           |
|--------------------|----------------------------------------------------------------------------------------------------------------------------|-------------------------------|
| SendMore           | AI-written (Claude Opus 5.5)                                                                                               | 4/4 instances match `N.out`   |
| Alpha              | Hakan Kjellerstrand, MIT licence: https://github.com/hakank/hakank/blob/master/minizinc/crypto.mzn                         | Known solution (a=5, b=13, …) |
| AnotherMagicSquare | Hakan Kjellerstrand, MIT licence: https://github.com/hakank/hakank/blob/master/minizinc/another_kind_of_magic_square.mzn   | n=3 solved (8 solutions)      |
| MagicHexagon       | AI-written (Claude Opus 5.5), translated from the PyCSP3 entry; no MiniZinc version in Hakan's repository                  | n=3/s=1 and n=4/s=3 solved    |
| CryptoPuzzle       | AI-written (Claude Opus 5.5), translated from the PyCSP3 entry; Hakan's models only solve the fixed SEND+MORE=MONEY puzzle | SEND+MORE, CROSS+ROADS, NO+NO |

Notes:

- Hakan's models are copied unchanged.
- `CryptoPuzzle` takes each word as alphabet positions (`a = 1`, ...) and `SendMore` as letter ids `1..L`, not as
  strings. MiniZinc has almost no string operations (no character indexing, no char codes), and LLMs given string
  data invented functions such as `explode` and an `include "string.mzn"` that does not exist.
- Only the `code` field was converted to MiniZinc; the `problem` texts are still the original PyCSP3 descriptions
  (Python data snippets, PyCSP3 input formats).

## Notes

- The released dataset keeps the latest statements and associated test data.
- Temporary solver artifacts have been removed.
- `user_code.mzn` files generated during experiments have been removed from the release package.
- The bundled knowledge base is intended for retrieval, not as part of the `IndusCP` evaluation set.
- See `docs/knowledge_base_license_review.md` for source and license risk notes.
