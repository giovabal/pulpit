# Technology stack

What Pulpit is built with, what each part does, and what it needs to run. The exact versions are pinned in `requirements.txt` (Python packages) and in the page templates (browser libraries). Every export records the versions that computed it in [`PARAMETERS.md`](export-formats.md#parametersmd--the-parameters-of-the-run).

---

## At a glance

| Layer | Technology |
| :---- | :--------- |
| Language | Python 3.12, 3.13 or 3.14 |
| Web application | Django, Django REST framework |
| Database | SQLite (default); PostgreSQL, MySQL, MariaDB or Oracle |
| Telegram | Telethon (Telegram's own API, with your account) |
| Network analysis | NetworkX, python-igraph + leidenalg, graph-tool (optional) |
| Numerics and data | NumPy, SciPy, pandas, scikit-learn, umap-learn, fa2 |
| Files | openpyxl (XLSX), Pillow (pictures) |
| Browser | Bootstrap, Chart.js, Sigma.js + graphology, Three.js, lottie-web |
| Development | ruff, jsbeautifier / cssbeautifier, Node.js with ESLint and html-validate |

---

## How the parts fit together

- **One Django project** serves the browser interface (channel pages, Operations panel, Manage pages, Django admin) and holds the management commands that do the work: `search_channels`, `crawl_channels`, `structural_analysis`, `compare_analysis` and the maintenance commands.
- **The Operations panel runs those commands as subprocesses** and follows their output. There is no task queue, message broker or separate worker to install.
- **The web server** is Django's own: `run.sh` / `run.bat` start `python manage.py runserver`. The standard WSGI and ASGI entry points (`webapp_engine/wsgi.py`, `webapp_engine/asgi.py`) are there for running Pulpit behind a production server.
- **The cache** is Django's file-based cache in `tmp/django-cache/`: no cache server.
- **An export is a static web site**: HTML pages, JSON files the pages read with JavaScript, and downloads (CSV, XLSX, GEXF, GraphML). Viewing it needs no Pulpit, Python or database. It does need a web server ([Opening the output files](export-formats.md#opening-the-output-files-http-server-vs-direct-file-access)) and, for the maps and charts, an [internet connection](#what-needs-an-internet-connection).

---

## Python

Pulpit runs on Python 3.12, 3.13 or 3.14, on Linux, macOS and Windows. `setup.sh` (`setup.bat` on Windows) creates a virtual environment in `.venv` and installs `requirements.txt` and `requirements_dev.txt` into it.

| Package | Used for |
| :------ | :------- |
| Django | The web application, the database layer (ORM), the admin, the management commands |
| Django REST framework | The JSON API behind the Manage pages |
| django-colorfield | Colour fields (labels, event types, tags) |
| django-admin-logs | Managing the admin's log entries |
| django-extensions | Developer commands |
| python-decouple | Reading `configuration/.env` |
| tomlkit | Reading and writing the `.operations-*` files, comments preserved |
| Telethon | The Telegram client: search, crawl, media downloads |
| NetworkX | The citation graph, most measures, the Kamada–Kawai, spectral, spring, circular and shell layouts |
| python-igraph + leidenalg | Leiden community detection (python-igraph comes with leidenalg) |
| graph-tool | The stochastic block models — optional, [see below](#graph-tool-optional) |
| NumPy, SciPy | Numerics: sparse matrices, statistical tests, optimal matching, the transform behind image fingerprints |
| pandas | The monthly series of the home page and of the activity export |
| scikit-learn | The t-SNE layout; the partition comparisons (ARI, AMI, NMI) |
| umap-learn | The UMAP layout |
| fa2 | The ForceAtlas2 layout |
| openpyxl | The XLSX workbooks |
| Pillow | Reading stored pictures for image fingerprints (comes with django-colorfield) |
| colorcet, pypalettes | Colour palettes for communities and labels |
| rich | Progress bars and tables of `export_installation.py` (optional: plain output without it) |
| psutil | The processor, memory, disk and network a running task takes: the graphs under its log (optional: a task runs without it, with no graph) |

NumPy has no upper version bound on purpose: a virtual environment that borrows the system's packages must keep the NumPy that graph-tool was compiled against.

One data file comes with the code: `network/public_suffix_list.dat`, a copy of Mozilla's [Public Suffix List](https://publicsuffix.org/) under its own licence (Mozilla Public License 2.0), read to tell a web site from the suffix it is registered under ([Outbound links](outbound-links.md#what-counts-as-a-link)). Nothing is fetched at run time.

### graph-tool (optional)

graph-tool is needed only for the [stochastic block model](community-detection.md#stochastic-block-model) and the [assortative SBM](community-detection.md#assortative-sbm). Without it, asking for either fails with a clear message, and everything else works.

It is a compiled C++ library and **cannot be installed with pip**. Install it from conda-forge (`conda install -c conda-forge graph-tool`) or from your system's packages (Debian/Ubuntu: `apt install python3-graph-tool`, from the maintainer's repository). There is no native Windows package: on Windows, run Pulpit under WSL to use these two strategies.

A system package is built for one Python version (python3.12 on Ubuntu 24.04, python3.14 on 26.04), and a virtual environment only sees it when created with `--system-site-packages`. `setup.sh` handles both: it picks the supported Python that can import graph-tool, creates the environment with `--system-site-packages`, and warns if graph-tool still does not import inside it.

---

## Databases

| Engine | Minimum version | Python driver |
| :----- | :-------------- | :------------ |
| SQLite (default) | 3.37 | built into Python |
| PostgreSQL | 15 | `psycopg2-binary` |
| MySQL | 8.4 | `mysqlclient` |
| MariaDB | 10.11 | `mysqlclient` |
| Oracle | 19 | `oracledb` |

**SQLite** keeps everything in one file (`db.sqlite3`) and needs no database server. Pulpit runs it with WAL journal mode and `synchronous=NORMAL`. `setup.sh` checks the SQLite version first, because some long-term-support distributions still ship an older one (Ubuntu 20.04 and Debian 11 among them). On those, upgrade SQLite or use a server database.

**Server databases** are for a shared server, or when several processes use the database at once. Their drivers are not installed by the setup script; install the one you need with pip. How to switch: [Getting started § Using a server database](getting-started.md#advanced-using-a-server-database) and [Configuration § Database](configuration.md#database). [Backup and migration](backup-and-migration.md) bundles a SQLite database only.

---

## Telegram

Pulpit talks to Telegram through [Telethon](https://github.com/LonamiWebs/Telethon), a client for Telegram's own API (MTProto), signed in with **your own Telegram account** rather than a bot. The API ID and hash it needs are registered once ([Getting started § Step 2](getting-started.md#step-2--get-telegram-api-credentials)). The login is kept in a session file in the project folder (`anon.session` unless `TELEGRAM_SESSION_NAME` says otherwise). Telethon's connection and flood-wait settings are in [Configuration § Telegram client tuning](configuration.md#telegram-client-tuning).

---

## In the browser

The pages are written in plain JavaScript, with no framework and no build step. The export pages load Pulpit's own scripts as ES modules.

**Web interface.** Server-rendered Django templates, styled with Bootstrap and Bootstrap Icons. Charts are drawn with Chart.js and its annotation plugin (the event lines). Animated custom emoji are played with lottie-web, loaded only when a page shows one.

**Exports.**

| Page | Library |
| :--- | :------ |
| Structural and coordination 2D maps | [Sigma.js](https://www.sigmajs.org/) (WebGL) with graphology and `@sigma/node-border` |
| Structural and coordination 3D maps | [Three.js](https://threejs.org/) (WebGL) |
| Pages with charts (network statistics, robustness, activity, audience, event impact) | [Chart.js](https://www.chartjs.org/), with its zoom and annotation plugins |
| Every page but the maps | Bootstrap and Bootstrap Icons |

The maps need a browser with WebGL. Every page uses the IBM Plex Sans and IBM Plex Mono fonts.

### What needs an internet connection

These libraries and the fonts are not bundled with Pulpit: pages load them from public CDNs (jsDelivr, esm.sh, Google Fonts) when they open. Both the web interface and the exports need an internet connection in the viewer's browser. Without it, the maps and charts do not draw. The downloads (CSV, XLSX, GEXF, GraphML) and the JSON data are complete files that open without one.

Each viewer's browser therefore contacts these services, which see the viewer's IP address. An export published with the default private policy tells the browser to send no referrer, so they do not learn which export is being viewed ([Publishing an export](export-formats.md#publishing-an-export)).

---

## Development tools

Only needed to change Pulpit's code, not to run it.

- **ruff** lints and formats the Python code (`ruff.toml`: line length 120).
- **jsbeautifier / cssbeautifier**, run through `python beautify.py`, keep the JavaScript and CSS in the house style.
- **Node.js** (22.22 or a later 22, or 24.8 or newer) runs **ESLint** on the JavaScript and **html-validate** on the map pages (`webapp_engine/map/*.html`): `npm install` once, then `npm run lint`.
- The tests use Django's test runner: `python manage.py test`, or `python manage.py test --parallel auto` to spread them over the processors (about a minute on 8). **tblib** lets a test failing in a parallel run report its traceback. Django runs a parallel run's tests in processes that cannot start processes of their own, so the test classes that start worker processes carry the tag `starts_processes` and run in the main process once the others are done (`webapp_engine/test_runner.py`).

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
