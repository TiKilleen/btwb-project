import logging
import re

logger = logging.getLogger(__name__)

# Inline cruft BTWB includes in movement text that we don't want on the poster.
_NOISE_PHRASES = [", pick load", ", rx+", ", scale as needed", ", modify as needed"]

# BTWB inserts these as visual separators between parts of a workout description
# (e.g. "Run, 1200 m\n-- then --\n100 Thrusters..."); drop them as their own line.
_SEPARATOR_LINE = re.compile(r"^-+\s*(then|and)?\s*-+$", re.IGNORECASE)

# "3 rounds for quality of:" -> "3 rounds for quality:" -- BTWB's scheme-line
# phrasing always trails with "of" before the colon; drop it for a tighter read.
_TRAILING_OF = re.compile(r"\s+of:\s*$", re.IGNORECASE)

# "Complete as many rounds as possible in 12 mins of:" -> "AMRAP-12:" -- BTWB
# always spells this scheme out (with the same trailing "of:" as other scheme
# lines), but every CrossFitter reads it as AMRAP.
_AMRAP = re.compile(
    r"^(?:complete\s+)?as\s+many\s+(?:rounds|reps)\s+as\s+possible\s+in\s+(\d+)\s*min(?:ute)?s?(?:\s+of)?\s*:?\s*$",
    re.IGNORECASE,
)

# Whole lines BTWB sometimes includes that don't add anything on a poster --
# dropped entirely rather than cleaned, since there's nothing to keep.
# Weightlifting rest instructions show up in several different phrasings
# ("Rest as needed between sets.", "Rest 1:30 between sets.") -- match the
# shape rather than one exact phrase so any of them get dropped.
_IGNORED_LINES = re.compile(
    r"^(?:use the heaviest weight you can for each set|rest\s+.*\bbetween sets"
    r"|only (?:include|log) the heaviest\b.*\bsets prior to it)\.?$",
    re.IGNORECASE,
)

# "For each AMRAP, restart from 0." / "For each cycle restart the AMRAP." --
# scoring housekeeping, not part of the workout. Catches the forms written
# without a full stop, which _drop_instructions would let through.
_RESTART_NOTE = re.compile(
    r"^(?:for each (?:amrap|cycle),?\s+(?:restart the amrap|(?:restart|start back|start over)(?: (?:at|from) (?:0|zero))?)"
    r"|(?:(?:your\s+)?(?:score|reps|count)\s+)?(?:restarts?|starts? (?:back|over))(?: (?:at|from) (?:0|zero))?"
    r" (?:for|on|with) each (?:amrap|cycle))\.?$",
    re.IGNORECASE,
)

# "Record your best Squat Snatch 1 rep max lift." -- BTWB's logging
# instruction stands in for the whole strength piece on a max-out day. Rebuild
# it as the lift followed by the scheme, like any other weightlifting entry.
_REP_MAX = re.compile(
    r"^(?:record|log) your best\s+(.+?)\s+(\d+)\s*rep max(?: lift)?\.?$",
    re.IGNORECASE,
)

# How a sentence has to start to count as format rather than instruction.
_FORMAT_SENTENCE = re.compile(
    r"^(?:\d|rest\b|time cap\b|every\b|emom\b|amrap\b|tabata\b"
    r"|for (?:time|max|total|load|reps|quality|calories)\b)",
    re.IGNORECASE,
)

_BUY_IN_WORDS = re.compile(r"\b(?:buy[\s-]?in|cash[\s-]?out)\b", re.IGNORECASE)

# "Overhead Squat 3-3-3-3-3" -> ["Overhead Squat", "3-3-3-3-3"] -- a
# weightlifting scheme is really two distinct pieces of information (the
# lift, and the sets/reps breakdown). Splitting them onto separate lines
# lets the poster's existing header/body line styling show the movement
# name in black and the scheme underneath it in red, same as every other
# section already separates its header from its detail, instead of both
# packed into one black header line.
_LIFT_SCHEME = re.compile(r"^([A-Za-z][A-Za-z\s'-]*?)\s+(\d+(?:-\d+)+)$")

# "Run, 800m" -> "800M Run" -- CrossFitters read distance-based movements
# lead-with-the-number, matching how every other rep scheme on the poster
# already reads ("100 Kettlebell Swings", not "Kettlebell Swings, 100").
# Restricted to actual distance units (not "lbs"/"kg") so weighted
# movements like "Deadlift, 225 lbs" are left alone.
_DISTANCE_MOVEMENT = re.compile(
    r"^([A-Za-z][A-Za-z\s'-]*?),\s*(\d+(?:\.\d+)?)\s*(meters?|kilometers?|miles?|yards?|feet|m|km|mi|ft|yd)\.?$",
    re.IGNORECASE,
)
# Short abbreviations sit flush against the number ("800M"); spelled-out
# units get a space ("1 Mile") since "1Mile" reads as a typo, not a unit.
_SHORT_DISTANCE_UNITS = {"m", "km", "mi", "ft", "yd"}

