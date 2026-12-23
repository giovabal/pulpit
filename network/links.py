"""Outbound links: the web sites a message points to, and the domain index behind Manage → Domains.

A message can link out in four places: URLs written in its text, hidden links behind link text and
auto-linked bare domains (``Message.link_urls``, captured by the crawler from the message entities), its
inline URL buttons (also in ``link_urls``) and its link preview (``Message.webpage_url``). This module
turns them into **sites**:

* the host is lower-cased, its port dropped, an IDN encoded to punycode, and a leading ``www.``, ``m.``,
  ``mobile.`` or ``amp.`` stripped;
* the site is the **registered domain** — the public suffix names are registered under (``com``, ``co.uk``,
  ``gov.br``, …: the ICANN section of the Public Suffix List, a copy of which is kept beside this module) and
  one label more — so ``news.example.co.uk`` and ``example.co.uk`` are one site, and two ministries under
  ``gov.br`` are two; an IP address is a site whole;
* except on **platform hosts** (``*.substack.com``, ``*.blogspot.com``, ``*.myshopify.com``, …), where
  every subdomain is somebody's own outlet and stays a site of its own, and a few **service hosts**
  (``docs.google.com``, ``drive.google.com``, …) whose subdomain names a different service;
* Telegram's own hosts (``t.me``, ``telegram.me``, ``telegra.ph``, …) are left out: a t.me link is a
  citation, already in the graph.

A site counts once per message, however often the message repeats it. Shortened links are not resolved
(that would take a network request per link); shorteners are a category of their own.
"""

import collections
import datetime
import functools
import ipaddress
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from django.db.models import Q

from network.parameters import FixedParameter

#: Hosts that are Telegram itself: links to them are citations or Telegram's own pages, not outbound links.
TELEGRAM_HOSTS: frozenset[str] = frozenset(
    {"t.me", "telegram.me", "telegram.dog", "telegram.org", "telegra.ph", "telesco.pe", "graph.org"}
)
#: Leading labels that name a mobile / accelerated copy of the same site.
STRIPPED_PREFIXES: tuple[str, ...] = ("www.", "m.", "mobile.", "amp.")
#: The Public Suffix List (publicsuffix.org, Mozilla Public License 2.0), kept whole beside this module: the
#: suffixes names are registered under. To take a newer one, replace the file.
PUBLIC_SUFFIX_FILE = Path(__file__).with_name("public_suffix_list.dat")
#: The section of the list that is read: the suffixes of the registries. The other, private one is mostly hosting
#: platforms, which :data:`PLATFORM_HOSTS` names for Pulpit, with a meaning of their own.
PUBLIC_SUFFIX_SECTION = "ICANN"
#: Suffixes read as public beside that section: registries of second-level names the list files as private.
EXTRA_PUBLIC_SUFFIXES: frozenset[str] = frozenset({"com.ru"})
#: Hosting platforms where each subdomain is a separate outlet (a blog, a newsletter, a shop, a link page).
PLATFORM_HOSTS: frozenset[str] = frozenset(
    {
        "substack.com",
        "blogspot.com",
        "wordpress.com",
        "github.io",
        "tumblr.com",
        "carrd.co",
        "neocities.org",
        "weebly.com",
        "wixsite.com",
        "myshopify.com",
        "bigcartel.com",
        "square.site",
        "itch.io",
        "locals.com",
        "gitbook.io",
    }
)
#: Subdomains kept whole because they name a different service of the same company.
SERVICE_HOSTS: frozenset[str] = frozenset(
    {
        "docs.google.com",
        "drive.google.com",
        "sites.google.com",
        "groups.google.com",
        "music.youtube.com",
        "web.archive.org",
    }
)

_URL_RE = re.compile(r"(?:https?://|\bwww\.)[^\s<>\"'`«»“”‘’]+", re.IGNORECASE)
_TRAILING = ".,;:!?…'\"»”’›*_~"
#: A label of a host name: letters, digits and hyphens, never a hyphen first or last (RFC 1123).
_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")


