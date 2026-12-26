import io
import logging
import os
import re
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

CLASS_SCHEDULE = {
    "Monday": ["6AM", "9:30AM", "4:15PM", "5:30PM", "6:30PM"],
    "Tuesday": ["6AM", "9:30AM", "4:15PM", "5:30PM"],
    "Wednesday": ["6AM", "9:30AM", "4:15PM", "5:30PM", "6:30PM"],
    "Thursday": ["6AM", "9:30AM", "4:15PM", "5:30PM"],
    "Friday": ["6AM", "9:30AM", "4:15PM", "5:30PM"],
    "Saturday": ["8AM", "9AM"],
    "Sunday": ["10AM"],
}

# Always-true weekly rules: these days always run the same named WOD, shown
# as its own line directly above the class times.
DAY_LABELS = {
    "Saturday": "ENDURANCE WOD",
    "Sunday": "SUNDAY PUMP SWEAT WOD",
}

FONT_PATH = "fonts/Anton-Regular.ttf"
LOGO_PATH = "csc_logo.jpg"

# Matches the logo's actual red (most common pixel value sampled directly
# from csc_logo.jpg) rather than pure #FF0000, which reads brighter/more
# orange next to it.
BRAND_RED = "#CB2229"


# A number followed by one of these is a single value ("100 M", "45 SECS") --
# wrapping must never put the number at the end of one row and the unit alone
# on the next.
_VALUE_UNITS = {"M", "KM", "MI", "FT", "YD", "LB", "LBS", "KG", "CM", "CAL", "CALS", "SEC", "SECS", "MIN", "MINS"}
_NUMERIC_TOKEN = re.compile(r"^\d[\d:./-]*$")


def _bind_values(words):
    tokens = []
    for word in words:
        if tokens and word.upper().strip(".,;:") in _VALUE_UNITS and _NUMERIC_TOKEN.match(tokens[-1]):
            tokens[-1] = f"{tokens[-1]} {word}"
        else:
            tokens.append(word)
    return tokens


def wrap_text(draw, text, font, max_width):
    words = _bind_values(text.split())
    lines = []
    current_line = ""

    for word in words:
        test_line = current_line + " " + word if current_line else word
        if draw.textlength(test_line, font=font) <= max_width:
            current_line = test_line
        else:
            lines.append(current_line)
            current_line = word
    if current_line:
        lines.append(current_line)

    return lines


# Applied only when a line is too wide to fit on one row as written -- a line
# that fits keeps the full word, so "Kettlebell" and "KB" never mix on a
# poster unless length actually forced it.
_ABBREVIATIONS = ((re.compile(r"\bKETTLEBELLS?\b"), "KB"),)


def _wrap_line(draw, text, font, max_width):
    text = text.upper()
    if draw.textlength(text, font=font) > max_width:
        for pattern, short in _ABBREVIATIONS:
            text = pattern.sub(short, text)
    return wrap_text(draw, text, font, max_width)


def _is_header_line(index, text):
    # The first line of a section is its header; so is any later line ending
    # in a colon ("then in the remaining time, AMRAP:") -- it introduces what
    # follows rather than being a movement itself.
    return index == 0 or text.rstrip().endswith(":")


def _load_font(size):
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except OSError:
        logger.warning("Could not load %s, falling back to default font", FONT_PATH)
        return ImageFont.load_default()


# A font's raw ascent+descent metrics include more built-in leading than
# Anton's glyphs actually need for legible spacing -- packing lines to 88%
# of that frees real vertical room on content-heavy days without touching
# font size or risking glyphs actually touching.
_LINE_HEIGHT_FACTOR = 0.88

# Fixed gap after each movement (before the next one starts) -- kept small
# and separate from _LINE_HEIGHT_FACTOR since this is deliberate breathing
# room between distinct movements, not font leading.
MOVEMENT_GAP = 8

# Gap after a section's title, before its first movement -- deliberately
# bigger than MOVEMENT_GAP since a title is a different kind of break than
# movement-to-movement.
TITLE_GAP = 15

# Least distance between the last line of one section and the first line of
# the next (measured center to center), so the divider never touches text.
MIN_SECTION_GAP = 110