# "5 Power Cleans, 135/95 lbs" -> "5 Power Cleans", "15 Box Jump Overs,
# 24/20 in" -> "15 Box Jump Overs" -- specific prescribed loads and box/
# dimension heights are set by the coach and don't need to be broadcast on
# the poster, same spirit as already dropping ", pick load" etc. Only
# matches a trailing weight/dimension spec, not other comma-suffixed detail
# like ", 30 secs" (a hold duration is part of the movement, not a loading
# detail) or ", 24/20 in" mid-line.
_LOAD_SPEC = re.compile(
    r",\s*\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?\s*(?:lbs?|kgs?|#|in(?:ches?)?|cm|ft|feet)\.?$",
    re.IGNORECASE,
)


# "Any Machine, 1:30" -> "1:30 Any Machine" -- same lead-with-the-number
# convention as distances, for timed intervals written as m:ss.
_TIME_MOVEMENT = re.compile(r"^([A-Za-z][A-Za-z\s'-]*?),\s*(\d+:\d{2})\.?$")


# "Handstand Hold, 45 secs" -> ":45 Handstand Hold" -- holds read like a
# clock, seconds-first. 60+ seconds becomes m:ss ("90 secs" -> "1:30"),
# since ":90" isn't how anyone writes a time.
_SECONDS_MOVEMENT = re.compile(r"^([A-Za-z][A-Za-z\s'-]*?),\s*(\d+)\s*(?:secs?|seconds?)\.?$", re.IGNORECASE)


def _seconds_as_clock(total_seconds):
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes}:{seconds:02d}" if minutes else f":{seconds:02d}"


# "1x [ 2 Strict Press + 3 Push Press + 4 Push Jerks ]" -- BTWB writes a
# complex as one of these per set, so four sets repeat the whole thing four
# times. The group captures are the per-set repeat count and the contents.
_COMPLEX_SET = re.compile(r"^(\d+)\s*x\s*\[\s*(.+?)\s*\]$", re.IGNORECASE)


def _collapse_complex(sets):
    """
    sets is a list of (repeats, contents) for consecutive complex lines. When
    every set is the same, say how many sets once and list one movement per
    line; when they differ, keep one line per set so no reps are lost.
    """
    if len(set(sets)) == 1:
        repeats, contents = sets[0]
        times = f"{repeats}x " if repeats != "1" else ""
        if len(sets) > 1:
            header = f"{len(sets)} sets of {times}the complex:"
        else:
            header = f"{times}complex:"
        return [header] + [_clean_movement_line(part) for part in re.split(r"\s+\+\s+", contents)]
    return ["Complex:"] + [
        contents if repeats == "1" else f"{repeats}x {contents}" for repeats, contents in sets
    ]


def _clean_movement_line(line):
    line = line.strip()
    amrap_match = _AMRAP.match(line)
    if amrap_match:
        return f"AMRAP-{amrap_match.group(1)}:"
    # Noise phrases come out first: ", pick load" sitting between a movement
    # and its distance ("Carry, pick load, 100 m") would otherwise stop the
    # reorder rules below from matching at all.
    for phrase in _NOISE_PHRASES:
        line = re.sub(re.escape(phrase), "", line, flags=re.IGNORECASE)
    line = line.strip()
    distance_match = _DISTANCE_MOVEMENT.match(line)
    if distance_match:
        movement, number, unit = distance_match.groups()
        unit_sep = "" if unit.lower() in _SHORT_DISTANCE_UNITS else " "
        line = f"{number}{unit_sep}{unit} {movement.strip()}"
    time_match = _TIME_MOVEMENT.match(line)
    if time_match:
        movement, time_value = time_match.groups()
        line = f"{time_value} {movement.strip()}"
    seconds_match = _SECONDS_MOVEMENT.match(line)
    if seconds_match:
        movement, seconds = seconds_match.groups()
        line = f"{_seconds_as_clock(int(seconds))} {movement.strip()}"
    line = _LOAD_SPEC.sub("", line)
    line = _TRAILING_OF.sub(":", line)
    return line.strip().strip(",").strip()


def _drop_instructions(lines):
    """
    The poster shows movements and format, not how the workout runs. BTWB's
    movement and scheme lines don't end in a full stop, so a line that does is
    a sentence (joined to any lines before it that ended in a comma). Keep it
    only if it reads as format, such as a rest period.
    """
    kept, carried = [], []
    for line in lines:
        if line.endswith(","):
            carried.append(line)
        elif line.endswith("."):
            sentence = " ".join(carried + [line])
            carried = []
            if _FORMAT_SENTENCE.match(sentence) or _REP_MAX.match(sentence):
                kept.append(sentence)
        else:
            kept.extend(carried + [line])
            carried = []
    return kept + carried