class PublicSuffixes(NamedTuple):
    """The rules of the Public Suffix List that are read, host names as :func:`host_of` writes them (punycode)."""

    exact: frozenset[str]  # "co.uk": the suffix itself
    wildcard: frozenset[str]  # "ck" for the rule "*.ck": every label under it is a suffix
    exception: frozenset[str]  # "www.ck" for the rule "!www.ck": not a suffix, whatever a wildcard says
    version: str  # the list's own VERSION line


def _punycode(rule: str) -> str | None:
    try:
        return rule.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None


@functools.cache
def public_suffixes() -> PublicSuffixes:
    """The suffixes of :data:`PUBLIC_SUFFIX_SECTION` in :data:`PUBLIC_SUFFIX_FILE`, and :data:`EXTRA_PUBLIC_SUFFIXES`."""
    text = PUBLIC_SUFFIX_FILE.read_text(encoding="utf-8")
    version = re.search(r"^// VERSION: (\S+)", text, re.MULTILINE)
    begin, end = f"// ===BEGIN {PUBLIC_SUFFIX_SECTION} DOMAINS===", f"// ===END {PUBLIC_SUFFIX_SECTION} DOMAINS==="
    section = text.split(begin, 1)[1].split(end, 1)[0]
    exact, wildcard, exception = set(EXTRA_PUBLIC_SUFFIXES), set(), set()
    for line in section.splitlines():
        rule = line.split()[0] if line.strip() else ""
        if not rule or rule.startswith("//"):
            continue
        target = exact
        if rule.startswith("!"):
            rule, target = rule[1:], exception
        elif rule.startswith("*."):
            rule, target = rule[2:], wildcard
        encoded = _punycode(rule)
        if encoded:
            target.add(encoded)
    return PublicSuffixes(
        frozenset(exact), frozenset(wildcard), frozenset(exception), version.group(1) if version else ""
    )


def _public_suffix_labels(labels: list[str]) -> int:
    """How many of a host's last *labels* are its public suffix, by the list's own algorithm: an exception rule
    first, else the longest rule that matches, else the last label alone."""
    rules = public_suffixes()
    tails = [".".join(labels[start:]) for start in range(len(labels))]
    for start, tail in enumerate(tails):
        if tail in rules.exception:
            return len(labels) - start - 1
    for start, tail in enumerate(tails):
        if tail in rules.exact or (start + 1 < len(labels) and tails[start + 1] in rules.wildcard):
            return len(labels) - start
    return 1


SITE_RULE = (
    "lower-cased host without port, IDN as punycode, a dash or dot written against it dropped, leading "
    "www./m./mobile./amp. stripped, not a site when a label is one no host name can have; the registered domain "
    "(the public suffix and one label more; an IP address whole), except platform hosts (each subdomain an outlet; "
    "open.substack.com/pub/<name> = <name>.substack.com) and service hosts (kept whole); Telegram hosts excluded; "
    "one count per (message, site)"
)

#: The category of a site without one of its own.
CATEGORY_RULE = (
    "a site has its own row's category; a site not indexed yet, and a new row of the index, take that of their "
    "hosting platform's row, else that of the name they were part of before the Public Suffix List told them "
    "apart (the public suffix itself or a tail of it: mf.gov.pl takes gov.pl's)"
)

_SOURCE = "network/links.py"

