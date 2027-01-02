"""
Laps and strength sets from an activity's original FIT file, in the shape
Garmin Connect's website returns them. Garmin's API for personal keys has neither
(garmin_key.py), and garmin-givemydata saves the website's shape, which the rest
of the app reads.
"""
import io
import math
import zipfile
from datetime import timedelta

from fitparse import FitFile
from fitparse.profile import FIELD_TYPES

_CATEGORIES = FIELD_TYPES['exercise_category'].values

_STROKES = {'rowing': 'Stroke', 'swimming': 'Swim'}

# FIT lap field -> the website's name for it, and what to multiply it by
_LAP_FIELDS = (
    ('total_distance', 'distance', 1),
    ('total_timer_time', 'duration', 1),
    ('total_elapsed_time', 'elapsedDuration', 1),
    ('total_ascent', 'elevationGain', 1),
    ('total_descent', 'elevationLoss', 1),
    ('enhanced_avg_speed', 'averageSpeed', 1),
    ('enhanced_max_speed', 'maxSpeed', 1),
    ('total_calories', 'calories', 1),
    ('avg_heart_rate', 'averageHR', 1),
    ('max_heart_rate', 'maxHR', 1),
    ('avg_power', 'averagePower', 1),
    ('max_power', 'maxPower', 1),
    ('normalized_power', 'normalizedPower', 1),
    ('avg_stance_time', 'groundContactTime', 1),
    ('avg_stance_time_balance', 'groundContactBalanceLeft', 1),
    ('avg_step_length', 'strideLength', .1),             # mm -> cm
    ('avg_vertical_oscillation', 'verticalOscillation', .1),
    ('avg_vertical_ratio', 'verticalRatio', 1),
    ('avg_temperature', 'averageTemperature', 1),
    ('max_temperature', 'maxTemperature', 1),
)


def read(archive):
    """(laps, sets) from the ZIP Garmin sends, given as bytes. Each is marked
    `source: fit`. An activity typed in by hand has no FIT file: ([], [])"""
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        name = next((n for n in z.namelist() if n.lower().endswith('.fit')), None)
        if not name:
            return [], []
        fit = FitFile(io.BytesIO(z.read(name)))
    sport, laps, sets, records = None, [], [], []
    for message in fit.get_messages(['session', 'lap', 'set', 'record']):
        # A field can come twice, the second time empty (speeds): keep the one with a value
        values = {f.name: f.value for f in message if f.value is not None}
        if message.name == 'session':
            sport = sport or values.get('sport')
        elif message.name == 'record':
            if values.get('timestamp'):
                records.append((values['timestamp'], values.get('enhanced_speed', values.get('speed'))))
        elif message.name == 'lap':
            laps.append(values)
        else:
            sets.append(values)
    return ([_lap(i, lap, lap.get('sport') or sport) | _moving(lap, records) | {'source': 'fit'}
             for i, lap in enumerate(laps)],
            [_set(i, s) | {'source': 'fit'} for i, s in enumerate(sets)])


def _moving(lap, records):
    """Seconds of the lap spent moving, counted from its points. Only when the
    watch saved one every second, and not where there's no speed (an erg) or it
    doesn't agree with the website's (swimming)"""
    start, timer = lap.get('start_time'), lap.get('total_timer_time')
    if not start or not timer or lap.get('sport') == 'swimming':
        return {}
    end = start + timedelta(seconds=lap.get('total_elapsed_time') or timer)
    speeds = [speed for at, speed in records if start <= at < end]
    moving = sum(1 for speed in speeds if speed)
    if not moving or len(speeds) < .95 * timer:
        return {}
    return {'movingDuration': min(moving, timer)}


def _cadence(lap, which, sport):
    """Cadence under the website's name: running counts both feet, and strokes
    are whole numbers"""
    whole = lap.get(f'{which}_running_cadence', lap.get(f'{which}_cadence'))
    if whole is None:
        return {}
    value = whole + (lap.get(f'{which}_fractional_cadence') or 0)
    prefix = {'avg': 'average', 'max': 'max'}[which]
    if sport in _STROKES:
        return {f'{prefix}{_STROKES[sport]}Cadence': whole}
    if sport == 'cycling':
        return {f'{prefix}BikeCadence': value}
    return {f'{prefix}RunCadence': value * 2}


def _lap(index, lap, sport):
    out = {'lapIndex': index + 1, 'messageIndex': index}
    if lap.get('start_time'):
        out['startTimeGMT'] = lap['start_time'].strftime('%Y-%m-%dT%H:%M:%S.0')
    for field, name, scale in _LAP_FIELDS:
        value = lap.get(field)
        if isinstance(value, (int, float)):
            out[name] = value * scale
    out.update(_cadence(lap, 'avg', sport))
    out.update(_cadence(lap, 'max', sport))
    for field, name in (('start_position_lat', 'startLatitude'), ('start_position_long', 'startLongitude'),
                        ('end_position_lat', 'endLatitude'), ('end_position_long', 'endLongitude')):
        if lap.get(field) is not None:
            out[name] = lap[field] * 180 / 2 ** 31
    if sport in _STROKES:
        strokes = lap.get('total_cycles', lap.get('total_strokes'))
        if strokes:
            out['totalNumberOfStrokes'] = strokes
        if lap.get('avg_stroke_distance'):
            out['averageStrokeDistance'] = lap['avg_stroke_distance']
    return out


def _first(value):
    return next((v for v in value if v is not None), None) if isinstance(value, tuple) else value


def _exercise(category, subtype):
    """('CRUNCH', 'BICYCLE_CRUNCH') for FIT's numbers; the name is None when the
    watch didn't say which"""
    key = _CATEGORIES.get(category, category)
    if not isinstance(key, str):
        return 'UNKNOWN', None
    names = FIELD_TYPES.get(f'{key}_exercise_name')
    name = names.values.get(subtype) if names and subtype is not None else None
    return key.upper(), name.upper() if isinstance(name, str) else None


def _set(index, s):
    active = s.get('set_type') in ('active', 1)
    out = {'messageIndex': index, 'setType': 'ACTIVE' if active else 'REST',
           'duration': s.get('duration'), 'repetitionCount': s.get('repetitions'), 'exercises': []}
    weight = s.get('weight')
    if isinstance(weight, (int, float)) and math.isfinite(weight):
        out['weight'] = weight * 1000    # the website's are in grams
    if s.get('start_time'):
        out['startTime'] = s['start_time'].strftime('%Y-%m-%dT%H:%M:%S.0')
    category = _first(s.get('category'))
    if active and category is not None:
        cat, name = _exercise(category, _first(s.get('category_subtype')))
        out['exercises'] = [{'category': cat, 'name': name, 'probability': 100}]
    return out
