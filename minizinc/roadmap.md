# MiniZinc backend: roadmap by branch

Goal: let the framework generate, run and score MiniZinc models next to PyCSP3, using the same IndusCP problems,
instances and expected values. PyCSP3 stays the default and every branch must leave it unchanged. Statuses: Not started,
Pending (implemented, awaiting review/merge), In progress, Done. Background and risk details:
`minizinc_gecode_integration_plan.txt`.

## Constraints that shape the plan

- **Scoring is exact match** of one integer to `N.out` (all 478 expected values are integers). The same rule applies to
  both backends.
- **Data is the hard part.** Statements and instances follow the PyCSP3 `data` convention. MiniZinc needs a JSON object
  with rectangular arrays and no `null`; about 35 problems (142 files) violate this.
- **The knowledge base is PyCSP3 only**, so retrieval examples need a MiniZinc corpus first.
- **Solver choice affects results.** Gecode ships with MiniZinc but may time out where ACE or CP-SAT would not.
- MiniZinc flags below are from memory and must be checked on the installed version.

## Branch 1 (this branch): generation only

- **Status:** Pending
- **Scope:** `--minizinc` with any `--method`; MiniZinc system prompt; statements read from `data_minizinc/`; no
  examples.
- **Output:** `tmp/<problem>_<pid>_<ms>/user_code.mzn`. No solving, no scoring.
- **Files:** `config.py`, `utils.py` (`extract_minizinc_code`), `run_minizinc.py`, `run_csp.py`.
- **Done when:** one `.mzn` file per selected problem; default path unchanged.

## Branch 2: toolchain and runner

- **Status:** Pending (done for SendMore: the reference `SendMore.mzn` scores 4/4 through the framework with a mocked
  LLM; RCPSP_MAX and the objective path not tested yet)
- Install MiniZinc; hand-write RCPSP_MAX and check objectives 9, 11, 13, 19 on instances 1 to 4.
- Save real output for: optimal, time limit with and without a solution, compile error, unsatisfiable.
- Runner: `minizinc --solver gecode --output-objective --time-limit <ms> user_code.mzn data.json`; extract the
  objective; compare with `N.out`.
- Python-side timeout = MiniZinc limit plus a grace period so the best solution can print.
- **Done when:** the hand-written model scores 4/4 through the framework.

## Branch 3: data interface

- **Status:** Not started
- Per-instance check: top-level list, ragged arrays, `null`, floats, strings.
- Coverage report: supported vs unsupported problems; run only supported ones and record the rest.
- Prompt gets an auto-built data block (key, type, dimensions) from the first instance; the PyCSP3 `data` snippet is
  removed from the statement.
- **Done when:** report committed and prompts carry the data block.

## Branch 4: repair loop

- **Status:** Not started
- Decide the scoring policy first: timeout with a feasible but unproven solution, unsat, compile error.
- Use `FIX_MINIZINC_CODE_SYSTEM_MESSAGE`; feed compiler and solver messages back; keep the same revision limits.
- Note: the repair prompt includes the expected output, so results measure repair, not a blind test.

## Branch 5: backend abstraction

- **Status:** Not started
- `backends.py` holds prompts, extractor, command, cost regex and file name; `run_code.py` and `run_csp.py` ask it
  instead of hard-coding PyCSP3.
- Add `backend` and `solver` to summary and file names.
- **Done when:** a regression run with the default backend gives identical results and fields.

## Branch 6: MiniZinc examples for CARM

- **Status:** In progress. `RAG`, `CARM` and `TOT` already retrieve from the MiniZinc entries of
  `data_minizinc/knowledge_base.json` (5 so far: SendMore, Alpha, AnotherMagicSquare, MagicHexagon, CryptoPuzzle),
  with the same-name exclusion and prompt format used for PyCSP3. Their `problem` texts are still PyCSP3 descriptions.
- Build a corpus: translate and validate the 149 knowledge-base entries (keep only those that compile and solve), or use
  challenge sources with licences checked; keep the `constraints` tags.
- Switch CARM from no examples to tag-based retrieval; add the MiniZinc tag-classification and fallback prompts.

## Branch 7: evaluation

- **Status:** Not started
- Same problems, model and retries for both backends; several runs per setting.
- Report solved counts, repair calls, time and data coverage.

## Open decisions

- Gecode vs CP-SAT for scoring, or both.
- How to treat expected values no solver reproduces (reference error vs model error).
- Whether COT and TOT come before or after Branch 6.
