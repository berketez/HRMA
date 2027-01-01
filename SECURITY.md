# Security Policy

## Reporting a vulnerability

Send the report to **btezgocen97@gmail.com** with `HRMA security` in the
subject line. Please include:

- the HRMA version (Help → About),
- your operating system and how you installed HRMA,
- the smallest input, file or request that reproduces the problem,
- what you observed and what you expected.

Do **not** open a public GitHub issue for an unfixed vulnerability, and do not
attach real credentials, private keys, or proprietary motor data to the report.

### What to expect

| Stage | Target |
|---|---|
| Acknowledgement that the report arrived | 5 working days |
| First assessment (reproduced / not reproduced / need more input) | 15 days |
| Fix or documented mitigation for a confirmed issue | 90 days |
| Public disclosure | after the fix ships, or 90 days after the report — whichever comes first, coordinated with the reporter |

This is a single-maintainer project, not a company with an on-call rota. The
timelines above are the honest targets; if one is going to be missed you will
be told, rather than left waiting.

## Supported versions

Only the **latest published release** receives security fixes. HRMA ships as a
self-updating desktop application, so the
supported path for any security fix is "update to the newest release".

| Version | Supported |
|---|---|
| Latest release (3.x line) | Yes |
| Any older release | No — update instead |

