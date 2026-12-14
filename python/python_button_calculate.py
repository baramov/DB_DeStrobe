import nuke
import math
import bisect
import textwrap
import contextlib

STRENGTH_RANGE = (1, 50)
TRANSITION_RANGE = (0.01, 0.50)
TRANSITION_ZONE_MIN = 2
REVERSAL_MIN_FRAMES = 5
MOTION_EPS = 1e-6
SHORT_TRACK_WARN = 10
INFO_WIDTH = 50
RETIMER_CLASSES = ('Kronos', 'OFlow2')

K_LOOKUP = 'lookup_curve'
K_ORIG = 'original_curve'
K_SMOOTH = 'smoothed_curve'
K_INFO = 'info_text'
K_STRENGTH = 'smooth_strength'
K_TRANS = 'transition_ratio'

K_TRACK_TRANSLATE = 'translate'

K_RETIME_TIMING = 'timing2'
K_RETIME_FIRST = 'input.first'
K_RETIME_LAST = 'input.last'
K_RETIME_FRAME = 'timingFrame2'
V_TIMING_FRAME = 'Frame'

REQUIRED_KNOBS = (K_LOOKUP, K_ORIG, K_SMOOTH, K_INFO, K_STRENGTH, K_TRANS)


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))


def _missing_knobs(gizmo):
    available = gizmo.knobs()
    return [name for name in REQUIRED_KNOBS if name not in available]


def _join_warnings(messages):
    return "<br>".join([m for m in messages if m])


def _wrap_info(text):
    parts = []
    for segment in text.split("<br>"):
        segment = segment.strip()
        if not segment:
            parts.append("")
            continue
        wrapped = textwrap.wrap(segment, width=INFO_WIDTH,
                                break_long_words=False,
                                break_on_hyphens=False)
        parts.extend(wrapped if wrapped else [""])
    return "<br>".join(parts)


def _format_info(stats, warning_msg):
    parts = []
    for label, value in stats:
        for piece in _wrap_info("%s: %s" % (label, value)).split("<br>"):
            parts.append("<font size=3>%s</font>" % piece)
    html = "<br>".join(parts)

    if warning_msg:
        warn_parts = ["<font size=3 color=yellow><b>WARNING:</b></font>"]
        for piece in _wrap_info(warning_msg).split("<br>"):
            if piece:
                warn_parts.append(
                    "<font size=3 color=yellow><b>%s</b></font>" % piece)
            else:
                warn_parts.append("")
        html += "<br><br>" + "<br>".join(warn_parts)

    return html


def _force_linear(knob, indices=None):
    targets = indices if indices is not None else (0,)
    for index in targets:
        curve = knob.animation(index)
        if curve is None:
            continue
        for key in curve.keys():
            key.interpolation = nuke.LINEAR


@contextlib.contextmanager
def _curve_write(knob, first, last, indices=None):
    targets = (None,) if indices is None else indices
    current = nuke.frame()
    stray = not (first <= current <= last)
    can_remove = hasattr(knob, 'removeKeyAt')
    parked = stray and not can_remove

    if parked:
        nuke.frame(first)
    try:
        for index in targets:
            if index is None:
                knob.clearAnimated()
                knob.setAnimated()
            else:
                knob.clearAnimated(index)
                knob.setAnimated(index)

        yield

        _force_linear(knob, indices)

        if stray and can_remove:
            for index in targets:
                if index is None:
                    knob.removeKeyAt(current)
                else:
                    knob.removeKeyAt(current, index)
    finally:
        if parked:
            nuke.frame(current)


def _write_scalar_curve(knob, pairs, first, last):
    with _curve_write(knob, first, last):
        for frame, value in pairs:
            knob.setValueAt(value, frame)


def _write_xy_curve(knob, triples, first, last):
    with _curve_write(knob, first, last, indices=(0, 1)):
        for x, y, frame in triples:
            knob.setValueAt(x, frame, 0)
            knob.setValueAt(y, frame, 1)


def _iter_retimers(gizmo):
    for node in gizmo.nodes():
        if node.Class() in RETIMER_CLASSES:
            yield node


