# Five ways an agent fails, and what this repo does about each

This page answers a checklist she sent on 2026-12-27, one section per failure mode. Every section says what the code does and names the test that proves it. Where the honest answer is "this part is a fixed workflow and the model only chooses one thing", it says that.

Run the tests with `py -m pytest -q`. All 71 pass on this branch.

## PLAN: goal drift, bad context, false completion

**The goal cannot drift, because the model is not asked for one.** The pipeline is fixed: run the suite, take the failing test, retrieve candidate functions, ask one question, validate, build candidate edits, try them, gate, apply, record. The model's entire output is five contract fields about one failing test (`contract/v1.json`). It never chooses the next step, never sees a tool, and never decides that the job is done.

**False completion is the suite's answer, not the model's.** In the `run` path the outcome string is set from the suite's exit code after the patch is written, and a red suite reverts the line (`blamegate/cli.py`, `run_steps`). In the review path a finding is `verified` only when the patch's own full-suite run came back green, and anything else is printed as "the suite stayed red ... not presented as a fix" (`blamegate/review.py`, `verified_by_suite` and `finding_verdict`).

Tests: `tests/test_review.py::test_a_patch_is_only_called_a_fix_when_the_suite_passes`, `tests/test_review.py::test_a_patch_that_leaves_the_suite_red_is_not_presented_as_a_fix`, `tests/test_gate.py::test_a_brain_that_raises_still_writes_a_record`.

**Bad context is bounded, not trimmed by luck.** The prompt is rebuilt from scratch for every failing test, never appended to, and it is capped three ways: `MAX_PROMPT_CHARS` for the whole prompt, `MAX_CANDIDATE_SOURCE_LINES` per candidate function, `MAX_TRACEBACK_LINES` for the traceback tail.

Tests: `tests/test_prompt.py::test_the_prompt_stays_under_the_character_cap`, `tests/test_prompt.py::test_a_long_function_is_cut_at_the_line_cap`, `tests/test_prompt.py::test_the_traceback_keeps_its_innermost_lines`, `tests/test_review.py::test_the_prompt_is_rebuilt_for_each_finding`.

## ACT: invented calls, wrong tool, unhandled errors

**An unknown name is refused before anything is attempted.** There are two input routes, `git-diff` and `github-pr`. A third name raises with both real routes in the message instead of falling through to a guess. An unknown `change_type` from the model produces no candidate edit and stops the step, which is the same guard at the other end of the pipeline.

Tests: `tests/test_change.py::test_an_unknown_route_is_rejected`, `tests/test_patch.py::test_a_change_type_with_no_line_to_edit_gives_nothing`.

**A path that is not there fails loudly.** The repo the review is pointed at is checked before anything is copied, and a missing path raises with that exact path in the message. A diff that names a file the tree does not have is skipped for function lookup rather than invented.

Test: `tests/test_change.py::test_a_repo_path_that_is_not_there_fails_loudly`.

**The GitHub route is read-only by construction.** It sends GET to two endpoints (`/pulls/{n}` and `/pulls/{n}/files`) and nothing else; there is no code path that sends a write method. It needs `GITHUB_TOKEN` and refuses to run without one.

Tests: `tests/test_change.py::test_the_github_route_only_ever_sends_get`, `tests/test_change.py::test_the_pull_request_route_needs_a_token`.

**A tool error becomes an observation, not the end of the run.** In the review, every step for one failing test sits inside one `try`, and a failure is recorded on that finding (`error`, status `stopped: ...`) while the next failing test is still reviewed. In the `run` path, `run_agent` catches `RuntimeError`, `ValueError` and `OSError`, sets the outcome to `stopped: ...`, and still writes the run record.

Tests: `tests/test_review.py::test_a_tool_error_becomes_an_observation_and_the_review_goes_on`, `tests/test_gate.py::test_a_brain_that_raises_still_writes_a_record`.

## MEMORY: context overflow, cascading errors

**Nothing accumulates.** Each prompt is built from one test, one traceback and at most five candidate functions (`MAX_CANDIDATE_FUNCTIONS`), and the review does not carry one finding's text into the next prompt. The caps above are the bound; the test builds a 25,000-line candidate list and asserts the prompt still fits.

