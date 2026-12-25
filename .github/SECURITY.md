# Security policy

## Reporting a vulnerability

Report a vulnerability privately, not in a public issue or discussion: open the repository's **Security** tab and choose **Report a vulnerability**, or go straight to [the form](https://github.com/giovabal/pulpit/security/advisories/new). Only the maintainer sees the report.

Say what you found, where (a page, a command, a file of an export), how to reproduce it, and which version of Pulpit you used (**Manage → Maintenance** shows it as *Installed version*). Leave out your Telegram credentials, your session file and anything from your research data: an invented channel reproduces a problem as well as a real one.

The answer comes on the report itself. A fix ships in a new release and is described in the [changelog](../CHANGELOG.md), with your name if you wish.

## Supported versions

Fixes go into the [latest release](https://github.com/giovabal/pulpit/releases/latest). Earlier releases are not patched: update to the latest one.

## What to look at

- **The web interface**: the logins and the three access modes (`WEB_ACCESS`), the Operations and Manage sections, and the API behind them.
- **The exports**: what a page of an export does in a reader's browser. An export shows text that was collected from Telegram and written by strangers.
- **The crawler**: what it does with the content, the links and the files it receives from Telegram.
- **The credentials**: how Pulpit stores and uses the Telegram API credentials and the session file.

One thing is by design: with `WEB_ACCESS=ALL` nobody logs in, and Pulpit answers only the requests made on the computer it runs on. A way to reach such an installation from another computer is a vulnerability; the absence of a login is not.
