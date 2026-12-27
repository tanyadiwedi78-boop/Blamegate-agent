# blamegate

Takes one red build, asks a model to name the cause, turns that answer into candidate one-line edits, tests them, and waits for a yes before it writes anything.

Attribution first, repair second. The number that matters lives in blamebench.

No install step: every command runs from the repo root.

## Commands

    py -m blamegate.cli run --repo samples/mini_repo --brain stub --stub samples/diagnosis.json --yes

Drop `--yes` to get the real approval prompt.

With `--brain http` the brain talks to any OpenAI-compatible endpoint. It defaults to Gemini's free tier: base URL `https://generativelanguage.googleapis.com/v1beta/openai`, model `gemini-3.5-flash-lite`, key in `GEMINI_API_KEY`. Put the key in a `.env` file next to `pyproject.toml` (copy `.env.example`) or export it; the shell wins over the file. `--base-url` and `--model` override the defaults. `gemini-3.5-flash-lite` is the model that answered on the free-tier key in the run below; `gemini-3.8-flash` did not answer within 45 seconds on the same key.

Run the tests with:

    py -m pytest -q

## The loop

1. Refuse a dirty working tree unless you pass `--allow-dirty`.
2. Run the suite in a throwaway copy and take the first failing test.
3. Retrieve up to five candidate functions from the traceback frames.
4. Ask the brain. One prompt, two adapters.
5. Validate the answer against contract/v1.json: keys, values, the function exists, the evidence line matches the file.
6. Build candidate edits from `change_type`, in a fixed order, capped at 20.
7. Try each candidate inside the sandbox: apply there, run the failing test, then the whole suite.
8. Show the diagnosis, the diff and the result, then ask for a y.
9. On y, write the one line and run the whole suite again. Put it back if anything that passed now fails.
10. Write one run record under runs/.

## What the sandbox does and does not protect

It is a working-tree guard, not isolation.

It copies the repo to a temp directory with exclusions for `.env`, `.git`, `.ssh`, `.aws`, `.netrc`, `*.pem`, `*.key` and `.venv`, strips any inherited variable whose name holds KEY, TOKEN, SECRET, PASSWORD or CREDENTIAL, points the proxy variables at a closed port, adds a conftest that makes `socket.socket` raise, runs one command with a timeout, and deletes the copy in a finally block.

That protects your working tree and your keys. It does not remove the network from the process, it does not restrict the filesystem, and a test that starts its own subprocess, or a compiled library that opens its own socket, walks straight past the conftest.

So: your own repos and synthetic fixtures only. Not an unfamiliar repository, not a third-party pull request, not patch code a model wrote, and never near a real credential. The run record says `"isolation": "none"` for exactly this reason.

## Measured numbers

One run on a real repo, 2026-12-27: a planted one-line operator bug in `tabulate` (`astanin/python-tabulate`, commit `268615a`), one failing test out of 382, model `gemini-3.5-flash-lite` on the free tier. The brain named `tabulate/__init__.py::_pipe_line_with_colons` with the exact evidence line, the first candidate edit was the fix, the gate asked, and after the yes the suite went from 1 failed / 381 passed to 0 failed / 382 passed. One real model call, no stub, 6.85 s of wall time for the whole run.

That is one case, not a rate. The case, the commands and the record: `docs/real_run.md` and `docs/run_records/2026-12-27T02-51-16Z-23b5336.json`. To make the same red repo yourself:

    python scripts/make_demo_case.py /tmp/blamegate-demo

Then run the loop on it:

    py -m blamegate.cli run --repo /tmp/blamegate-demo/red-tabulate --brain http

The sample run on `samples/mini_repo` with the stub brain still exists and proves the wiring; it is a fixture, not a result.

## Limitations

- One file, one line, one function per run.
- The candidate search only knows the five change types in the contract.
- No web interface. It is a terminal loop on purpose.
- The stub brain stays for tests. The http brain is wired to a real free-tier Gemini model.
