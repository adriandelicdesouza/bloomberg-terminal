# Security Policy

## Supported versions

This project is under active development and has no tagged releases yet. Security fixes are made on the `main`
branch only.

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it privately through GitHub's security advisories:
<https://github.com/adriandelicdesouza/bloomberg-terminal/security/advisories/new>

Include, where you can:

* a description of the problem and its impact
* the steps or code needed to reproduce it
* the commit or version you tested

You can expect an acknowledgement within a few days. Reports are handled privately until a fix is ready. Credit is
given on request.

## Scope notes

* The terminal can listen on all interfaces (`TERMINAL_HOST=0.0.0.0`) and has a write-protection model described in the
  README under "Security and network". Reports about bypassing that model are in scope.
* Secrets (API keys, the write token, the SEC contact string) must never be committed. If you find one in the history,
  report it through the advisory form above so it can be rotated.
