# One real run, 2026-12-27: red to green on tabulate with a real model call

This is the first run that ended green on a repo that is not the fixture. It used the real brain, not the stub, and it made one model call.

## The case

Made with blamebench's own injector (`blamebench.inject` + `blamebench.mutate`), one mutation at a time, keeping the mutation only when exactly one test that was green before goes red.

- repo: `astanin/python-tabulate`, commit `268615a5c27dc40e5c22454c07b44d5c50410da0` (2026-03-11)
- kind: `swap_operator`, change type `change_operator`
- function: `tabulate/__init__.py::_pipe_line_with_colons`
- line 152, before: `        colaligns = [""] * len(colwidths)`
- line 152, after: `        colaligns = [""] // len(colwidths)`
- failing test: `test/test_regression.py::test_empty_pipe_table_with_columns`
- suite with the bug: 1 failed, 381 passed, 1 skipped
- suite before the bug: 382 passed, 1 skipped

The bug is a `TypeError` at the mutated line, so the innermost traceback frame is the broken function itself. The candidate list came from the traceback frames: `_pipe_line_with_colons` first, then `_build_line`, `_append_line`, `_format_table`.

## The command

    GEMINI_API_KEY=... py -m blamegate.cli run --repo <red repo> --brain http --model gemini-3.5-flash-lite

The approval prompt was answered `y`. Nothing was pre-approved and `--yes` was not used.

## What the brain returned

    {
      "cause_category": "swap_operator",
      "suspect_function": "tabulate/__init__.py::_pipe_line_with_colons",
      "evidence_line": "tabulate/__init__.py:152:colaligns = [\"\"] // len(colwidths)",
      "change_type": "change_operator",
      "confidence": 0.95
    }

All five fields are right: the function, the line number, the exact source text, the cause and the repair family. The answer passed `contract/v1.json` validation on the first try.

## What the agent did with it

1. One candidate edit was built from `change_operator`: `//` to `*`.
2. The candidate was applied inside a throwaway copy and passed both the failing test and the whole suite. First candidate tried, first one green.
3. The gate printed the diagnosis, the diff and the sandbox result, then asked. The answer was `y`.
4. The one line was written to the working tree, and the whole suite ran again: 382 passed, 0 failed. Nothing was reverted.
5. Run record: `docs/run_records/2026-12-27T02-51-16Z-23b5336.json`.

Wall time for the whole run: 6.85 seconds, one model call.

## The same run again, from the script

`python scripts/make_demo_case.py /tmp/blamegate-demo-test` builds a fresh red clone from GitHub at the pinned commit, then the same command without `--model` (so the new default) gave the same five fields, confidence 1.0, one candidate, one model call, and the same green result in 9.34 seconds. Record: `docs/run_records/2026-12-27T02-52-22Z-eecb6f3.json`. Two real model calls in total, both green.

## The model route

`gemini-3.5-flash-lite` on the free tier, through the stored key and the OpenAI-compatible endpoint. This is the model she confirmed as free-tier on 2026-11-14 (15 requests a minute, 500 a day).

`gemini-3.8-flash`, the previous default, did not answer within 45 seconds on the same key (two attempts, no response), so it is not a usable default here. The default in `blamegate/brain.py` is now `gemini-3.5-flash-lite`.

The LoRA adapter from blamebench Phase 5 was not served in this environment, so this run used the base free-tier model. The number here says nothing about the adapter.

## What this shows and what it does not

Shows: the loop works end to end on a real third-party repo, with a real model call, contract validation, a candidate edit found by running tests, an approval gate that waited for a human answer, and a red-to-green result recorded in a run record.

Does not show: a rate. One case, and the easiest family of case for this agent: an operator swap where the first generated candidate is the fix. blamebench Phase 4 tried four boltons cases and none went green; this is the first green, not a change in that picture.

## Two limits found while setting this up

- **Repos whose own tests open sockets cannot pass the sandbox.** The sandbox adds a `conftest.py` that makes `socket.socket` raise. boltons' `tests/test_socketutils.py` opens real sockets, so 14 of its tests fail inside every sandbox copy and no candidate can ever look green there. That is why this run used tabulate, which touches no sockets. Fixing it means scoping the blocker to the code under test instead of the whole suite.
- **The mutation is synthetic.** It is a blamebench injected bug in real code, not a fix reverted from history. Phase 6 covers that.

## Not verified on her laptop

Everything above ran on Linux with Python 3.10 in the agent's own copy of the repos. Her laptop is Windows and runs `py`. The commands are written for that, but no run has happened there. Her local `C:\Users\dell\Blamebench` copy is untouched, and the red repo here was a scratch clone, never her checkout.
