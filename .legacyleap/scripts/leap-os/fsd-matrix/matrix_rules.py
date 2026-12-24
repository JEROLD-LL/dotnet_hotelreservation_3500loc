"""Fixed rules of the Functional Dependency Matrix.

Node types, the permitted-pairs table, two-way phrasing, and confidence badges.
Everything here is data the story fixes; nothing is learned or configured per run.
"""

from __future__ import annotations

from typing import Iterable, Optional

CAPABILITY = "capability"
JOURNEY = "journey"
RULE = "rule"
ROLE = "role"
DATA = "data"
INTERFACE = "interface"
NODE_TYPES = (CAPABILITY, JOURNEY, RULE, ROLE, DATA, INTERFACE)

USES = "uses"
REQUIRES = "requires"
ENABLES = "enables"
BLOCKS = "blocks"

# Which FSD section yields which node type. Sections not listed here (Business
# Overview narrative, information flow, glossary) give statements only.
# who_uses_it sits under Business Overview in the editor but is the only place
# the FSD names user roles, so it is the source of Role nodes.
SECTION_NODE_TYPES = {
    "core_business_functions": CAPABILITY,
    "feature_specifications": CAPABILITY,
    "primary_user_journeys": JOURNEY,
    "user_actions_and_outcomes": JOURNEY,
    "business_logic": RULE,
    "validation_rules": RULE,
    "decision_points": RULE,
    "who_uses_it": ROLE,
    "business_data_types": DATA,
    "user_interactions": INTERFACE,
    "external_business_connections": INTERFACE,
}

# relation -> (allowed dependent types, allowed prerequisite types)
PERMITTED = {
    USES: (
        {CAPABILITY, JOURNEY, RULE, ROLE, INTERFACE},
        {CAPABILITY, RULE, DATA, INTERFACE},
    ),
    REQUIRES: (
        {CAPABILITY, JOURNEY, RULE, INTERFACE},
        {CAPABILITY, INTERFACE},
    ),
    ENABLES: (
        {CAPABILITY, RULE, INTERFACE},
        {CAPABILITY, RULE, INTERFACE},
    ),
}
PERMITTED[BLOCKS] = PERMITTED[ENABLES]

# Data-flow participants: who may produce or consume a data entity.
FLOW_PARTICIPANTS = PERMITTED[ENABLES][0]

# (phrase read from the prerequisite/source, phrase read from the dependent/target)
PHRASES = {
    USES: ("Is used by", "Uses"),
    REQUIRES: ("Is required by", "Requires"),
    ENABLES: ("Enables", "Is enabled by"),
    BLOCKS: ("Blocks", "Is blocked by"),
}

# Confidence badges, strongest first. A statement's badge comes from the
# confidence of the code citation on it; a statement without one is H.
BADGES = ("V", "I", "H")
BADGE_THRESHOLDS = (("V", 0.85), ("I", 0.6))


def is_permitted(relation: str, dependent_type: str, prerequisite_type: str) -> bool:
    dependents, prerequisites = PERMITTED[relation]
    return dependent_type in dependents and prerequisite_type in prerequisites


def badge_for(confidence: Optional[float]) -> str:
    if confidence is None:
        return "H"
    for badge, floor in BADGE_THRESHOLDS:
        if confidence >= floor:
            return badge
    return "H"


def weakest_badge(badges: Iterable[str]) -> str:
    ranked = [BADGES.index(badge) for badge in badges]
    return BADGES[max(ranked)] if ranked else "H"