def _label_buy_in_and_cash_out(lines):
    """
    A workout in three parts, split by BTWB's "-- then --" separators, whose
    first and last parts are each a single movement is a buy-in, the main
    work, and a cashout. BTWB has no notion of either, and without labels the
    cashout reads as one more movement of the middle part's rounds.
    """
    parts = [[]]
    for line in lines:
        if _SEPARATOR_LINE.match(line):
            parts.append([])
        else:
            parts[-1].append(line)
    if len(parts) != 3 or any(_BUY_IN_WORDS.search(line) for line in lines):
        return lines

    first, middle, last = parts
    time_cap = [line for line in last if line.lower().startswith("time cap")]
    last = [line for line in last if line not in time_cap]
    if len(first) == 0 or len(last) != 1 or len(middle) < 2:
        return lines

    headers, buy_in, cash_out = first[:-1], first[-1], last[0]
    if not all(line.endswith(":") for line in headers):
        return lines
    if any(line.endswith(":") or line.lower().startswith("rest") for line in (buy_in, cash_out)):
        return lines

    return headers + ["Buy-In:", buy_in] + middle + ["Cashout:", cash_out] + time_cap


def _movements_from_description(description):
    lines = [
        line
        for line in (raw_line.strip() for raw_line in description.split("\n"))
        if line and not _IGNORED_LINES.match(line) and not _RESTART_NOTE.match(line)
    ]
    movements = []
    complex_sets = []
    for line in _label_buy_in_and_cash_out(_drop_instructions(lines)):
        if _SEPARATOR_LINE.match(line):
            continue
        cleaned = _clean_movement_line(line)
        if not cleaned:
            continue
        complex_match = _COMPLEX_SET.match(cleaned)
        if complex_match:
            complex_sets.append(complex_match.groups())
            continue
        if complex_sets:
            movements.extend(_collapse_complex(complex_sets))
            complex_sets = []
        rep_max_match = _REP_MAX.match(cleaned)
        lift_match = _LIFT_SCHEME.match(cleaned)
        if rep_max_match:
            movements.append(rep_max_match.group(1))
            movements.append(f"{rep_max_match.group(2)} Rep Max")
        elif lift_match:
            movements.append(lift_match.group(1).strip())
            movements.append(lift_match.group(2).strip())
        else:
            movements.append(cleaned)
    if complex_sets:
        movements.extend(_collapse_complex(complex_sets))
    return movements


def _hero_wod_name(entry):
    """
    BTWB's wod_title is always a generic section label ("CSC WOD"), but
    workout_name is a verbose restatement of the movements for a regular
    workout (e.g. "Power Snatch 1-1-1-1-1, rest 1:30") vs. just the actual
    name for a benchmark/hero WOD (e.g. "Randy") -- a single word is a
    reliable signal it's a real name worth showing, not a description.
    """
    name = ((entry.get("workout") or {}).get("workout_name") or "").strip()
    return name if name and len(name.split()) == 1 else None


def map_wod_json_to_workouts(raw_json):
    """
    Turn BTWB's raw webwidget JSON into the [{"title": ..., "movements": [...]}]
    shape the poster renderer expects. Returns [] for a rest day (no entries).
    """
    wodsets = raw_json.get("wodsets") or []
    if not wodsets:
        return []

    entries = wodsets[0].get("entries") or []
    workouts = []
    for entry in entries:
        title = entry.get("wod_title") or "WOD"
        description = (entry.get("workout") or {}).get("workout_description", "")
        movements = _movements_from_description(description)

        hero_name = _hero_wod_name(entry)
        if hero_name:
            # Hero WODs come with a memorial bio trailing the actual
            # movements, starting with the honoree's full name -- drop it,
            # and use the real name as the section title instead of the
            # generic "CSC WOD" label every entry otherwise gets.
            movements = [m for m in movements if not m.lower().startswith(hero_name.lower())]
            title = f'"{hero_name}"'

        if not movements:
            continue
        workouts.append({"title": title, "movements": movements})

    return workouts


def get_fallback_wod(date_str):
    """
    Generic, clearly-labeled placeholder used when the BTWB fetch fails or
    returns nothing unexpected. Deliberately not disguised as a real workout,
    so a fallback poster is obviously a fallback poster if it ever gets seen.
    """
    logger.warning("FALLBACK WOD DATA IN USE for %s -- BTWB fetch failed or returned nothing", date_str)
    return {
        "date": date_str,
        "workouts": [
            {
                "title": "CSC WOD",
                "movements": [
                    "PLACEHOLDER - BTWB DATA UNAVAILABLE",
                    "This is fallback content, not today's real workout.",
                ],
            }
        ],
    }
