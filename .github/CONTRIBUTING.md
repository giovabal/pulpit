# Contributing to Pulpit

Bug reports, questions, corrections to the documentation and code are all welcome. This page says where each one goes and what a change must pass.

Everyone who takes part is expected to follow the [code of conduct](CODE_OF_CONDUCT.md).

## Where things go

| You have | Go to |
| :------- | :---- |
| A question about installing Pulpit, using it or reading a result | [Discussions → Q&A](https://github.com/giovabal/pulpit/discussions/categories/q-a) |
| Something that does not work, or a page of the documentation that is wrong | [A bug report](https://github.com/giovabal/pulpit/issues/new?template=bug_report.yml) |
| An idea: a question Pulpit cannot answer yet, a method, an option | [A feature request](https://github.com/giovabal/pulpit/issues/new?template=feature_request.yml) |
| A study, an investigation or a course that used Pulpit | [Discussions → Show and tell](https://github.com/giovabal/pulpit/discussions/categories/show-and-tell) |
| A security problem | The private route of the [security policy](SECURITY.md), never a public issue |

## Keep credentials and research data out

Issues, discussions and pull requests are public.

- Never post your Telegram API ID or hash, your phone number, the session file (`*.session`) or `configuration/.env`.
- Think before you post the names of the channels you study, or their messages. A made-up channel describes a bug as well as a real one.

The repository follows the same rule: no corpus, organisation, channel or handle from anyone's data appears in the code, the tests, the documentation or the changelog. Examples use invented names, and a figure measured on real data is said to come from "a real corpus".

## Reporting a bug

A report that can be acted on says:

- the version of Pulpit (**Manage → Maintenance** shows it as *Installed version*), the operating system and the version of Python;
- what you did, what you expected and what happened instead;
- the log of the operation, or the last lines the terminal printed. Read it before you paste it.

## Proposing a change

For anything larger than a fix, open an issue first and say what you want to do. It saves you from writing something that cannot be merged.

A new measure or analysis needs a source in the literature and a reason why it suits what Telegram's data can support. The measures Pulpit leaves out are listed with the reason for each under [Measures deliberately not computed](../docs/network-measures.md#measures-deliberately-not-computed): read that list before you propose one.

## Working on the code

```sh
git clone https://github.com/giovabal/pulpit
cd pulpit
sh setup.sh          # Windows: setup.bat
```

The setup script creates `.venv`, installs the requirements and the development tools and, when Node.js is installed, the JavaScript linters. [Getting started](../docs/getting-started.md#alternative-install-with-git) covers the install step by step.

[`CLAUDE.md`](../CLAUDE.md), at the root of the repository, is the map of the code: one line for each module, the commands and the rules of the house. The notes under `.claude/rules/` describe each module in detail.

## What a change must pass

The [CI workflow](workflows/ci.yml) checks all of this on every pull request. Run it yourself before you open one:

```sh
ruff check . --fix && ruff format .       # Python: lint and format
python beautify.py                        # JavaScript and CSS: the house style
npm run lint                              # JavaScript, and the static HTML of the export
python manage.py test --parallel auto     # the test suite, about a minute
```

The rules they do not check by themselves:

- **Python 3.12 to 3.14.** All three are supported, so the code keeps to what 3.12 understands. Lines are 120 characters at most and strings take double quotes (`ruff.toml`).
- **graph-tool is optional.** It cannot be installed with pip, so Pulpit must run without it, and a test that needs it skips where it is missing. The suite runs both ways in CI.
- **A change of behaviour comes with a test.** A test class that starts real processes carries `@tag(STARTS_PROCESSES)` (`webapp_engine/test_runner.py`).
- **A value that changes a result is declared.** A constant, a threshold or a seed goes in its module's `FIXED_PARAMETERS`, so that it reaches the `PARAMETERS.md` of every export. A new column of a table or a file gets its entry in `network/data_dictionary.py`.
- **A new page under `docs/`** gets a line in [`docs/README.md`](../docs/README.md), under the group it fits, and ends with the footer of the other pages. The suite checks both, and every relative link.
- **The changelog** takes one short paragraph for a change a user will notice, under the version in preparation: what shipped and why it matters, with a link to the documentation instead of a list of options.

## Licence

Pulpit is released under the [GNU General Public License, version 3](../LICENSE). By contributing you agree that your contribution is released under the same licence.