#: The rules fixed in this module (``PARAMETERS.md``).
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Outbound links: site rule",
        value=SITE_RULE,
        scope="links",
        affects="What one site is, and so every site count, share and co-linking tie.",
        source=f"{_SOURCE}: SITE_RULE",
    ),
    FixedParameter(
        name="Outbound links: public suffixes",
        value=f"Public Suffix List, {PUBLIC_SUFFIX_SECTION} section, version {public_suffixes().version}",
        scope="links",
        affects="Where a site's name begins: the registered domain is the public suffix (com, co.uk, gov.br) and "
        "one label more, so the sites under a suffix the list holds are told apart.",
        source=f"{_SOURCE}: PUBLIC_SUFFIX_FILE",
        note="publicsuffix.org; the copy read is network/public_suffix_list.dat. Its private section, mostly "
        "hosting platforms, is not read: see the platform hosts.",
    ),
    FixedParameter(
        name="Outbound links: further public suffixes",
        value=", ".join(sorted(EXTRA_PUBLIC_SUFFIXES)),
        scope="links",
        affects="Second-level registries the list files as private, read as public suffixes all the same.",
        source=f"{_SOURCE}: EXTRA_PUBLIC_SUFFIXES",
    ),
    FixedParameter(
        name="Outbound links: service hosts",
        value=", ".join(sorted(SERVICE_HOSTS)),
        scope="links",
        affects="Subdomains kept as sites of their own: each names another service of the same company.",
        source=f"{_SOURCE}: SERVICE_HOSTS",
    ),
    FixedParameter(
        name="Outbound links: platform hosts",
        value=", ".join(sorted(PLATFORM_HOSTS)),
        scope="links",
        affects="Hosting platforms whose subdomains are separate sites (a newsletter, a shop, a blog).",
        source=f"{_SOURCE}: PLATFORM_HOSTS",
    ),
    FixedParameter(
        name="Outbound links: Telegram hosts",
        value=", ".join(sorted(TELEGRAM_HOSTS)),
        scope="links",
        affects="Hosts left out: a t.me link is a citation already in the graph.",
        source=f"{_SOURCE}: TELEGRAM_HOSTS",
    ),
    FixedParameter(
        name="Outbound links: category of a site without one",
        value=CATEGORY_RULE,
        scope="links",
        affects="The category shares and the label × category matrix, for the sites the analyst has not filed: "
        "a category given until 0.32 to a name that stood for every site under a suffix (gov.pl) still counts for "
        "those sites, until each is given its own.",
        source=f"{_SOURCE}: CATEGORY_RULE",
    ),
)


def _clean_url(raw: str) -> str:
    url = raw.rstrip(_TRAILING)
    # A closing bracket belongs to the URL only when the URL opened one (Wikipedia-style paths).
    for opening, closing in (("(", ")"), ("[", "]"), ("{", "}")):
        while url.endswith(closing) and url.count(closing) > url.count(opening):
            url = url[:-1].rstrip(_TRAILING)
    return url


def text_urls(text: str | None) -> list[str]:
    """The ``http(s)://`` and ``www.`` URLs written in *text*, trailing punctuation trimmed."""
    return [url for url in (_clean_url(m.group(0)) for m in _URL_RE.finditer(text or "")) if url]


def host_of(url: str) -> str:
    """The normalised host of *url* (scheme optional), or ``""`` when it has none."""
    url = (url or "").strip()
    if not url:
        return ""
    if "://" not in url:
        if url.lower().startswith(("mailto:", "tg:", "tel:", "javascript:")):
            return ""
        url = "http://" + url
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    # A dash or a dot written against a link is punctuation, and Telegram takes it into the link it makes of
    # "… -example.com": not part of the name, which no label of a host can begin or end with.
    host = host.lower().strip(".-")
    if not host:
        return ""
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    if "." not in host or not all(_LABEL_RE.match(label) for label in host.split(".")):
        return ""
    while True:
        for prefix in STRIPPED_PREFIXES:
            if host.startswith(prefix) and host.count(".") > 1:
                host = host[len(prefix) :]
                break
        else:
            return host