Tests: `tests/test_prompt.py::test_the_prompt_stays_under_the_character_cap`, `tests/test_review.py::test_the_prompt_is_rebuilt_for_each_finding`.

**Cascading errors are contained to one finding.** One failing test's failed brain call cannot change the answer for another test, and one bad answer cannot kill the review; see the ACT section's error test.

**State that outlives a run is one JSON record per run, never overwritten** (`blamegate/record.py`), and the review record is written even when the suite was green and nothing was found.

Test: `tests/test_review.py::test_the_record_is_written_even_when_nothing_is_found`.

## CONTROL: loops, misalignment, no verification

**There is a step cap.** The `run` path already had `MAX_CANDIDATES` and `MAX_SEARCH_SECONDS`. The review adds `MAX_FINDINGS` (how many failing tests it will look at) and `MAX_REVIEW_STEPS` (brain calls plus candidate tries), and says in the report when it stopped early.

Tests: `tests/test_review.py::test_the_review_stops_at_the_finding_cap`, `tests/test_patch.py::test_candidates_are_capped`.

**A repeated action stops instead of repeating.** Candidate edits were already deduplicated inside one test (`blamegate/patch.py`, `seen`). The review adds a detector across findings: before the candidate search, the first candidate is compared with every patch already reported, and a repeat is recorded as "repeat of finding N, not patched again" with no further sandbox run.

Test: `tests/test_review.py::test_a_repeated_patch_is_recorded_once_and_not_tried_again`.

**Nothing is claimed without verification, and nothing is written without a yes.** The gate is asked before the patch is written, the default answer is no, and a refused patch leaves the tree byte for byte the same. A dry run never applies anything at all.

Tests: `tests/test_gate.py::test_the_gate_says_no_by_default`, `tests/test_review.py::test_the_gate_is_asked_before_the_patch_is_written`, `tests/test_review.py::test_a_refused_patch_is_not_written`, `tests/test_review.py::test_nothing_is_applied_without_the_gate`.

**No finding without a quote from the code.** A finding carries the exact source line, re-read from the file and compared character for character after the answer passed contract validation. If the quote does not match, the finding is refused.

Tests: `tests/test_review.py::test_no_finding_without_a_quote_from_the_code`, `tests/test_validate.py::test_evidence_text_that_does_not_match_the_file_is_reported`.

**The suite runs in a throwaway copy.** The repo named on the command line is never written to; the review works in a copy and the sandbox copies again for every run. Outbound connections are blocked, and a repo's own server on the loopback is allowed so its tests are not failed by the sandbox itself.

Tests: `tests/test_change.py::test_the_diff_route_never_writes_to_the_repo_it_was_given`, `tests/test_sandbox.py::test_a_run_leaves_the_working_tree_untouched`, `tests/test_sandbox.py::test_the_socket_blocker_stops_a_test_that_reaches_for_the_network`, `tests/test_sandbox.py::test_the_socket_blocker_allows_a_server_on_the_loopback`, `tests/test_sandbox.py::test_only_sandbox_and_gitio_call_subprocess`.

## DESIGN: an agent where a workflow would do

**This is a workflow, and the page should say so.** There is no free-roaming loop and no tool-calling model. The model answers one question about one failing test; Python does everything else in a fixed order. What is genuinely agent-like is small and bounded: the candidate search tries edits until one is green, and the review repeats that for at most `MAX_FINDINGS` tests.

**Where a workflow would do better, it is a workflow.** Retrieval is a traceback walk and an AST scan, not a model choice. Validation is a contract check, not a second model call. The patch is built from a fixed table of five change types, not written by the model. That is deliberate: the model is the weakest link in the chain, so it gets the smallest job that still needs judgement.

**What this costs.** The agent only repairs what one of five change types can express, one line at a time. A bug outside that table is reported as "no candidate edit" rather than fixed, which is the honest failure. `docs/real_run.md` and `docs/real_run_review.md` record what it has actually done, and nothing on this page claims more than that.
