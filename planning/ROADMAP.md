# Roadmap for Pulpit: Activities for Next Versions

## [1.0]
- An installer, or a package
- Zenodo registration
- The inspection of the analysis code against the literature and the docs was done in 0.32 (planning/AUDIT_CODE_LITERATURE_DOCS.md). Left of it: the figures quoted "on a real corpus" that have no script in `validation/`.
- Have a deep inspection of Python code, search for bugs, bad practices and dead code
- Have a deep inspection of JS code, search for bugs, bad practices and dead code
- Have a deep inspection of HTML and CSS code, search for bugs, bad practices and dead code
- Have a deep inspection of HTML code, make sure the app and the HTML output of analysis are respecting accessibility rules and can provide a decent experience for people using screen readers
- The inspection of the commands' options was done in 0.32 (range checks, the config values a command-line run reads, the stale baseline). Left to decide: `[computation].diffusion_window` has no field in the form and is written as 30 by every *Save as defaults*; `--leiden-coarse-resolution` and `--leiden-fine-resolution`, deprecated "for one release" in 0.25, are still accepted; the form caps the worker processes at the machine's processors and the command does not.
- I need strong layout coherence through all the software, inspect webapp templates and HTML outputs
- Explore the Python code looking for factorizations, propose them to me and wait for approval.
- Explore the JS code looking for factorizations, propose them to me and wait for approval.
- Explore the CSS code looking for factorizations, propose them to me and wait for approval.
- Explore the Django template code looking for factorizations, propose them to me and wait for approval.


## [2.0]
New graphs:
- co-citation network
- bibliographic coupling