@functools.lru_cache(maxsize=1 << 16)
def registered_domain(host: str) -> str:
    """The registered domain of a normalised *host*: its public suffix and one label more.

    ``news.example.co.uk`` → ``example.co.uk``, ``www.saude.gov.br`` → ``saude.gov.br``. An IP address is returned
    whole — it has no suffix, and its last two numbers name nothing —, and so is a host that is itself a suffix.
    """
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return host
    labels = host.split(".")
    return ".".join(labels[-(_public_suffix_labels(labels) + 1) :])


#: Hosts that redirect to a platform outlet named in the path: ``open.substack.com/pub/<name>/…`` is
#: ``<name>.substack.com``.
PATH_OUTLET_HOSTS: dict[str, str] = {"open.substack.com": "substack.com"}
_PATH_OUTLET_RE = re.compile(r"^/pub/([a-z0-9-]+)(?:/|$)", re.IGNORECASE)


def site_of(url: str) -> str:
    """The site *url* points to (module docstring), or ``""`` for Telegram's own hosts and non-web links."""
    host = host_of(url)
    if not host:
        return ""
    if host in PATH_OUTLET_HOSTS:
        match = _PATH_OUTLET_RE.match(urlsplit(url if "://" in url else "http://" + url).path or "")
        if match:
            return f"{match.group(1).lower()}.{PATH_OUTLET_HOSTS[host]}"
    domain = registered_domain(host)
    if host in TELEGRAM_HOSTS or domain in TELEGRAM_HOSTS:
        return ""
    if host in SERVICE_HOSTS:
        return host
    if domain in PLATFORM_HOSTS and host != domain:
        # The outlet is the label right under the platform: shop.name.myshopify.com → name.myshopify.com.
        return ".".join(host.split(".")[-(domain.count(".") + 2) :])
    return domain


def platform_of(site: str) -> str:
    """The hosting platform of a platform-hosted *site* (``name.substack.com`` → ``substack.com``), else ``""``."""
    domain = registered_domain(site)
    return domain if domain in PLATFORM_HOSTS and site != domain else ""


def merged_names(site: str) -> list[str]:
    """The names *site* can have been part of before its public suffix was told from the list: that suffix, and
    each shorter tail of it down to two labels, the longest first (``mf.gov.pl`` → ``gov.pl``).

    Until 0.32 a site was the last two labels of its host (three under a short list of suffixes), so every site
    under a suffix that list did not hold was one name, the suffix itself or a tail of it, and a category may
    have been given to that name. Empty for a site under a one-label suffix, for one that is more than its
    suffix and a label (a platform's outlet, a service host) and for an IP address.
    """
    try:
        ipaddress.ip_address(site)
    except ValueError:
        pass
    else:
        return []
    labels = site.split(".")
    suffix = _public_suffix_labels(labels)
    if suffix < 2 or len(labels) != suffix + 1:
        return []
    return [".".join(labels[start:]) for start in range(1, len(labels) - 1)]


def inherited_category(site: str, category_of: "dict[str, int | None]") -> int | None:
    """The category a *site* without one of its own takes (:data:`CATEGORY_RULE`): its hosting platform's, else
    that of the name it was part of until its public suffix was read from the list (:func:`merged_names`)."""
    platform = platform_of(site)
    if platform:
        return category_of.get(platform)
    for name in merged_names(site):
        if category_of.get(name) is not None:
            return category_of[name]
    return None


def message_urls(text: str | None, webpage_url: str | None = None, link_urls: Iterable[str] | None = None) -> list[str]:
    """Every URL a message carries: its text URLs, its captured link entities and buttons, its preview."""
    urls = text_urls(text)
    urls.extend(u for u in (link_urls or ()) if isinstance(u, str))
    if webpage_url:
        urls.append(webpage_url)
    return urls


def message_sites(text: str | None, webpage_url: str | None = None, link_urls: Iterable[str] | None = None) -> set[str]:
    """The sites a message links to — each once (module docstring)."""
    return {site for site in (site_of(url) for url in message_urls(text, webpage_url, link_urls)) if site}


