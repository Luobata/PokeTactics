"""Explicit, versioned opt-in for bounded tactical expedition mechanics.

Stat allocation and battle rules are independent: ``budget_v1`` is a stat mode,
whereas ``tactics_v1`` opts a match into guard and weather teaching and
``tactics_v2`` additionally enables species-bound opening weather abilities.
"""

BASE_RULESET = "base_v1"
TACTICS_RULESET = "tactics_v1"
ABILITIES_RULESET = "tactics_v2"
COUNTERS_RULESET = "tactics_v3"
PACING_RULESET = "tactics_v4"
CURRENT_TACTICS_RULESET = "tactics_v5"
ARENA_RULESET = "arena_v1"
ARENA_DEPTH_RULESET = "arena_v2"
# arena_v3 = arena_v2 depth rules + the mechanism keyword layer (docs/76, 77).
ARENA_KEYWORD_RULESET = "arena_v3"
# arena_v4 = arena_v3 + four-axis panels, signature-as-trait, star-up routes (docs/83).
ARENA_ROUTE_RULESET = "arena_v4"
ARENA_KEYWORD_RULESETS = (ARENA_KEYWORD_RULESET, ARENA_ROUTE_RULESET)
ARENA_DEPTH_RULESETS = (ARENA_DEPTH_RULESET, ARENA_KEYWORD_RULESET, ARENA_ROUTE_RULESET)
ARENA_RULESETS = (ARENA_RULESET, ARENA_DEPTH_RULESET, ARENA_KEYWORD_RULESET, ARENA_ROUTE_RULESET)


def is_arena(value):
    return value in ARENA_RULESETS


def is_depth(value):
    return value in ARENA_DEPTH_RULESETS


def is_keywords(value):
    return value in ARENA_KEYWORD_RULESETS


def is_routes(value):
    return value == ARENA_ROUTE_RULESET


def validate_ruleset(value):
    if not isinstance(value, str) or value not in (BASE_RULESET, TACTICS_RULESET, ABILITIES_RULESET,
                                                COUNTERS_RULESET, PACING_RULESET, CURRENT_TACTICS_RULESET, *ARENA_RULESETS):
        raise ValueError("unknown battle ruleset")
    return value


def enabled(value):
    return validate_ruleset(value) not in (BASE_RULESET, *ARENA_RULESETS)


def entry_abilities_enabled(value):
    return validate_ruleset(value) in (ABILITIES_RULESET, COUNTERS_RULESET, PACING_RULESET, CURRENT_TACTICS_RULESET)


def counters_enabled(value):
    return validate_ruleset(value) in (COUNTERS_RULESET, PACING_RULESET, CURRENT_TACTICS_RULESET, *ARENA_RULESETS)


def pacing_enabled(value):
    return validate_ruleset(value) in (PACING_RULESET, CURRENT_TACTICS_RULESET)


def evolution_choices_enabled(value):
    return validate_ruleset(value) == CURRENT_TACTICS_RULESET


def validate_team(value, count, ruleset=BASE_RULESET):
    """Validate local-index selections without choosing a replacement source.

    Learning and deployed geometry require battle units and are checked by
    Battle after deployment. Return fresh dictionaries, never the caller's data.
    """
    active = enabled(ruleset)
    if value is None:
        return {"guard": None, "weather": None}
    if not isinstance(value, dict) or set(value) - {"guard", "weather"}:
        raise ValueError("tactics must contain only guard and weather selections")
    result = {"guard": None, "weather": None}
    for kind, fields in (("guard", {"source", "target"}), ("weather", {"source"})):
        selection = value.get(kind)
        if selection is None:
            continue
        if not active:
            raise ValueError("tactical selections require a tactical ruleset")
        if not isinstance(selection, dict) or set(selection) != fields:
            raise ValueError("invalid " + kind + " selection")
        if any(type(index) is not int or not 0 <= index < count
               for index in selection.values()):
            raise ValueError("tactical selections must reference deployed local indices")
        if kind == "guard" and selection["source"] == selection["target"]:
            raise ValueError("a guard must protect another unit")
        result[kind] = dict(selection)
    return result