def _line_height(font):
    # Different font families have very different ascent/descent proportions
    # at the same nominal size -- a fixed offset from font_size overlaps for
    # tall-glyph fonts. Measure the font's actual metrics instead.
    try:
        ascent, descent = font.getmetrics()
        return int((ascent + descent) * _LINE_HEIGHT_FACTOR)
    except AttributeError:
        return 30


def _is_csc_wod(workout):
    title_lower = workout["title"].lower()
    return (
        title_lower == "csc wod"
        or title_lower == "csc strength"
        or "pump" in title_lower
        or "ewod" in title_lower
    )


# How much bigger a section's "header line" reads than its body text --
# applies uniformly whether that header is an actual title (drawn via
# section_title_font) or a CSC WOD/Strength section's first movement line
# standing in for one (e.g. "Power Snatch 3-3-3"). Both are the same
# semantic role and should look it.
TITLE_SIZE_OFFSET = 8


def _fit_font_size(draw, movements, title, max_content_height, max_text_width, start_size=54, min_size=20):
    """
    title is the section's real title text if one will be drawn, or None if
    it's suppressed (CSC WOD/Strength sections) -- wrapped and measured at
    each candidate font size just like movements, since a long title (e.g.
    a hero WOD's full name) can wrap to multiple lines same as any other
    text, and needs to be sized for rather than assumed to always be one
    line.
    """
    font_size = start_size
    while font_size > min_size:
        test_font = _load_font(font_size)
        test_header_font = _load_font(font_size + TITLE_SIZE_OFFSET)
        test_content_height = 0
        if title is not None:
            wrapped_title = _wrap_line(draw, title, test_header_font, max_text_width)
            test_content_height += len(wrapped_title) * _line_height(test_header_font) + TITLE_GAP
        for idx, move in enumerate(movements):
            font_for_line = test_header_font if _is_header_line(idx, move) else test_font
            wrapped = _wrap_line(draw, move, font_for_line, max_text_width)
            test_content_height += len(wrapped) * _line_height(font_for_line) + MOVEMENT_GAP
            if idx > 0 and _is_header_line(idx, move):
                test_content_height += TITLE_GAP - MOVEMENT_GAP
        if test_content_height <= max_content_height:
            return font_size
        font_size -= 2
    return font_size


