"""Points systems ("rules") used to score a season.

A Rules object says how many points each finishing position is worth, plus the
extras some eras had: sprint points, a fastest-lap bonus, and "best N results"
(dropped scores). Every analysis scores seasons through these objects, so a
points system is defined in exactly one place.

Presets (any one can be applied to any season):
    p1950s       8,6,4,3,2              + 1 point for fastest lap
    p1961_1990   9,6,4,3,2,1
    p1991_2002   10,6,4,3,2,1
    p2003_2009   10,8,6,5,4,3,2,1
    p2010        25,18,15,12,10,8,6,4,2,1
    official     the real rules of each season (see official_rules)
"""

from dataclasses import dataclass, field

MAX_POSITIONS = 20  #a custom table may score at most this many places


#@dataclass writes __init__, __eq__ and __repr__ for us from the fields below.
#frozen=True: a Rules object cannot be changed after it is made, so it can safely be shared and
#used as a dictionary key (the API caches answers by rules).
@dataclass(frozen=True)
class Rules:
    name: str
    points: tuple                      #points for 1st, 2nd, 3rd, ...
    sprint_points: tuple = ()          #same, for sprint races (empty = sprints score nothing)
    fastest_lap_bonus: int = 0         #extra point(s) for the fastest lap of a race
    fastest_lap_top: int | None = 10   #...only if the driver finished in this top N (None = any finisher)
    best_n: int | None = None          #count only each driver's best N race scores (None = all)
    description: str = field(default="", compare=False)   #text only: two rules with the same points are equal

    def __post_init__(self):
        """Runs right after __init__: tidy the tables and refuse invalid rules."""
        #frozen dataclass: convert lists to tuples so Rules objects are hashable and immutable
        object.__setattr__(self, "points", tuple(float(p) for p in self.points))
        object.__setattr__(self, "sprint_points", tuple(float(p) for p in self.sprint_points))
        validate_table(self.points, "points")
        if self.sprint_points:
            validate_table(self.sprint_points, "sprint_points")
        if self.fastest_lap_bonus < 0:
            raise ValueError("fastest_lap_bonus must not be negative")
        if self.best_n is not None and self.best_n < 1:
            raise ValueError("best_n must be at least 1")

    def to_dict(self):
        """Plain dict, for returning rules from the API as JSON."""
        return {
            "name": self.name, "points": list(self.points), "sprint_points": list(self.sprint_points),
            "fastest_lap_bonus": self.fastest_lap_bonus, "fastest_lap_top": self.fastest_lap_top,
            "best_n": self.best_n, "description": self.description,
        }


def validate_table(table, label):
    """A points table must have 1-20 entries, none negative, never rising
    (a higher place may not be worth less than a lower one)."""
    if not 1 <= len(table) <= MAX_POSITIONS:
        raise ValueError(f"{label} must have between 1 and {MAX_POSITIONS} positions")
    if any(p < 0 for p in table):
        raise ValueError(f"{label} must not contain negative points")
    #zip(table, table[1:]) pairs each place with the next one: (1st, 2nd), (2nd, 3rd), ...
    if any(a < b for a, b in zip(table, table[1:])):
        raise ValueError(f"{label} must not increase from one position to the next")


#---------------------------------------------------------------------------
#Presets
#---------------------------------------------------------------------------
SPRINT_2021 = (3, 2, 1)                       #2021: top 3 of a sprint score
SPRINT_2022 = (8, 7, 6, 5, 4, 3, 2, 1)        #2022 on: top 8 score

#The historical points systems a season can be re-scored with, by name.
PRESETS = {
    "p1950s": Rules("p1950s", (8, 6, 4, 3, 2), fastest_lap_bonus=1, fastest_lap_top=None,
                    description="1950s: top 5 score, +1 for fastest lap"),
    "p1961_1990": Rules("p1961_1990", (9, 6, 4, 3, 2, 1),
                        description="1961-1990: 9 for a win, top 6 score"),
    "p1991_2002": Rules("p1991_2002", (10, 6, 4, 3, 2, 1),
                        description="1991-2002: 10 for a win, top 6 score"),
    "p2003_2009": Rules("p2003_2009", (10, 8, 6, 5, 4, 3, 2, 1),
                        description="2003-2009: 10 for a win, top 8 score"),
    "p2010": Rules("p2010", (25, 18, 15, 12, 10, 8, 6, 4, 2, 1),
                   description="2010-present: 25 for a win, top 10 score"),
}
PRESET_NAMES = list(PRESETS) + ["official"]   #every name the API accepts for ?rules=


def official_rules(season):
    """The real points rules of a season.

    Exact from 1991 (the project's validated scope). Before 1991 this returns
    the era's race table only: dropped scores ("best N results", which changed
    almost every year) and shared drives are not modelled, so pre-1991 seasons
    are approximate.
    """
    #1) The Grand Prix points table of the season's era.
    if season < 1960:
        base = PRESETS["p1950s"]
    elif season == 1960:
        base = Rules("p1960", (8, 6, 4, 3, 2, 1), description="1960: top 6 score")
    elif season <= 1990:
        base = PRESETS["p1961_1990"]
    elif season <= 2002:
        base = PRESETS["p1991_2002"]
    elif season <= 2009:
        base = PRESETS["p2003_2009"]
    else:
        base = PRESETS["p2010"]

    #2) The fastest-lap bonus point (1950-1959 from the era table; 2019-2024 below).
    fastest_lap_bonus, fastest_lap_top = base.fastest_lap_bonus, base.fastest_lap_top
    if 2019 <= season <= 2024:      #1 point for fastest lap, only if finishing in the top 10
        fastest_lap_bonus, fastest_lap_top = 1, 10

    #3) Sprint points, from 2021.
    sprint_points = ()
    if season == 2021:
        sprint_points = SPRINT_2021
    elif season >= 2022:
        sprint_points = SPRINT_2022

    return Rules(f"official {season}", base.points, sprint_points, fastest_lap_bonus,
                 fastest_lap_top, description=f"The real {season} rules")


def get_rules(name, season):
    """Look up rules by preset name; 'official' depends on the season.

    Sprints: a preset applied to a sprint-era season keeps that season's real
    sprint points, so switching presets changes only the Grand Prix table.
    """
    if name == "official":
        return official_rules(season)
    if name not in PRESETS:
        raise KeyError(f"Unknown rules '{name}'. Choose one of: {', '.join(PRESET_NAMES)}")
    preset = PRESETS[name]
    real_sprints = official_rules(season).sprint_points
    return Rules(preset.name, preset.points, real_sprints, preset.fastest_lap_bonus,
                 preset.fastest_lap_top, preset.best_n, preset.description)


def custom_rules(points, sprint_points=(), fastest_lap_bonus=0, fastest_lap_top=10, best_n=None):
    """Rules from a user's own table (e.g. dashboard sliders or the POST endpoint).
    Raises ValueError if the table is invalid; the API turns that into HTTP 422."""
    return Rules("custom", points, sprint_points, fastest_lap_bonus, fastest_lap_top, best_n,
                 description="User-defined points table")
