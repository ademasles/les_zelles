"""Fail when an installed dependency's licence is not known to allow a closed product.

Run in an environment holding only what the product ships (no dev tools). Each
distribution's licence is read from its metadata: the SPDX ``License-Expression``
first, then the ``License`` field, then the trove classifiers. A licence that is
not on the allow list, or cannot be read, fails the check: add it to ALLOWED or
REVIEWED only after reading the licence itself.
"""

from __future__ import annotations

import re
import sys
from importlib.metadata import Distribution, distributions

# Permissive or file-level copyleft licences that allow shipping a closed product.
ALLOWED = {
    "0BSD",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "BSD",
    "CC0-1.0",
    "HPND",
    "ISC",
    "MIT",
    "MIT-0",
    "MIT-CMU",
    "MPL-2.0",
    "PSF-2.0",
    "Python-2.0",
    "Unlicense",
    "Zlib",
}

# Distributions whose metadata the rules above cannot judge, checked by hand.
# Name (normalised) -> the metadata licence text that was reviewed. When a new
# version changes that text, the check fails again until someone re-reads it.
REVIEWED: dict[str, str] = {
    "les-zelles": "LicenseRef-Proprietary",  # the product itself
    # Own code BSD-3-Clause/Apache-2.0; the bundled PDFium build and its
    # libraries (freetype, libjpeg-turbo, zlib, ...) are permissive, listed in
    # the wheel's BUILD_LICENSES folder.
    "pypdfium2": "BSD-3-Clause, Apache-2.0, dependency licenses",
}

CLASSIFIERS = {
    "License :: OSI Approved :: MIT License": "MIT",
    "License :: OSI Approved :: BSD License": "BSD",
    "License :: OSI Approved :: Apache Software License": "Apache-2.0",
    "License :: OSI Approved :: ISC License (ISCL)": "ISC",
    "License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "License :: OSI Approved :: Python Software Foundation License": "PSF-2.0",
    "License :: OSI Approved :: Historical Permission Notice and Disclaimer (HPND)": "HPND",
    "License :: OSI Approved :: The Unlicense (Unlicense)": "Unlicense",
    "License :: OSI Approved :: zlib/libpng License": "Zlib",
}

ALIASES = {
    "mit license": "MIT",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0",
    "bsd license": "BSD",
    "bsd-3-clause license": "BSD-3-Clause",
    "3-clause bsd license": "BSD-3-Clause",
    "isc license (iscl)": "ISC",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
}

_SPLIT = re.compile(r"\s+(?:OR|AND)\s+|[()]")


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def licences(dist: Distribution) -> set[str]:
    """SPDX-like ids a distribution declares; empty when nothing can be read."""
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return {part.strip() for part in _SPLIT.split(expression) if part.strip()}
    found = {CLASSIFIERS[c] for c in meta.get_all("Classifier") or [] if c in CLASSIFIERS}
    if found:
        return found
    text = (meta.get("License") or "").strip()
    if text and "\n" not in text and len(text) < 60:
        return {ALIASES.get(text.lower(), text)}
    return set()


def problems(dists: list[Distribution]) -> list[str]:
    """One line per distribution whose licence is not known to be fine."""
    out = []
    for dist in dists:
        name = normalise(dist.metadata["Name"])
        declared = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""
        if name in REVIEWED and REVIEWED[name] == declared.strip():
            continue
        ids = licences(dist)
        if not ids:
            out.append(f"{name} {dist.version}: no licence in its metadata")
            continue
        # "A OR B": one allowed choice is enough; "A AND B": all must be allowed.
        expression = dist.metadata.get("License-Expression") or ""
        ok = (
            bool(ids & ALLOWED)
            if " OR " in expression and " AND " not in expression
            else ids <= ALLOWED
        )
        if not ok:
            out.append(f"{name} {dist.version}: {', '.join(sorted(ids))}")
    return out


def main() -> int:
    dists = sorted(distributions(), key=lambda d: normalise(d.metadata["Name"]))
    found = problems(dists)
    for line in found:
        print(line)
    print(f"{len(dists)} distributions checked, {len(found)} to review")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
