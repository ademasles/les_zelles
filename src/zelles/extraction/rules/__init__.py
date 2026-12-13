"""Deterministic extractors: the free, instant first pass.

Most hard numbers in a CCTP follow conventions an estimator recognises at a
glance (``Uw ≤ 1,3 W/m².K``, ``A*3 E*7B V*A2``, ``RAL 7016``, ``4/16/4``,
``NF DTU 36.5``). Regexes catch them with an exact citation at zero cost. The
LLM pass then adds what needs reading comprehension (scope, prose-only
requirements) and the two are merged, agreement raising confidence.

Each module holds the rules of one family of fields (performance, glazing, frame,
hardware, shutters, installation, codes); ``catalog`` names them and ``engine`` runs
them over a tender's chunks.
"""

from zelles.extraction.rules.base import Rule
from zelles.extraction.rules.catalog import RULES
from zelles.extraction.rules.engine import describes_existing, extract_with_rules, sentences

__all__ = ["RULES", "Rule", "describes_existing", "extract_with_rules", "sentences"]