def get_sequence_range(gizmo):
    source = gizmo.input(0)
    if source is None:
        return None, None, "No image connected to input 0."

    try:
        first = int(source.firstFrame())
        last = int(source.lastFrame())
    except Exception as exc:
        return None, None, "Cannot read frame range from input 0: %s" % exc

    if first > last:
        return None, None, "Input 0 frame range is empty."

    return first, last, None


def get_tracker_data(tracker_node):
    if tracker_node is None:
        return None, "", "No tracker connected to input 1."

    node_class = tracker_node.Class()
    if not node_class.startswith('Tracker'):
        return None, "", "Input 1 must be a Tracker node, got %s." % node_class

    if K_TRACK_TRANSLATE not in tracker_node.knobs():
        return None, "", "Tracker node missing '%s' knob." % K_TRACK_TRANSLATE

    translate_knob = tracker_node[K_TRACK_TRANSLATE]
    if translate_knob.arraySize() != 2:
        return None, "", "Tracker '%s' must have 2 fields." % K_TRACK_TRANSLATE

    first_frames = []
    last_frames = []
    for index in (0, 1):
        curve = translate_knob.animation(index)
        if curve is None:
            continue
        keys = curve.keys()
        if not keys:
            continue
        times = [k.x for k in keys]
        first_frames.append(min(times))
        last_frames.append(max(times))

    if not first_frames:
        return None, "", ("Tracker '%s' has no animation keys "
                          "(expression or link driven?)." % K_TRACK_TRANSLATE)

    first_frame = int(math.ceil(max(first_frames)))
    last_frame = int(math.floor(min(last_frames)))

    if first_frame > last_frame:
        return None, "", "Tracker X and Y ranges do not overlap. Cannot smooth."

    warning_msgs = []
    track_length = last_frame - first_frame + 1

    if track_length < SHORT_TRACK_WARN:
        warning_msgs.append(
            "Track is very short (%d frames). "
            "Smoothing may be ineffective." % track_length)

    if min(first_frames) != max(first_frames) or max(last_frames) != min(last_frames):
        warning_msgs.append(
            "Tracker X and Y ranges differ. Using intersection.")

    if len(first_frames) < 2:
        warning_msgs.append(
            "Only one axis is animated. Other axis is constant.")

    original_curve_data = []
    for frame in range(first_frame, last_frame + 1):
        value = translate_knob.valueAt(frame)
        original_curve_data.append((value[0], value[1], frame))

    smooth_range_info = "%d-%d" % (first_frame, last_frame)
    return original_curve_data, smooth_range_info, _join_warnings(warning_msgs)


def check_retimers(gizmo):
    problems = []
    retimers = list(_iter_retimers(gizmo))

    if not retimers:
        return ["No Kronos or OFlow2 node found inside the gizmo."]

    for node in retimers:
        knobs = node.knobs()
        label = "%s (%s)" % (node.name(), node.Class())

        for name in (K_RETIME_TIMING, K_RETIME_FIRST, K_RETIME_LAST):
            if name not in knobs:
                problems.append("%s: knob '%s' not found." % (label, name))

        if K_RETIME_FRAME not in knobs:
            problems.append("%s: knob '%s' not found." %
                            (label, K_RETIME_FRAME))
            continue

        script = node[K_RETIME_FRAME].toScript()
        if K_LOOKUP not in script:
            problems.append(
                "%s: '%s' is not linked to parent.%s. "
                "Retime will have no effect."
                % (label, K_RETIME_FRAME, K_LOOKUP))

    return problems


def _motion_period(data, min_frames):
    count = len(data)
    span = max(1, int(min_frames))

    if count < span + 2:
        return float(max(count - 1, 1)), 0

    vectors = []
    for i in range(count - span):
        ax, ay, _ = data[i]
        bx, by, _ = data[i + span]
        vectors.append((bx - ax, by - ay))

    reversals = 0
    for i in range(len(vectors) - 1):
        ax, ay = vectors[i]
        bx, by = vectors[i + 1]
        if ax * bx + ay * by < 0.0:
            reversals += 1

    half_period = (count - 1) / float(max(reversals, 1))
    return half_period, reversals


def _arc_length(data):
    arc = [0.0]
    for i in range(1, len(data)):
        px, py, _ = data[i - 1]
        cx, cy, _ = data[i]
        arc.append(arc[-1] + math.hypot(cx - px, cy - py))
    return arc