def link_candidates_q() -> Q:
    """Messages that may carry an outbound link — a cheap pre-filter before parsing the text."""
    return (
        Q(message__icontains="http") | Q(message__icontains="www.") | ~Q(webpage_url="") | Q(link_urls__0__isnull=False)
    )


def scan_message_sites(
    message_q: Q,
    *,
    progress: Callable[[str], None] | None = None,
) -> "Iterable[tuple[int, int, datetime.datetime | None, set[str]]]":
    """``(message id, channel id, date, sites)`` for every alive message matching *message_q* that links out."""
    from webapp.models import Message

    qs = (
        Message.objects.alive()
        .filter(message_q)
        .filter(link_candidates_q())
        .values_list("id", "channel_id", "date", "message", "webpage_url", "link_urls")
    )
    for i, (message_id, channel_id, date, text, webpage_url, link_urls) in enumerate(qs.iterator(chunk_size=2000), 1):
        sites = message_sites(text, webpage_url, link_urls)
        if sites:
            yield message_id, channel_id, date, sites
        if progress and i % 5000 == 0:
            progress(f"scanning messages … {i}")


def index_domains(*, progress: Callable[[str], None] | None = None) -> dict[str, int]:
    """Rebuild the ``Domain`` counts from the in-target channels' alive, in-period messages.

    Every site seen gets a row. A new one takes the category of its hosting platform's own row (a new
    ``name.substack.com`` is filed with ``substack.com``), else that of the name it was part of before its
    public suffix was read from the list (a new ``mf.gov.pl`` is filed with ``gov.pl``:
    :func:`inherited_category`). A row no message links to any more keeps its category and note with zero
    counts. Returns ``{"messages", "domains", "new"}``.
    """
    from network.utils import channel_cutoff_q
    from webapp.models import Domain

    posts: collections.Counter[str] = collections.Counter()
    channels: dict[str, set[int]] = collections.defaultdict(set)
    first: dict[str, datetime.datetime] = {}
    last: dict[str, datetime.datetime] = {}
    messages = 0
    for _message_id, channel_id, date, sites in scan_message_sites(channel_cutoff_q(), progress=progress):
        messages += 1
        for site in sites:
            posts[site] += 1
            channels[site].add(channel_id)
            if date is not None:
                if site not in first or date < first[site]:
                    first[site] = date
                if site not in last or date > last[site]:
                    last[site] = date

    existing = {d.name: d for d in Domain.objects.all()}
    category_of = {name: d.category_id for name, d in existing.items()}
    new_rows = []
    for site in posts:
        if site not in existing:
            new_rows.append(Domain(name=site, category_id=inherited_category(site, category_of)))
    Domain.objects.bulk_create(new_rows, batch_size=500)
    rows = list(Domain.objects.all())
    for row in rows:
        row.posts = posts.get(row.name, 0)
        row.channels = len(channels.get(row.name, ()))
        row.first_seen = first.get(row.name)
        row.last_seen = last.get(row.name)
    Domain.objects.bulk_update(rows, ["posts", "channels", "first_seen", "last_seen"], batch_size=500)
    if progress:
        progress(f"indexed {len(posts)} sites over {messages} messages")
    return {"messages": messages, "domains": len(posts), "new": len(new_rows)}


def domain_categories() -> "tuple[dict[str, int | None], dict[int, Any]]":
    """``({site: category id}, {category id: DomainCategory})`` for every indexed site."""
    from webapp.models import Domain, DomainCategory

    return (
        dict(Domain.objects.values_list("name", "category_id")),
        {c.pk: c for c in DomainCategory.objects.all()},
    )


def category_for(site: str, site_categories: dict[str, int | None]) -> int | None:
    """The category of *site*: its own row's, else, for a site not indexed yet, the one it would be given when
    indexed (:func:`inherited_category`)."""
    if site in site_categories:
        return site_categories[site]
    return inherited_category(site, site_categories)
