# One real pull request in, one review out, 2026-12-27

Two runs on her own open pull request in `Blame-bench`, PR #5 (`feature/lfm2-gguf-rows` into `fix/phase5-cells`). The first reads the pull request as it is. The second is the same head with one line broken by blamebench's own mutation, so there is something to attribute and a real model call to make.

Nothing was pushed to her pull request. The red state lives in a scratch clone on a local branch, and her checkouts were not touched.

## Run 1: the pull request by number, with the token, nothing applied

    set GITHUB_TOKEN=<the stored token>
    py -m blamegate.cli review --repo <clone of Blame-bench> --pr tanyadiwedi78-boop/Blame-bench#5 --brain stub --dry-run --runs-dir docs/run_records

What it read, all of it through the API and the pull ref, with GET only:

- route `github-pr`, url `https://github.com/tanyadiwedi78-boop/Blame-bench/pull/5`
- base `fix/phase5-cells` at `faaf105`, head `feature/lfm2-gguf-rows` at `5d547e4`
- 3 files in the diff, 3 from the API file list: `blamebench/brain.py` (96 added, 1 removed), `phase5/kaggle_cell_lfm2_gguf.py` (826 added), `tests/test_local_stream.py` (83 added)
- 12 functions touched, the first four of them in `brain.py`: `openai_body`, `ask_http`, `stream_pieces`, `ask_local_stream`
- suite on the head: 71 passed, 0 failed

With a green suite there is no failing test, so the review produced no finding and said so in one line. That is the honest answer for this pull request: nothing is broken, so there is nothing to attribute. Report: `docs/reviews/2026-12-27-blamebench-pr5.md`. Record: `docs/run_records/2026-12-27T11-01-50Z-5d547e4.json`.

## Run 2: the same head with one line broken, one real model call

The case was made with blamebench's own mutation code (`blamebench.mutate.mutate_function`), the same step its injector uses per function, applied to a function this pull request adds. It is the only mutation of the ones tried there that broke exactly one test:

- repo: `tanyadiwedi78-boop/Blame-bench` at the pull request head `5d547e4`
- kind `wrong_constant`, change type `change_constant`
- function `blamebench/brain.py::openai_body`
- line 77, before `        "temperature": 0,`, after `        "temperature": 1,`
- failing test `tests/test_local_stream.py::test_the_body_carries_the_cap_and_the_stream_flag`
- suite with the bug: 1 failed, 70 passed. Suite on the unbroken head: 71 passed.
- the red commit sits on a local branch `demo/red-pr5` in a scratch clone at `/tmp/pr5-red`; it was never pushed

    set GEMINI_API_KEY=<the stored free-tier key>
    py -m blamegate.cli review --repo /tmp/pr5-red --base faaf105 --head demo/red-pr5 --brain http --model gemini-3.5-flash-lite --runs-dir docs/run_records --out docs/reviews/2026-12-27-blamebench-pr5-red.md

What it did:

1. Diffed `faaf105..demo/red-pr5`: 3 files, 12 functions touched, the same list as run 1.
2. Ran the suite in a throwaway copy of the change: 1 failed, 70 passed, and the failing test named above.
3. Retrieved candidates from the traceback, with the functions the diff touches first. `openai_body` was first.
4. One model call, `gemini-3.5-flash-lite` on the free tier. The answer: `wrong_constant`, `blamebench/brain.py::openai_body`, line 77, quote `"temperature": 1,`, `change_constant`, confidence 1.0. It passed contract validation on the first try, and the quoted line matched the file character for character.
5. Built the candidate edits from `change_constant`: two were tried before one was green (`2` then `0`).
6. The gate printed the diagnosis, the diff and the sandbox result, and asked. The answer was `y`. `--yes` was not used.
7. The line was written to the review copy, the whole suite ran again there: 71 passed, 0 failed.

Report: `docs/reviews/2026-12-27-blamebench-pr5-red.md`. Record: `docs/run_records/2026-12-27T11-01-56Z-aebdec1.json`. Wall time 15.8 seconds, one model call.

The review report is the deliverable, so it is worth seeing what one finding looks like:

    ### 1. blamebench/brain.py::openai_body

    - failing test: `tests/test_local_stream.py::test_the_body_carries_the_cap_and_the_stream_flag`
    - file and line: `blamebench/brain.py` line 77
    - the line, quoted from the source: `"temperature": 1,`
    - cause category: wrong_constant
    - change type: change_constant
    - confidence: 1.0
    - in the change under review: yes
    - verdict: the patch fixes the failing test and the suite is green: 71 passed, 0 failed

    --- a/blamebench/brain.py
    +++ b/blamebench/brain.py
    @@ -77 +77 @@
    -         "temperature": 1,
    +         "temperature": 0,

## The sandbox change this run forced

The first attempt at run 1 reported 2 failed tests on a pull request whose suite is green. Both were the sandbox's fault, not the pull request's: the blocker raised on every socket, so the local stand-in server in `tests/test_local_stream.py` could not start, and the proxy trap pointed `urllib` at a closed port even for `127.0.0.1`. `docs/real_run.md` already named this as the next fix.

It is fixed here. Connections to the loopback are allowed, everything off the machine is still blocked, and the proxy trap now exempts the loopback. Two tests cover it: `test_the_socket_blocker_stops_a_test_that_reaches_for_the_network` and `test_the_socket_blocker_allows_a_server_on_the_loopback`.

## The model route

`gemini-3.5-flash-lite` on the free tier through the stored key and the OpenAI-compatible endpoint, the same route as the tabulate run. Three real model calls were made in total while building this: one dry run on the red case at confidence 0.99, the recorded run at 1.0, and a third dry run while the report was being adjusted. No paid calls, no other provider.

## What this shows and what it does not

Shows: the GitHub route works with the stored token and needs no write access; the diff route works on two refs; the review identifies the files and functions a change touches; a failing test is attributed to a line that is quoted from the source, with a patch and the suite's own result after the patch; the gate is asked before anything is written; and the whole thing ran on a real pull request of hers with a real model call.

Does not show: a rate. One case, and the easiest family again, a constant swap where the second candidate was the fix. The mutation is synthetic, injected by blamebench, not a fix reverted from history. Her pull request's own suite is green, so the model call happened on a red state made from it, not on the pull request itself.

## Not verified

- Nothing ran on her laptop (Windows, `py`). Everything here ran on Linux with Python 3.10, in clones under the agent's own directories. `C:\Users\dell\Blamebench` and her Blamegate-agent checkout were not touched.
- The GitHub route was exercised against a public repository. A private one needs the token to carry read access to it, which was not tested.
- `gemini-3.8-flash`, the default model on `main`, still does not answer on this key inside 45 seconds, which is why `--model gemini-3.5-flash-lite` is passed explicitly. PR #1 changes the default; this branch does not, to keep the two from conflicting.