def smooth_arc_length(original_curve_data, strength, transition_ratio):
    count = len(original_curve_data)
    arc = _arc_length(original_curve_data)
    if count == 0:
        return arc, [], 0

    strength = int(_clamp(strength, *STRENGTH_RANGE))
    ratio = _clamp(transition_ratio, *TRANSITION_RANGE)
    transition_zone = max(TRANSITION_ZONE_MIN, int(count * ratio))
    total = arc[-1]

    kernel_cache = {}
    smoothed = []
    forced = 0

    for i in range(count):
        edge = min(i, count - 1 - i)
        falloff = min(1.0, edge / float(transition_zone))

        if falloff == 0.0:
            value = arc[i]
        else:
            kernel = kernel_cache.get(falloff)
            if kernel is None:
                window = int(strength * falloff)
                sigma = (strength / 3.0) * falloff
                inv_two_sigma_sq = 1.0 / (2.0 * sigma * sigma)
                weights = [math.exp(-(d * d) * inv_two_sigma_sq)
                           for d in range(window + 1)]
                kernel = (window, weights)
                kernel_cache[falloff] = kernel

            window, weights = kernel
            start = max(0, i - window)
            end = min(count, i + window + 1)

            acc = 0.0
            weight_sum = 0.0
            for j in range(start, end):
                weight = weights[abs(i - j)]
                acc += arc[j] * weight
                weight_sum += weight
            value = acc / weight_sum

        if value < 0.0:
            value = 0.0
        elif value > total:
            value = total

        if smoothed and value < smoothed[-1]:
            value = smoothed[-1]
            forced += 1

        smoothed.append(value)

    return arc, smoothed, forced


def lookup_curve(original_curve_data, arc, smoothed_arc):
    count = len(original_curve_data)
    if count == 0 or not smoothed_arc:
        return [], 0.0

    frames = [p[2] for p in original_curve_data]
    total = arc[-1]

    if total <= MOTION_EPS:
        return [(f, float(f)) for f in frames], 0.0

    lookup = []
    prev_source = float(frames[0])
    max_shift = 0.0

    for i in range(count):
        target = smoothed_arc[i]
        out_frame = frames[i]

        lo = bisect.bisect_left(arc, target)
        hi = bisect.bisect_right(arc, target) - 1

        if hi > lo:
            idx = min(max(i, lo), hi)
            source = float(frames[idx])
        elif lo <= 0:
            source = float(frames[0])
        elif lo >= count:
            source = float(frames[-1])
        else:
            a, b = lo - 1, lo
            span = arc[b] - arc[a]
            u = 0.0 if span <= 0.0 else (target - arc[a]) / span
            source = frames[a] + u * (frames[b] - frames[a])

        if source < prev_source:
            source = prev_source
        if source > frames[-1]:
            source = float(frames[-1])

        lookup.append((out_frame, source))
        prev_source = source

        shift = abs(source - out_frame)
        if shift > max_shift:
            max_shift = shift

    return lookup, max_shift


def resample_positions(original_curve_data, lookup):
    if not original_curve_data or not lookup:
        return []

    frames = [p[2] for p in original_curve_data]
    first = frames[0]
    last = frames[-1]
    count = len(original_curve_data)

    result = []
    for out_frame, source in lookup:
        s = min(max(source, first), last)
        idx = int(math.floor(s)) - first
        if idx >= count - 1:
            x, y, _ = original_curve_data[-1]
        else:
            u = s - frames[idx]
            ax, ay, _ = original_curve_data[idx]
            bx, by, _ = original_curve_data[idx + 1]
            x = ax + u * (bx - ax)
            y = ay + u * (by - ay)
        result.append((x, y, out_frame))

    return result


def extend_lookup(lookup_data, seq_first, seq_last):
    if not lookup_data:
        return ([(f, float(f)) for f in range(seq_first, seq_last + 1)],
                "No tracker data. Identity retime.")

    track_first = lookup_data[0][0]
    track_last = lookup_data[-1][0]

    if track_last < seq_first or track_first > seq_last:
        return ([(f, float(f)) for f in range(seq_first, seq_last + 1)],
                "Tracker range does not intersect sequence range. "
                "Identity retime.")

    warning = None
    if track_first < seq_first or track_last > seq_last:
        warning = "Tracker range exceeds sequence range. Lookup clipped."

    full = []
    for frame in range(seq_first, min(track_first, seq_last + 1)):
        full.append((frame, float(frame)))

    for frame, source in lookup_data:
        if seq_first <= frame <= seq_last:
            full.append((frame, source))

    for frame in range(max(track_last + 1, seq_first), seq_last + 1):
        full.append((frame, float(frame)))

    return full, warning


