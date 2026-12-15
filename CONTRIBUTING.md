# Contributing to rsync

Rsync accepts focused fixes, tests and documentation improvements. Check the
existing issues and discussions before starting. Discuss a new option or a
change to established behaviour before writing a large patch. Report suspected
vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## Pull requests

- Base the change on current master unless it targets an agreed maintenance
  branch. Keep one coherent change per pull request. Do not mix in unrelated
  refactoring, formatting or dependency updates.
- Explain the problem and the behaviour changed. For a bug, provide a
  reproducer or a clear account of the conditions that trigger it. Explain
  non-obvious compatibility and failure behaviour.
- Add a regression test when practical. A useful test fails on the old
  behaviour for the reported reason and passes with the correction. Run the
  relevant checks described in the [testsuite guide](testsuite/README.md).
  State any important checks you could not run and any failures that remain.
- Before opening a pull request, the human submitter must read the complete
  diff and understand the affected code. Be able to explain every material
  change, its failure cases and how it was tested. If you cannot, do not
  submit it. Reduce the patch until you can.
- Preserve existing protocol, platform and command-line behaviour outside the
  proposed change.
- Keep the description readable and proportionate to the change. A large patch
  needs a reason to be large, not a longer account of every line.

## AI-assisted submissions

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

## Licence and attribution

Contributions must be compatible with the terms in [COPYING](COPYING). Keep
existing copyright and licence notices intact unless the change specifically
requires updating them.
