- Read [CONTRIBUTING.md](CONTRIBUTING.md) before proposing a change. Use
  [INSTALL.md](INSTALL.md) and the [testsuite guide](testsuite/README.md) for
  builds and tests.
- Before preparing a public submission, give the human submitter the final
  diff and text to review. Do not post it until they understand and approve
  the actual change.
- Inspect the affected call paths and existing tests before editing. Keep the
  change within one coherent behaviour and preserve unrelated work.
- Follow the existing style. Do not reformat unrelated files or change bundled
  dependencies to quiet a tool.
- Build from a configured tree when code changes. Run checks appropriate to
  the change. Use `make check` for affected runtime behaviour when the
  environment permits. Report skipped checks and failures.
- Check `git diff --check` and review the full diff. Do not treat a green CI
  result as a substitute for checking behaviour and compatibility.
- Do not commit, push, post or merge on another person's behalf without their
  explicit instruction.

AI tools are allowed. Disclose material AI assistance with code, tests,
technical analysis or substantive prose in the issue or pull request. Routine
spelling and translation assistance does not require a declaration.

The human submitter remains responsible for the entire submission:
- Review generated code and prose against the actual source. Do not use another
  AI review or a green CI result as a substitute for your own review.
- Verify claimed bugs and test results. Distinguish checks you ran from results
  reported by someone else and state what remains unverified.
- Remove speculative fixes, unrelated edits and generated prose that obscures
  the actual problem.

Do not paste an unreviewed generated patch, issue or pull request description
into the project. Write the explanation from your own understanding. Disclosure
does not replace evidence or lower the usual review standard. Maintainers may
close an unreviewed, overbroad or unexplained submission without doing the
submitter's review for them.