def write_results(gizmo, lookup_data, original_curve_data,
                  smoothed_curve_data, seq_first, seq_last, stats, warning_msg):
    _write_scalar_curve(gizmo[K_LOOKUP], lookup_data, seq_first, seq_last)

    if original_curve_data:
        track_first = original_curve_data[0][2]
        track_last = original_curve_data[-1][2]
        _write_xy_curve(gizmo[K_ORIG], original_curve_data,
                        track_first, track_last)
        _write_xy_curve(gizmo[K_SMOOTH],
                        smoothed_curve_data, track_first, track_last)

    for node in _iter_retimers(gizmo):
        knobs = node.knobs()

        if K_RETIME_TIMING in knobs:
            node[K_RETIME_TIMING].setValue(V_TIMING_FRAME)

        for name, value in ((K_RETIME_FIRST, seq_first),
                            (K_RETIME_LAST, seq_last)):
            if name in knobs:
                node[name].clearAnimated()
                node[name].setValue(value)

    gizmo[K_INFO].setValue(_format_info(stats, warning_msg))


def calculate():
    gizmo = nuke.thisNode()

    missing = _missing_knobs(gizmo)
    if missing:
        nuke.message("DB_DeStrobe: missing knobs:\n  " + "\n  ".join(missing))
        return

    seq_first, seq_last, range_error = get_sequence_range(gizmo)
    if range_error:
        gizmo[K_INFO].setValue(_format_info(
            [("Input Range", "-"), ("Smooth Range", "-")], range_error))
        return

    input_range_info = "%d-%d" % (seq_first, seq_last)

    original_curve_data, smooth_range_info, warning_msg = \
        get_tracker_data(gizmo.input(1))

    if original_curve_data is None:
        gizmo[K_INFO].setValue(_format_info(
            [("Input Range", input_range_info), ("Smooth Range", "-")],
            warning_msg))
        return

    strength = int(_clamp(gizmo[K_STRENGTH].value(), *STRENGTH_RANGE))
    transition_ratio = gizmo[K_TRANS].value()

    half_period, reversals = _motion_period(
        original_curve_data, REVERSAL_MIN_FRAMES)
    suggested = int(_clamp(int(half_period / 2.0), *STRENGTH_RANGE))

    arc, smoothed_arc, forced = smooth_arc_length(
        original_curve_data, strength, transition_ratio)
    raw_lookup, max_shift = lookup_curve(
        original_curve_data, arc, smoothed_arc)
    smoothed_curve_data = resample_positions(original_curve_data, raw_lookup)
    lookup_data, extend_warning = extend_lookup(
        raw_lookup, seq_first, seq_last)

    if reversals:
        period_info = "%.1f frames" % half_period
    else:
        period_info = "n/a, no sustained reversal"

    stats = [
        ("Input Range", input_range_info),
        ("Smooth Range", smooth_range_info),
        ("Sustained Reversals", "%d" % reversals),
        ("Motion Half-Period", period_info),
        ("Suggested Strength", "%d" % suggested),
        ("Max Retime", "%.2f frames" % max_shift),
    ]

    warnings = [warning_msg]
    if reversals and strength > suggested:
        warnings.append(
            "Strength %d is above the limit %d for this motion. "
            "Direction changes may look jerky. Use %d or less."
            % (strength, suggested, suggested))
    if forced:
        warnings.append(
            "Monotonicity corrected %d sample(s) of the smoothed path." % forced)
    warnings.extend(check_retimers(gizmo))
    warnings.append(extend_warning)
    warning_msg = _join_warnings(warnings)

    undo = nuke.Undo()
    undo.begin("DB_DeStrobe Calculate")
    try:
        write_results(gizmo, lookup_data, original_curve_data,
                      smoothed_curve_data, seq_first, seq_last, stats, warning_msg)
    finally:
        undo.end()


calculate()
