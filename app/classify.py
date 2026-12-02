"""Casting normalization, fuzzy matching, and priority tier classification."""

from __future__ import annotations

import csv
import logging
import re
from pathlib import Path

from rapidfuzz import fuzz

from app.models import Casting, ClassificationResult

logger = logging.getLogger(__name__)

_PREMIUM_OR_CHASE_PATTERNS = (
    re.compile(r"\bsuper\s+treasure\s+hunt\b|\bsth\b", re.IGNORECASE),
    re.compile(r"\btreasure\s+hunt\b", re.IGNORECASE),
    re.compile(r"\bcar\s+culture\b", re.IGNORECASE),
    re.compile(r"\bboulevard\b", re.IGNORECASE),
    re.compile(r"\bsilver\s+series\b", re.IGNORECASE),
    re.compile(r"\bpop\s+culture\b", re.IGNORECASE),
    re.compile(r"\blegends\s+tour\b", re.IGNORECASE),
    re.compile(r"\bfast\s*(?:&|and)\s*furious\b", re.IGNORECASE),
    re.compile(r"\bpremium\b", re.IGNORECASE),
    re.compile(r"\bformula\s*1\b", re.IGNORECASE),
)

_TH_TITLE_PATTERN = re.compile(
    r"\bsuper\s+treasure\s+hunt\b|\btreasure\s+hunt\b|\bsth\b",
    re.IGNORECASE,
)

_STRIP_PHRASES = (
    r"\bhot\s*wheels\b",
    r"\bhot\s*wheel\b",
    r"\bmattel\b",
    r"\bdie[\s-]*cast\b",
    r"\bdiecast\b",
    r"\btoy\s+cars?\b",
    r"\btoy\s+vehicle\b",
    r"\bfree\s+wheel(?:s|ing)?\b",
    r"\bwith\s+smooth\s+rolling\s+wheels\b",
    r"\b1\s*[:/]\s*64\s*(?:scale)?\b",
    r"\bpack\s+of\s+\d+\b",
    r"\bset\s+of\s+\d+\b",
    r"\b\d+\s*-?\s*pack\b",
    r"#?\d+\s*/\s*250\b",
    r"\bmodel\b",
    r"\bvehicle\b",
    r"\bcollector\s+set\b",
    r"\bmulticolou?r\b",
    r"\b(?:dark|light|metallic)\s+(?:blue|green|red|yellow|orange|grey|gray)\b",
    r"\b(?:red|blue|green|yellow|orange|white|black|silver|purple|maroon|pink|grey|gray)\b",
)

_STRIP_RE = re.compile("|".join(_STRIP_PHRASES), re.IGNORECASE)


def normalize_title(title: str) -> str:
    """Normalize a retail product title or casting name for fuzzy matching."""
    text = title.lower()
    text = _STRIP_RE.sub(" ", text)
    text = re.sub(r"[^a-z0-9\s-]", " ", text)
    text = text.replace("-", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def load_castings_from_csv(csv_path: Path) -> list[Casting]:
    """Load fallback castings knowledge base from data/castings.csv."""
    if not csv_path.exists():
        return []
    castings: list[Casting] = []
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            name = (row.get("name") or "").strip()
            if not name:
                continue
            year_raw = (row.get("year") or "").strip()
            castings.append(
                Casting(
                    id=None,
                    name=name,
                    year=int(year_raw) if year_raw.isdigit() else None,
                    series=(row.get("series") or "").strip() or None,
                    is_treasure_hunt=(row.get("is_treasure_hunt") or "").strip().lower() == "true",
                    is_super_th=(row.get("is_super_th") or "").strip().lower() == "true",
                    car_type=(row.get("car_type") or "real").strip().lower() or "real",
                )
            )
    return castings


class CastingClassifier:
    """Matches product titles against castings and assigns priority tiers (1, 2, 3)."""

    def __init__(self, castings: list[Casting], threshold: float = 85.0) -> None:
        self.threshold = threshold
        self._entries: list[tuple[Casting, str]] = [
            (c, normalize_title(c.name)) for c in castings if normalize_title(c.name)
        ]

    def classify(self, title: str) -> ClassificationResult:
        """Return tier (1=high, 2=normal, 3=fantasy) and matched casting_id if found."""
        is_th_title = bool(_TH_TITLE_PATTERN.search(title))
        is_premium_title = any(pat.search(title) for pat in _PREMIUM_OR_CHASE_PATTERNS)

        norm_title = normalize_title(title)
        matched = self._best_match(norm_title)

        if matched is None:
            logger.info("Unmatched casting title: %r (normalized=%r)", title, norm_title)
            tier = 1 if is_premium_title else 2
            return ClassificationResult(
                tier=tier,
                casting_id=None,
                matched_name=None,
                is_treasure_hunt_hint=is_th_title,
            )

        is_chase = matched.is_treasure_hunt or matched.is_super_th or is_th_title
        if is_chase or is_premium_title:
            tier = 1
        elif matched.car_type == "fantasy":
            tier = 3
        else:
            tier = 2

        return ClassificationResult(
            tier=tier,
            casting_id=matched.id,
            matched_name=matched.name,
            is_treasure_hunt_hint=is_chase,
        )

    def _best_match(self, norm_title: str) -> Casting | None:
        if not norm_title or not self._entries:
            return None

        best_casting: Casting | None = None
        best_score = 0.0

        for casting, norm_casting in self._entries:
            # Prefer exact token containment when casting name has multiple tokens.
            if norm_casting in norm_title and len(norm_casting) >= 4:
                score = 95.0 + min(4.9, len(norm_casting) / 10.0)
            else:
                score = float(fuzz.token_set_ratio(norm_casting, norm_title))
                # Penalize single-token partial matches unless exact token exists.
                if " " not in norm_casting and norm_casting not in norm_title.split():
                    score *= 0.85

            if score >= self.threshold and score > best_score:
                best_score = score
                best_casting = casting

        return best_casting
