# Security Policy

## Supported Versions

Security fixes are applied to the latest release on the `main` branch.

| Version | Supported |
| --- | --- |
| Latest release (`main`) | Yes |
| Older releases | No |

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues, discussions, or pull requests.**

Instead, please report them privately using GitHub's Private Vulnerability Reporting:

- Go to the repository's **Security** tab and click **Report a vulnerability**, or open a draft advisory directly at:
  `https://github.com/francoisharmse/calweave/security/advisories/new`

If you cannot use GitHub Security Advisories, contact the maintainer (`@francoisharmse`) privately via `16885791+francoisharmse@users.noreply.github.com` with `[SECURITY] CalWeave` in the subject line.

### What to include

To help reproduce and resolve the issue quickly, please include:

- A clear description of the vulnerability and its potential impact
- Steps to reproduce or a minimal proof of concept
- The CalWeave version, macOS version, and Python/install method (Homebrew vs. source checkout)
- Any suggested fix or mitigation, if you have one

### What to expect

- Acknowledgment of your report within a few business days
- Coordination on a fix and disclosure timeline before any public details are published
- Credit in the release notes / advisory if you would like attribution

## Security Design Scope

CalWeave is designed to run locally on your Mac:

- The local dashboard server binds only to `127.0.0.1`, validates the `Host` header against DNS rebinding, and requires a per-user secret token (`X-Agenda-Token`) on `/api/*` requests.
- Only appointment time windows, busy/tentative status, and calendar labels are stored locally (`~/Library/Application Support/CalendarAgenda/`).
- macOS **Calendars** and **Accessibility** permissions are requested strictly for read-only access.

Reports covering token bypasses, DNS rebinding, path traversal, unintended data exposure, code execution, or privilege/permission abuse in the app, server, launcher, or installer scripts are especially appreciated.
