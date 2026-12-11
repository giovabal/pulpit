"""How a channel writes: character n-gram profiles of its own posts, with the content words masked, compared by
Cosine Delta.

The comparison behind the vacancy analysis' *Writing style* score (``vacancy_analysis._scores_style``): is the
candidate's own writing after a closure like the vacancy's own writing before it? Four published choices, each
tested on a real corpus before it was kept (docs/vacancy-analysis.md § Writing style):

1. **Character n-grams** (:data:`STYLE_NGRAM` = 3): the most robust representation of short texts for
   authorship (Stamatatos 2009; Sapkota et al. 2015; Rocha et al. 2017), and language-independent.
2. **Text distortion** (Stamatatos 2017, DV-MA): every word outside the :data:`STYLE_KEPT_WORDS` most frequent
   ones is masked letter by letter (``*``, digits ``#``), so the profile keeps function words, punctuation, emoji,
   word lengths and layout and loses the topic — channels of one milieu write about the same things, and the
   same topic is not the same hand.
3. **Cosine Delta** (Burrows 2002; Smith & Aldridge 2011; Evert et al. 2017): relative frequencies of the
   :data:`STYLE_FEATURES` most frequent n-grams, z-scored over the documents compared, then the cosine of the
   z-vectors — vector normalisation is what makes Delta work (Evert et al. 2017). From −1 to 1.
4. **A floor** (:data:`STYLE_MIN_WORDS`): below it a profile is noise and no score is given.

Links and handles are replaced by one mark each before anything else (:func:`normalise`): a successor's footer
names a new handle, and a handle names the channel, not its writing.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Hashable, Iterable, Mapping

from network.near_copies import HANDLE_PATTERN, UNICODE_NORMALISATION_FORM, URL_PATTERN
from network.parameters import FixedParameter

import numpy as np

#: Length of the character n-grams a profile counts.
STYLE_NGRAM = 3
#: Words left as they are by the distortion: the most frequent ones (lower-cased) over the documents compared.
STYLE_KEPT_WORDS = 300
#: Most frequent n-grams (by mean relative frequency over the documents compared) a profile is made of.
STYLE_FEATURES = 5000
#: Fewest words of its own a document needs to be compared.
STYLE_MIN_WORDS = 200
#: What a link (``http…``, ``www.``, ``t.me/``) becomes before profiling.
URL_MARK = "§"
#: What a handle or an e-mail address becomes before profiling.
HANDLE_MARK = "@"
#: What every letter of a masked word becomes.
MASK = "*"
#: What every digit becomes, in a kept word or not.
DIGIT_MASK = "#"

_URL_RE = re.compile(URL_PATTERN, re.IGNORECASE)
_HANDLE_RE = re.compile(HANDLE_PATTERN)
_WORD_RE = re.compile(r"\w+", re.UNICODE)

_SOURCE = "network/stylometry.py"

#: The values fixed in this module (``PARAMETERS.md``): they shape the vacancy analysis' Writing style score.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Writing style: character n-gram length",
        value=STYLE_NGRAM,
        scope="vacancy",
        affects="A profile counts the character sequences of this length in a channel's own posts.",
        source=f"{_SOURCE}: STYLE_NGRAM",
        note="Stamatatos 2009; Sapkota et al. 2015; on a real corpus 3 recognised a channel's own later posts as "
        "well as 4 or better.",
    ),
    FixedParameter(
        name="Writing style: words kept by the distortion",
        value=STYLE_KEPT_WORDS,
        scope="vacancy",
        affects="Every other word is masked letter by letter before profiling, so the score reads how a channel "
        "writes rather than what about; fewer kept words mask more of the topic.",
        source=f"{_SOURCE}: STYLE_KEPT_WORDS",
        note="Stamatatos 2017, text distortion (DV-MA).",
    ),
    FixedParameter(
        name="Writing style: profile features",
        value=STYLE_FEATURES,
        scope="vacancy",
        affects="A profile is made of this many most frequent n-grams over the documents compared, z-scored "
        "across them before the cosine.",
        source=f"{_SOURCE}: STYLE_FEATURES",
        note="Cosine Delta: Smith & Aldridge 2011; Evert et al. 2017.",
    ),
    FixedParameter(
        name="Writing style: fewest words",
        value=STYLE_MIN_WORDS,
        scope="vacancy",
        affects="A vacancy or a candidate with fewer words of its own in its window gets no Writing style score. "
        "On a real corpus a profile of 100 to 200 words recognised a channel's own later posts among 31 channels "
        "about seven times in ten, one of 200 to 300 words eight times in ten.",
        source=f"{_SOURCE}: STYLE_MIN_WORDS",
    ),
)


def normalise(text: str) -> str:
    """*text* in NFKC with every link replaced by :data:`URL_MARK` and every handle or e-mail by
    :data:`HANDLE_MARK` — the same patterns the near-copy detection strips."""
    text = unicodedata.normalize(UNICODE_NORMALISATION_FORM, text)
    text = _URL_RE.sub(URL_MARK, text)
    return _HANDLE_RE.sub(HANDLE_MARK, text)


def word_count(text: str) -> int:
    """Words of a :func:`normalise`-d text (the marks are not words)."""
    return len(_WORD_RE.findall(text))


def frequent_words(texts: Iterable[str], k: int = STYLE_KEPT_WORDS) -> frozenset[str]:
    """The *k* most frequent lower-cased words of *texts*, ties by the word itself, so the choice does not
    depend on the order of the texts."""
    counts: Counter[str] = Counter()
    for text in texts:
        counts.update(word.lower() for word in _WORD_RE.findall(text))
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return frozenset(word for word, _ in ranked[:k])


def distort(text: str, kept: frozenset[str]) -> str:
    """Stamatatos' (2017) DV-MA distortion: a word in *kept* (any case, no digit) stays as written; any other
    has each letter replaced by :data:`MASK`, and every digit becomes :data:`DIGIT_MASK`."""

    def mask(match: re.Match[str]) -> str:
        word = match.group(0)
        if word.lower() in kept and not any(c.isdigit() for c in word):
            return word
        return "".join(DIGIT_MASK if c.isdigit() else MASK for c in word)

    return _WORD_RE.sub(mask, text)


def profile(text: str, n: int = STYLE_NGRAM) -> Counter[str]:
    """Counts of the character *n*-grams of *text*."""
    return Counter(text[i : i + n] for i in range(len(text) - n + 1))


def style_similarities(query: str, documents: Mapping[Hashable, str]) -> dict[Hashable, float]:
    """Cosine Delta similarity of *query* to each of *documents*, from −1 to 1.

    The texts are :func:`normalise`-d by the caller. The kept words, the features and the z-scores are taken
    over *query* and *documents* together — the documents being compared —, so a score depends on what it is
    compared with, as in every Delta. Empty when there is nothing to compare (no document, or a single text).
    """
    keys = list(documents)
    if not keys:
        return {}
    texts = [query, *(documents[key] for key in keys)]
    kept = frequent_words(texts)
    profiles = [profile(distort(text, kept)) for text in texts]
    totals = [max(1, sum(p.values())) for p in profiles]
    mean_share: Counter[str] = Counter()
    for counts, total in zip(profiles, totals, strict=True):
        for gram, count in counts.items():
            mean_share[gram] += count / total
    features = [gram for gram, _ in sorted(mean_share.items(), key=lambda item: (-item[1], item[0]))[:STYLE_FEATURES]]
    index = {gram: j for j, gram in enumerate(features)}
    shares = np.zeros((len(texts), len(features)))
    for row, (counts, total) in enumerate(zip(profiles, totals, strict=True)):
        for gram, count in counts.items():
            if (j := index.get(gram)) is not None:
                shares[row, j] = count / total
    spread = shares.std(axis=0)
    varying = spread > 0
    if not varying.any():
        return dict.fromkeys(keys, 0.0)
    z = (shares[:, varying] - shares[:, varying].mean(axis=0)) / spread[varying]
    norms = np.linalg.norm(z, axis=1)
    norms[norms == 0] = 1.0
    z /= norms[:, None]
    similarities = z[1:] @ z[0]
    return {key: float(value) for key, value in zip(keys, similarities, strict=True)}
