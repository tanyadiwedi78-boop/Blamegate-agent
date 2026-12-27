# blamegate

Takes one red build, asks a model to name the cause, turns that answer into candidate one-line edits, tests them, and waits for a yes before it writes anything.

Attribution first, repair second. The number that matters lives in blamebench.

No install step: every command runs from the repo root.

## Commands

    py -m blamegate.cli run --repo samples/mini_repo --brain stub --stub samples/diagnosis.json --yes

Drop `--yes` to get the real approval prompt.

With `--brain http` the brain talks to any OpenAI-compatible endpoint. It defaults to Gemini, whose Flash models are free of charge on the free tier: base URL `https://generativelanguage.googleapis.com/v1beta/openai`, model `gemini-3.8-flash`, key in `GEMINI_API_KEY`. Put the key in a `.env` file next to `pyproject.toml` (copy `.env.example`) or export it; the shell wins over the file. `--base-url` and `--model` override the defaults.

## Reviewing a change

The second command takes a change instead of a red repo: a pull request, or a diff between two refs, or the working tree. It runs the suite on that change, attributes every failing test it finds, and writes a markdown review with a file, a line, the quoted source line, the cause, the confidence, the patch as a diff, and what the suite did after the patch.

    py -m blamegate.cli review --repo <clone> --pr owner/repo#5 --dry-run
    py -m blamegate.cli review --repo <clone> --base main --head feature/thing --dry-run
    py -m blamegate.cli review --repo <clone> --diff --dry-run

`--dry-run` writes the review and applies nothing. Without it the gate is asked about the first verified finding, and a yes writes that patch into the throwaway copy the review runs in, never into the repo you pointed at. The report goes to `docs/reviews/` and the record to `runs/` unless `--out` and `--runs-dir` say otherwise.

The GitHub route reads the pull request and its file list through two GET calls and fetches the head commit; it needs `GITHUB_TOKEN` and no write access. The token comes from the shell or from `.env`, the shell first.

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

It copies the repo to a temp directory with exclusions for `.env`, `.git`, `.ssh`, `.aws`, `.netrc`, `*.pem`, `*.key` and `.venv`, strips any inherited variable whose name holds KEY, TOKEN, SECRET, PASSWORD or CREDENTIAL, points the proxy variables at a closed port with the loopback exempt, adds a conftest that raises on any connection that leaves the machine, runs one command with a timeout, and deletes the copy in a finally block.

The loopback is deliberately open: a repo whose own tests start a server on `127.0.0.1` should not be failed by the sandbox. That was a real false failure on a real pull request, and `docs/real_run_review.md` records it.

That protects your working tree and your keys. It does not remove the network from the process, it does not restrict the filesystem, and a test that starts its own subprocess, or a compiled library that opens its own socket, walks straight past the conftest.

So: your own repos and synthetic fixtures only. Not an unfamiliar repository, not a third-party pull request, not patch code a model wrote, and never near a real credential. The run record says `"isolation": "none"` for exactly this reason.

## Measured numbers

Two runs on real code are recorded, both with the real brain and no paid call:

- `docs/real_run.md`: one planted operator bug in `astanin/python-tabulate`, red to green, one model call.
- `docs/real_run_review.md`: her own pull request in `Blame-bench` read by number, then the same head with one line broken and reviewed to a green patch, one model call.

Two runs is not a rate. The sample run in `samples/mini_repo` proves the wiring and nothing else.

## Limitations

- One file, one line, one function per run, and a review applies at most one patch.
- The candidate search only knows the five change types in the contract. A bug outside them is reported as "no candidate edit", not fixed.
- A finding needs a failing test. On a green pull request the review says so and stops; it does not read a diff for style or design.
- Python only, pytest only, and the failing test has to be named in pytest's own output.
- No web interface. It is a terminal loop on purpose.
- The stub brain is a fixture; the real route is `--brain http` with a free-tier key.