def generate_image(wod_data):
    """
    Render the 1080x1920 story-format WOD poster. Handles multiple workouts
    per day (equal vertical split with a separator line). The first movement
    line of every section (BTWB's rep/round scheme sentence, e.g. "4 rounds
    for time:") always renders as a black header line at title size, since
    it's structurally part of the header, not a real movement -- separately,
    CSC WOD / CSC Strength / Pump / eWOD titled sections suppress their
    (redundant) real title entirely.
    """
    img = Image.new("RGB", (1080, 1920), color="white")
    draw = ImageDraw.Draw(img)

    title_font = _load_font(54)
    header_font = _load_font(50)

    center_x = 540
    # The border's inner edge sits at y=50; the footer text at the bottom
    # sits about 19px above the border's inner edge there, so starting the
    # logo at the same ~19px gap (rather than the old fixed y=150, which
    # left a lopsided ~100px of empty space up top) keeps top and bottom
    # margins visually matched and gives the workout content that reclaimed
    # space to work with.
    y = 70

    border_padding = 20
    border_thickness = 30
    draw.rectangle(
        [(border_padding, border_padding), (1080 - border_padding, 1920 - border_padding)],
        outline="black",
        width=border_thickness,
    )

    try:
        logo = Image.open(LOGO_PATH).convert("RGBA")
        logo_width = 820
        logo_ratio = logo_width / logo.width
        logo_height = int(logo.height * logo_ratio)
        logo = logo.resize((logo_width, logo_height))
        logo_x = int((1080 - logo_width) / 2)
        img.paste(logo, (logo_x, y), logo)
        y += logo_height + 5
    except Exception:
        logger.exception("Could not load logo, falling back to text")
        draw.text((center_x, y), "CSC", font=title_font, fill=BRAND_RED, anchor="mm")
        y += 100

    try:
        selected_date = datetime.strptime(wod_data["date"], "%Y-%m-%d")
    except Exception:
        selected_date = datetime.today()

    weekday = selected_date.strftime("%A")

    day_label = DAY_LABELS.get(weekday)
    if day_label:
        draw.text((center_x, y), day_label, font=header_font, fill="black", anchor="mm")
        y += 55

    schedule_list = CLASS_SCHEDULE.get(weekday, [])
    schedule_text = " // ".join(schedule_list) if schedule_list else "No Classes Today"
    draw.text((center_x, y), schedule_text, font=header_font, fill="black", anchor="mm")
    y += 65

    workouts = wod_data.get("workouts", [])
    num_workouts = len(workouts)

    if num_workouts == 0:
        draw.text((center_x, y + 400), "No WOD Found", font=title_font, fill=BRAND_RED, anchor="mm")
        img_io = io.BytesIO()
        img.save(img_io, "PNG")
        img_io.seek(0)
        return img_io

    footer_height = 100
    available_height = 1800 - y - footer_height
    max_text_width = 900

    # Pass 1: every section must render at the same font size, so fit each
    # workout independently first and use the smallest size any of them
    # needs -- mismatched sizes across sections on the same poster look
    # inconsistent, even though each one individually "fits". The height
    # budget each section gets to fit into is proportional to how much
    # content it actually has (movement count, plus its own title line if
    # one is shown), not an equal split -- otherwise a short section and a
    # long section get squeezed into the same slot, and the whole poster's
    # font size ends up dictated by the longest section even though a
    # shorter one had plenty of room to spare.
    is_csc_wod_flags = [_is_csc_wod(w) for w in workouts]
    # A suppressed (CSC WOD/Strength) section has no title line at all; a
    # real title is weighted by roughly how many lines it's likely to wrap
    # to (character count / 25 is a rough estimate, not exact -- the actual
    # fit below re-measures the real wrap at each candidate font size, this
    # just needs to be in the right ballpark so a section with an unusually
    # long title, like a hero WOD's full name, isn't shortchanged on space).
    titles = [None if is_csc else workout["title"] for workout, is_csc in zip(workouts, is_csc_wod_flags)]
    content_weights = [
        len(workout["movements"]) + (0 if title is None else max(1, len(title) // 25))
        for workout, title in zip(workouts, titles)
    ]
    total_weight = sum(content_weights)
    equal_share = available_height // num_workouts
    workout_budgets = [
        max(int(available_height * (weight / total_weight)), equal_share // 3)
        for weight in content_weights
    ]
    uniform_font_size = min(
        _fit_font_size(draw, workout["movements"], titles[i], workout_budgets[i] - 40, max_text_width)
        for i, workout in enumerate(workouts)
    )

    movement_font = _load_font(uniform_font_size)
    line_height = _line_height(movement_font)
    # Section headers shrink alongside the body text instead of staying
    # frozen at a fixed size -- applies both to real titles and to a CSC
    # WOD/Strength section's first movement line standing in for one.
    section_title_font = _load_font(uniform_font_size + TITLE_SIZE_OFFSET)
    header_line_height = _line_height(section_title_font)

    # Pass 2: render every section at that shared size. Space is allocated
    # by each section's actual content height, not an equal fixed slot per
    # workout -- otherwise a short section and a long section leave very
    # different amounts of whitespace around their slot, and a separator
    # line drawn at a fixed slot boundary ends up sitting closer to one
    # section's content than the other's instead of centered in the visual
    # gap between them. Pass 1's per-section budgets are proportional to
    # content but still sum to available_height (modulo the small floor
    # applied to near-empty sections), so the total is expected to fit.
    # Content height is measured from the first line's center to the last
    # line's center (matching how each line is actually drawn, anchor="mm")
    # -- not "one line-height past the last line," which would double-count
    # a step that never happens and push everything below a section further
    # away from it than everything above the next one.
    def _section_span(title, movements):
        span = 0
        prior_line_height = None
        if title is not None:
            wrapped_title = _wrap_line(draw, title, section_title_font, max_text_width)
            span += (len(wrapped_title) - 1) * header_line_height
            prior_line_height = header_line_height
        for move_index, move in enumerate(movements):
            is_header_line = _is_header_line(move_index, move)
            font_for_line = section_title_font if is_header_line else movement_font
            line_height_for_line = header_line_height if is_header_line else line_height
            wrapped = _wrap_line(draw, move, font_for_line, max_text_width)
            if prior_line_height is not None:
                starts_block = (title is not None and move_index == 0) or (move_index > 0 and is_header_line)
                gap = TITLE_GAP if starts_block else MOVEMENT_GAP
                span += prior_line_height + gap
            span += (len(wrapped) - 1) * line_height_for_line
            prior_line_height = line_height_for_line
        return span

    final_content_heights = [_section_span(titles[i], w["movements"]) for i, w in enumerate(workouts)]

    # A tall day can fit its sections individually yet leave no room between
    # them; step the font down until the divider has space.
    while (
        num_workouts > 1
        and uniform_font_size > 20
        and available_height - sum(final_content_heights) < MIN_SECTION_GAP * (num_workouts + 1)
    ):
        uniform_font_size -= 2
        movement_font = _load_font(uniform_font_size)
        line_height = _line_height(movement_font)
        section_title_font = _load_font(uniform_font_size + TITLE_SIZE_OFFSET)
        header_line_height = _line_height(section_title_font)
        final_content_heights = [_section_span(titles[i], w["movements"]) for i, w in enumerate(workouts)]

    total_content_height = sum(final_content_heights)
    gap = max((available_height - total_content_height) // (num_workouts + 1), 0)

    current_y = y + gap
    for i, workout in enumerate(workouts):
        is_csc_wod = is_csc_wod_flags[i]
        movements = workout["movements"]

        if not is_csc_wod:
            wrapped_title = _wrap_line(draw, workout["title"], section_title_font, max_text_width)
            for line_index, line in enumerate(wrapped_title):
                draw.text((center_x, current_y), line, font=section_title_font, fill="black", anchor="mm")
                if line_index < len(wrapped_title) - 1:
                    current_y += header_line_height
            current_y += header_line_height + TITLE_GAP

        for move_index, move in enumerate(movements):
            is_header_line = _is_header_line(move_index, move)
            is_last_movement = move_index == len(movements) - 1
            text_color = "black" if is_header_line else BRAND_RED
            font_for_line = section_title_font if is_header_line else movement_font
            line_height_for_line = header_line_height if is_header_line else line_height
            wrapped_lines = _wrap_line(draw, move, font_for_line, max_text_width)
            for line_index, line in enumerate(wrapped_lines):
                draw.text((center_x, current_y), line, font=font_for_line, fill=text_color, anchor="mm")
                if line_index < len(wrapped_lines) - 1:
                    current_y += line_height_for_line
            if not is_last_movement:
                next_starts_block = _is_header_line(move_index + 1, movements[move_index + 1])
                current_y += line_height_for_line + (TITLE_GAP if next_starts_block else MOVEMENT_GAP)

        if i < num_workouts - 1:
            line_y = current_y + gap // 2
            draw.line([(center_x - 400, line_y), (center_x + 400, line_y)], fill="gray", width=2)
            current_y += gap

    try:
        wod_date = datetime.strptime(wod_data["date"], "%Y-%m-%d")
        footer_text = f"WORKOUT OF THE DAY {wod_date.strftime('%B %d, %Y')}".upper()
    except Exception:
        footer_text = f"WORKOUT OF THE DAY {wod_data['date']}".upper()

    footer_y = 1815
    footer_font = _load_font(48)
    available_width = 1080 - (border_padding * 2) - 20
    text_width = draw.textlength(footer_text, font=footer_font)
    if text_width > available_width:
        scale_factor = available_width / text_width
        footer_font = _load_font(int(48 * scale_factor))

    draw.text((center_x, footer_y), footer_text, font=footer_font, fill="black", anchor="mm")

    img_io = io.BytesIO()
    img.save(img_io, "PNG")
    img_io.seek(0)
    return img_io
