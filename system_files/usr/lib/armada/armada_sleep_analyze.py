"""Summarize and compare saved Armada sleep debug reports without root."""

import argparse
import csv
import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys

REPORT_HEADER = 'Armada sleep debug report'
SUPPORTED_SCHEMAS = (3,)
QCOM_TICK_HZ = 19_200_000
SHORT_WINDOW_SECONDS = 300
MINIMUM_WINDOW_SECONDS = 60
MOSTLY_AWAKE_FRACTION = 0.9
DEFAULT_TARGET_PCT_PER_HOUR = None
# charge_full_design reported on the Odin 3 Portal by ADSP firmware carrying
# the Odin 3 battery profile instead of the Portal's own.
ODIN3_PROFILE_ON_PORTAL_UAH = 7_838_000
FATAL = 'invalid'
WARN = 'caution'
INFO = 'note'

WAKE_KEYWORDS = (
    (r'power key|pwrkey|pon_pwrkey|pm8941_pwrkey', 'power-key'),
    (r'alarmtimer|\brtc\b|wakealarm', 'rtc-alarm'),
    (r'\blid\b|hall', 'lid'),
    (r'ath1[12]k|\bwlan|wifi|\bwow', 'wifi'),
    (r'bluetooth|\bhci\d|btusb|hci_qca', 'bluetooth'),
    (r'\busb|dwc3|xhci|typec|tcpm|ucsi|charger|battmgr', 'usb-or-charger'),
    (r'touch|goodix|focal|\bfts', 'touchscreen'),
    (r'gamepad|rsinput|joystick|xpad', 'controller'),
)


def number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if value is None:
        return None
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return None


def scalar(text):
    if text == 'unavailable':
        return None
    if text == '(empty)':
        return ''
    if text == 'yes':
        return True
    if text == 'no':
        return False
    return text


def parse_tree(lines, indent=0):
    """Rebuild the nested value that armada_sleep_debug.render() printed."""
    result = None
    free = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        depth = len(line) - len(line.lstrip(' '))
        if depth < indent:
            break
        text = line.strip()
        if depth > indent:
            # Continuation of a wrapped Unavailable list or raw text without a key.
            free.append(text)
            i += 1
            continue
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip(' ')) > indent):
            j += 1
        block = lines[i + 1:j]
        if text == '(none)':
            result = result if result is not None else {}
        elif re.fullmatch(r'\d+\.', text):
            result = result if isinstance(result, list) else []
            result.append(parse_tree(block, indent + 2))
        elif text.startswith('- '):
            result = result if isinstance(result, list) else []
            result.append(scalar(text[2:]))
        elif text.startswith('Unavailable: '):
            result = result if isinstance(result, dict) else {}
            names = text[len('Unavailable: '):]
            names += ' ' + ' '.join(l.strip() for l in block)
            for name in names.split(','):
                if name.strip():
                    result[name.strip()] = None
        else:
            key, sep, value = text.partition(': ')
            if not sep and text.endswith(':'):
                key, value = text[:-1], None
                child = parse_tree(block, indent + 2)
                result = result if isinstance(result, dict) else {}
                result[key] = child if child is not None else ''
            elif sep:
                result = result if isinstance(result, dict) else {}
                result[key] = scalar(value)
            else:
                free.append(text)
        i = j
    if result is None:
        return '\n'.join(free) if free else None
    if free and isinstance(result, dict):
        result['_text'] = '\n'.join(free)
    return result


def split_sections(text):
    sections = {}
    name = ''
    for line in text.splitlines():
        if line.startswith('## '):
            name = line[3:].strip()
            sections.setdefault(name, [])
            continue
        sections.setdefault(name, []).append(line)
    return sections


def phases(lines, raw=False):
    """Split a raw-evidence section into its Before/After trees, or raw text."""
    result = {}
    current = None
    buffer = []
    labels = {'Before:': 'before', 'After:': 'after', 'Before and after (unchanged):': 'both',
              'Captured before kernel suspend:': 'before'}
    for line in lines + ['End:']:
        if line in labels or line == 'End:':
            if current:
                result[current] = chr(10).join(l[2:] for l in buffer) if raw else parse_tree(buffer, 2)
            current = labels.get(line)
            buffer = []
        else:
            buffer.append(line)
    if 'both' in result:
        result['before'] = result['after'] = result['both']
    return result


def parse_summary_lines(lines):
    result = {}
    patterns = {
        'cycle_id': r'^Attempt: (\S+)',
        'outcome': r'^Result: (\S+)',
        'service_result': r'^Result: \S+ / service: (.+)$',
        'device_name': r'^Device: (.+)$',
        'kernel': r'^Kernel: (.+?); OS: ',
        'os_version': r'^Kernel: .+?; OS: (.+)$',
        'sleep_mode': r'^Sleep mode: (\S+);',
        'snapshots_complete': r'snapshots complete: (yes|no)',
        'measurements': r'^(unavailable: .*)$',
    }
    text = '\n'.join(lines)
    for key, pattern in patterns.items():
        match = re.search(pattern, text, re.M)
        if match:
            result[key] = scalar(match[1])
    residency = {}
    unavailable = []
    table = False
    for line in lines:
        if line.startswith('Firmware sleep residency'):
            table = True
            continue
        if not table:
            continue
        if not line.startswith('  '):
            break
        if line.startswith('  Unavailable residency: '):
            unavailable = [x.strip() for x in line.split(':', 1)[1].split(',')]
            continue
        match = re.match(r'^  (\S+)\s+(\S+)\s+(\S+)\s+(\S+)$', line)
        if match and match[1] != 'Subsystem':
            residency[match[1]] = {'count_delta': number(match[2]), 'sleep_seconds': number(match[3]),
                                   'sleep_pct_of_window': number(match[4])}
    for name in unavailable:
        residency[name] = {'count_delta': None, 'sleep_seconds': None, 'sleep_pct_of_window': None}
    result['residency'] = residency
    return result


def parse_journal(lines):
    events = []
    for line in lines:
        match = re.match(r'^\[(\S+); mono_us=(\S+)\] (.*?): (.*)$', line)
        if match:
            events.append({'timestamp': match[1], 'monotonic_us': number(match[2]),
                           'unit': match[3], 'message': match[4]})
    return events


def env_lines(identity):
    device = (identity or {}).get('device') or {}
    text = device.get('text') if isinstance(device, dict) else device
    text = text if isinstance(text, str) else (device.get('_text', '') if isinstance(device, dict) else '')
    return parse_env(text)


def parse_env(text):
    result = {}
    for line in (text or '').splitlines():
        key, sep, value = line.partition('=')
        if sep and key.startswith('ARMADA_'):
            result[key] = value.strip().strip('\'"')
    return result


def parse_report(text, source):
    """Return the evidence contained in one report in a format-independent shape."""
    if not text.startswith(REPORT_HEADER):
        raise ValueError('not an Armada sleep debug report')
    if 'logger_schema=' not in text.split('## ', 1)[0]:
        raise ValueError('legacy text-only report without logger_schema; not supported')
    sections = split_sections(text)
    head = {}
    for line in sections.get('', []):
        key, sep, value = line.partition('=')
        if sep and ' ' not in key:
            head[key] = value
    for line in text.splitlines():
        if line.startswith('report_incomplete='):
            head['report_incomplete'] = line.partition('=')[2]
    summary = parse_summary_lines(sections.get('Summary', []))
    supporting = parse_tree(sections.get('Supporting measurements', []), 0) or {}
    boundaries = parse_tree(sections.get('Attempt boundaries', []), 0) or {}
    identity = phases(sections.get('Identity', [])).get('before') or {}
    raw = {name: phases(sections.get(label, []))
           for name, label in (('suspend', 'Suspend'), ('battery', 'Battery'),
                               ('wake_inventory', 'Wake inventory'), ('qcom', 'Qcom'))}
    return {
        'source': source, 'format': 'text',
        'logger_schema': number(head.get('logger_schema')),
        'report_incomplete': head.get('report_incomplete'),
        'generated': head.get('generated'),
        'summary': summary, 'supporting': supporting,
        'attempt': boundaries.get('attempt') or {},
        'identity': identity, 'env': env_lines(identity),
        'raw': raw,
        'interrupts': phases(sections.get('Interrupts', []), raw=True),
        'journal': parse_journal(sections.get('Attempt journal', [])),
    }


def load_debug_module():
    path = os.environ.get('ARMADA_SLEEP_DEBUG_LIB') or str(Path(__file__).with_name('armada_sleep_debug.py'))
    spec = importlib.util.spec_from_file_location('armada_sleep_debug', path)
    if not spec or not Path(path).is_file():
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def parse_attempt_dir(path, debug):
    """Build evidence from the saved attempt.json, before.json and after.json of one attempt."""
    meta = read_json(path / 'attempt.json')
    if not meta or not meta.get('cycle_id'):
        raise ValueError('attempt.json is missing or invalid')
    before = debug.private_snapshot(read_json(path / 'before.json'))
    after = debug.private_snapshot(read_json(path / 'after.json'))
    summary = debug.summarize(before, after, meta)
    identity = debug.data(before, 'identity', {}) or {}
    device = identity.get('device') or {}
    env = parse_env(device.get('text'))
    journal = read_json(path / 'journal.json') or {}
    events = []
    for event in journal.get('events', []):
        try:
            stamp = datetime.datetime.fromtimestamp(int(event['timestamp_us']) / 1_000_000,
                                                     datetime.timezone.utc).isoformat(timespec='milliseconds')
        except (ValueError, TypeError, KeyError, OverflowError):
            stamp = str(event.get('timestamp_us'))
        events.append({'timestamp': stamp, 'monotonic_us': number(event.get('monotonic_us')),
                       'unit': event.get('unit') or event.get('transport') or 'unknown',
                       'message': event.get('message', '')})
    device_name = re.search(r'^ARMADA_DEVICE_NAME=(.*)$', device.get('text') or '', re.M)
    residency = {name: {'count_delta': item.get('count_delta'), 'sleep_seconds': item.get('sleep_seconds'),
                        'sleep_pct_of_window': item.get('sleep_pct_of_window')}
                 for name, item in summary.get('qcom', {}).items()}
    return {
        'source': path.name, 'format': 'json',
        'logger_schema': meta.get('schema'), 'report_incomplete': None, 'generated': None,
        'summary': {'cycle_id': meta['cycle_id'], 'outcome': summary['outcome'],
                    'service_result': summary.get('service_result'),
                    'device_name': env.get('ARMADA_DEVICE_NAME') or (device_name[1] if device_name else None),
                    'kernel': identity.get('kernel'), 'os_version': identity.get('os_version'),
                    'sleep_mode': summary.get('configured_sleep_mode'),
                    'snapshots_complete': summary.get('capture_complete'),
                    'measurements': summary.get('measurements'), 'residency': residency},
        'supporting': summary, 'attempt': meta, 'identity': identity, 'env': env,
        'raw': {name: {'before': debug.data(before, name), 'after': debug.data(after, name)}
                for name in ('suspend', 'battery', 'wake_inventory', 'qcom')},
        'interrupts': {'before': debug.data(before, 'interrupts'), 'after': debug.data(after, 'interrupts')},
        'journal': events,
    }


def battery_supply(raw_battery):
    before = raw_battery.get('before') or {}
    after = raw_battery.get('after') or {}
    for name, values in after.items():
        if isinstance(values, dict) and values.get('type') == 'Battery':
            return name, before.get(name) or {}, values
    for name, values in before.items():
        if isinstance(values, dict) and values.get('type') == 'Battery':
            return name, values, after.get(name) or {}
    return None, {}, {}


def supplies_online(snapshot):
    online = []
    for values in (snapshot or {}).values():
        if isinstance(values, dict) and values.get('type') != 'Battery':
            value = number(values.get('online'))
            if value is not None:
                online.append(value == 1)
    return online


def analyze_battery(evidence, window, hours, warnings, suspended=None):
    name, before, after = battery_supply(evidence['raw'].get('battery', {}))
    supporting = ((evidence['supporting'].get('battery') or {}).get(name) or {}) if name else {}
    result = {'supply': name}
    if not name:
        warnings.append((WARN, 'battery-missing', 'no battery supply in the report'))
        return result
    fields = {}
    for key in ('capacity', 'charge_counter', 'charge_now', 'charge_full', 'charge_full_design',
                'voltage_now', 'current_now', 'temp', 'power_now'):
        fields[key] = (number(before.get(key)), number(after.get(key)))
        result[key + '_before'], result[key + '_after'] = fields[key]
    result['status_before'], result['status_after'] = before.get('status'), after.get('status')
    online_before = supplies_online(evidence['raw']['battery'].get('before'))
    online_after = supplies_online(evidence['raw']['battery'].get('after'))
    result['charger_online_before'] = any(online_before) if online_before else None
    result['charger_online_after'] = any(online_after) if online_after else None
    cap_b, cap_a = fields['capacity']
    if cap_b is not None and cap_a is not None:
        result['capacity_delta_pct'] = cap_a - cap_b
    cc_b, cc_a = fields['charge_counter']
    if cc_b is None or cc_a is None:
        cc_b, cc_a = fields['charge_now']
        if cc_b is not None and cc_a is not None:
            result['charge_source'] = 'charge_now'
    else:
        result['charge_source'] = 'charge_counter'
    if cc_b is not None and cc_a is not None:
        result['charge_delta_uAh'] = cc_a - cc_b
        result['charge_delta_mAh'] = round((cc_a - cc_b) / 1000, 2)
        if window:
            upstream = number(supporting.get('net_battery_current_mA'))
            result['net_current_mA'] = upstream if upstream is not None else round((cc_a - cc_b) * 3.6 / window, 2)
            result['current_sign'] = 'negative = battery discharging'
            if suspended and suspended > 0:
                result['net_current_sleep_only_mA_upper_bound'] = round((cc_a - cc_b) * 3.6 / suspended, 2)
                result['sleep_only_basis'] = 'whole-window charge delta over timekeeping-suspended seconds; awake transitions inflate it'
        full = fields['charge_full'][1] or fields['charge_full_design'][1]
        rising = cc_a > cc_b and before.get('status') == after.get('status') == 'Discharging'
        if supporting.get('gauge_discontinuity_suspected') is True or (full and abs(cc_a - cc_b) > full) or rising:
            warnings.append((FATAL, 'gauge-discontinuity', 'charge counter moved implausibly (reset or recalibration)'))
        v_b, v_a = fields['voltage_now']
        if v_b and v_a:
            mean_v = (v_b + v_a) / 2
            result['energy_consumed_mWh_estimate'] = round((cc_b - cc_a) * mean_v / 1e9, 2)
            result['energy_estimate_basis'] = 'charge delta times mean terminal voltage; positive = consumed; not a measured energy counter'
            if hours:
                result['mean_power_mW_estimate'] = round(result['energy_consumed_mWh_estimate'] / hours, 2)
    else:
        warnings.append((WARN, 'charge-counter-missing', 'no charge_counter or charge_now; only the 1 percent capacity steps are available'))
    if hours:
        if 'capacity_delta_pct' in result:
            result['capacity_drain_pct_per_hour'] = round(-result['capacity_delta_pct'] / hours, 3)
        if 'charge_delta_mAh' in result:
            result['drain_mAh_per_hour'] = round(-result['charge_delta_mAh'] / hours, 2)
        full = fields['charge_full'][1] or fields['charge_full_design'][1]
        if full and 'charge_delta_uAh' in result:
            result['drain_pct_per_hour'] = round(-result['charge_delta_uAh'] / full * 100 / hours, 3)
            result['drain_pct_basis'] = 'charge counter delta over ' + (
                'charge_full' if fields['charge_full'][1] else 'charge_full_design')
        elif 'capacity_drain_pct_per_hour' in result:
            result['drain_pct_per_hour'] = result['capacity_drain_pct_per_hour']
            result['drain_pct_basis'] = 'capacity percent steps; resolution 1 percent'
            warnings.append((WARN, 'coarse-drain', 'drain rate comes from 1 percent capacity steps; short windows are unreliable'))
    if any(online_before) or any(online_after) or 'Charging' in (before.get('status'), after.get('status')) \
            or 'Full' in (before.get('status'), after.get('status')):
        warnings.append((FATAL, 'charger-connected', 'external power was present at a boundary; not a discharge measurement'))
    if evidence['supporting'].get('charger_endpoint_change') is True:
        warnings.append((FATAL, 'charger-change', 'charger presence changed during the window'))
    if (evidence['env'].get('ARMADA_DEVICE_ID') == 'ayn-odin-3-portal'
            and fields['charge_full_design'][1] == ODIN3_PROFILE_ON_PORTAL_UAH):
        warnings.append((WARN, 'odin3-battery-profile',
                         'firmware reports the Odin 3 battery profile instead of the Portal profile; '
                         'capacity figures are not comparable with corrected builds'))
    if fields['temp'][0] is not None and fields['temp'][1] is not None:
        result['temp_before_c'] = fields['temp'][0] / 10
        result['temp_after_c'] = fields['temp'][1] / 10
    return result


def wake_source_deltas(evidence):
    inventory = evidence['raw'].get('wake_inventory', {})
    before = ((inventory.get('before') or {}).get('sources') or {})
    after = ((inventory.get('after') or {}).get('sources') or {})
    deltas = []
    for key, values in after.items():
        if not isinstance(values, dict):
            continue
        old = before.get(key) or {}
        if old.get('name') != values.get('name'):
            continue
        item = {'name': values.get('name') or key}
        for field in ('wakeup_count', 'event_count', 'active_count', 'expire_count'):
            b, a = number(old.get(field)), number(values.get(field))
            item[field + '_delta'] = a - b if a is not None and b is not None and a >= b else None
        if any(item[f] for f in ('wakeup_count_delta', 'event_count_delta', 'active_count_delta')):
            deltas.append(item)
    deltas.sort(key=lambda x: (x['wakeup_count_delta'] or 0, x['event_count_delta'] or 0), reverse=True)
    return deltas


def irq_description(evidence, irq):
    if irq is None:
        return None
    actions = evidence['supporting'].get('wake_actions')
    if isinstance(actions, str) and actions:
        return actions
    raw = evidence['interrupts'].get('after') or ''
    for line in str(raw).splitlines():
        parts = line.split()
        if parts and parts[0] == f'{irq}:':
            i = 1
            while i < len(parts) and parts[i].isdigit():
                i += 1
            return ' '.join(parts[i:]) or None
    return None


def classify(text):
    for pattern, label in WAKE_KEYWORDS:
        if re.search(pattern, text or '', re.I):
            return label
    return None


def analyze_wake(evidence, success_delta, warnings):
    supporting = evidence['supporting']
    irq = supporting.get('wake_irq')
    irq = None if irq in ('', None) else str(irq)
    description = irq_description(evidence, irq)
    candidates = {}

    def vote(label, weight, evidence_text):
        if not label:
            return
        item = candidates.setdefault(label, {'label': label, 'score': 0, 'evidence': []})
        item['score'] += weight
        item['evidence'].append(evidence_text)

    irq_stale = not success_delta
    if irq:
        label = classify(description) or 'irq-' + irq
        if irq_stale:
            vote(label, 0, f'pm_wakeup_irq {irq} ({description or "unnamed"}) but no kernel suspend completed; stale')
        else:
            vote(label, 2, f'pm_wakeup_irq {irq} ({description or "unnamed"})')
    deltas = wake_source_deltas(evidence)
    for item in deltas:
        if item.get('wakeup_count_delta'):
            vote(classify(item['name']) or item['name'], 2, f"wakeup source {item['name']} wakeup_count +{item['wakeup_count_delta']}")
        elif item.get('event_count_delta'):
            vote(classify(item['name']) or item['name'], 1, f"wakeup source {item['name']} event_count +{item['event_count_delta']}")
    for event in evidence['journal']:
        message = event['message']
        if re.search(r'Power key pressed|pwrkey', message, re.I):
            vote('power-key', 1, 'journal: ' + message[:80])
        elif re.search(r'Wakeup from IRQ|wakeup source|Resume caused by|wake(?:up)? reason', message, re.I):
            vote(classify(message) or 'unclassified', 1, 'journal: ' + message[:80])
        elif re.search(r'rtc|alarm', message, re.I) and re.search(r'wake|alarm fired|expired', message, re.I):
            vote('rtc-alarm', 1, 'journal: ' + message[:80])
    for change in supporting.get('irq_changes') or []:
        if not isinstance(change, dict):
            continue
        desc = str(change.get('description') or '')
        if re.search(r'arch_timer|timer|IPI|rescheduling|sched', desc, re.I):
            continue
        label = classify(desc)
        if label and change.get('delta'):
            vote(label, 1, f"IRQ {change.get('irq')} ({desc}) +{change['delta']} during window")
    ranked = sorted(candidates.values(), key=lambda x: x['score'], reverse=True)
    for item in ranked:
        kinds = {e.split(' ', 1)[0] for e in item['evidence']}
        # The wake IRQ, its counter and its wakeup source describe one event; the journal is independent.
        kernel = bool(kinds & {'pm_wakeup_irq', 'wakeup', 'IRQ'})
        journal = 'journal:' in kinds
        item['confidence'] = ('high' if kernel and journal and success_delta == 1 else
                              'medium' if item['score'] >= 2 else 'low' if item['score'] >= 1 else 'none')
        item['independent_sources'] = int(kernel) + int(journal)
    verdict = ranked[0] if ranked and ranked[0]['score'] > 0 else None
    if irq_stale and not verdict:
        warnings.append((INFO, 'wake-unknown', 'no kernel suspend completed, so no wake source applies'))
    if success_delta and success_delta > 1:
        warnings.append((INFO, 'multiple-suspends', f'{success_delta} kernel suspends in the window; wake evidence describes the last one'))
    return {'wake_irq': irq, 'wake_irq_description': description, 'wake_irq_stale': irq_stale,
            'candidates': ranked, 'wakeup_source_deltas': deltas[:10],
            'verdict': verdict['label'] if verdict else 'unknown',
            'confidence': verdict['confidence'] if verdict else 'none',
            'scope': 'last wake IRQ plus counter deltas over the whole capture window; high needs independent kernel and journal evidence; attributed, not proven'}


def analyze(evidence, target_pct_per_hour=DEFAULT_TARGET_PCT_PER_HOUR):
    warnings = []
    summary = evidence['summary']
    supporting = evidence['supporting']
    attempt = evidence['attempt'] or {}
    session = {'source': evidence['source'], 'format': evidence['format'],
               'logger_schema': evidence['logger_schema'],
               'cycle_id': summary.get('cycle_id') or attempt.get('cycle_id'),
               'outcome': summary.get('outcome'), 'service_result': summary.get('service_result'),
               'device_id': evidence['env'].get('ARMADA_DEVICE_ID'),
               'device_name': summary.get('device_name') or evidence['env'].get('ARMADA_DEVICE_NAME'),
               'soc': evidence['env'].get('ARMADA_SOC_CLASS'),
               'os_version': summary.get('os_version') or (evidence['identity'] or {}).get('os_version'),
               'kernel': summary.get('kernel') or (evidence['identity'] or {}).get('kernel'),
               'sleep_mode': summary.get('sleep_mode') or 'unknown'}
    if session['logger_schema'] not in SUPPORTED_SCHEMAS:
        warnings.append((WARN, 'unknown-schema', f"logger schema {session['logger_schema']} is not known to this analyzer"))
    if evidence.get('report_incomplete'):
        warnings.append((WARN, 'incomplete-report', evidence['report_incomplete']))
    started = (attempt.get('started') or {}).get('wall')
    finished = (attempt.get('finished') or {}).get('wall')
    for key, value in (('started_utc', started), ('finished_utc', finished)):
        value = number(value)
        session[key] = None
        if value:
            try:
                session[key] = datetime.datetime.fromtimestamp(value, datetime.timezone.utc).isoformat(timespec='seconds')
            except (OverflowError, OSError, ValueError):
                warnings.append((WARN, 'invalid-timestamps', f'{key} is not a valid time'))
    if session['outcome'] != 'returned':
        warnings.append((FATAL, 'outcome-' + str(session['outcome']), f"attempt outcome is {session['outcome']}, not a completed sleep"))
    if summary.get('snapshots_complete') is False:
        warnings.append((WARN, 'incomplete-capture', 'one or more snapshot groups did not complete'))
    if session['sleep_mode'] == 'fake':
        warnings.append((WARN, 'fake-suspend', 'fake suspend: the kernel did not suspend; battery figures describe screen-off idle'))
    elif session['sleep_mode'] != 's2idle':
        warnings.append((WARN, 'unknown-sleep-mode', 'configured sleep mode is unknown'))
    mem_sleep = ((evidence['raw'].get('suspend') or {}).get('after') or {}).get('mem_sleep')
    session['mem_sleep'] = mem_sleep
    window = number(supporting.get('window_seconds'))
    if window is None or summary.get('measurements'):
        warnings.append((FATAL, 'no-measurements', summary.get('measurements') or 'no capture window (missing, cross-boot or invalid baseline)'))
        session.update(window_seconds=None, suspended_seconds=None, awake_seconds=None, hours=None)
    else:
        session['window_seconds'] = window
        session['suspended_seconds'] = number(supporting.get('timekeeping_suspended_seconds'))
        session['awake_seconds'] = number(supporting.get('awake_and_transition_seconds'))
        session['hours'] = round(window / 3600, 4)
        if window < MINIMUM_WINDOW_SECONDS:
            warnings.append((FATAL, 'very-short-window', f'window of {window:.0f} s is too short to measure drain'))
        elif window < SHORT_WINDOW_SECONDS:
            warnings.append((WARN, 'short-window', f'window of {window:.0f} s; transitions dominate the battery delta'))
        if session['suspended_seconds'] is not None and session['sleep_mode'] == 's2idle' \
                and session['suspended_seconds'] < window * MOSTLY_AWAKE_FRACTION:
            warnings.append((WARN, 'mostly-awake', 'timekeeping was suspended for less than 90% of the window'))
    success = number(supporting.get('success_delta'))
    fail = number(supporting.get('fail_delta'))
    session['suspend_success_delta'] = success
    session['suspend_fail_delta'] = fail
    session['suspend_failure'] = supporting.get('failure')
    if fail:
        warnings.append((FATAL, 'suspend-failed', f'{fail} failed kernel suspend attempt(s) in the window'))
    if session['sleep_mode'] == 's2idle' and session.get('window_seconds') and not success:
        warnings.append((FATAL, 'no-kernel-suspend', 'kernel suspend success counter did not advance'))
    session['residency'] = summary.get('residency') or {}
    journal_suspended = [number(m[1]) for m in (re.search(r'Timekeeping suspended for ([0-9.]+) seconds', e['message'])
                                                 for e in evidence['journal']) if m]
    session['journal'] = {'events': len(evidence['journal']),
                          'timekeeping_suspended_seconds': round(sum(journal_suspended), 3) if journal_suspended else None,
                          'suspend_entries': sum('PM: suspend entry' in e['message'] for e in evidence['journal']),
                          'suspend_exits': sum('PM: suspend exit' in e['message'] for e in evidence['journal'])}
    if journal_suspended and session.get('suspended_seconds'):
        if abs(sum(journal_suspended) - session['suspended_seconds']) > max(5, 0.05 * session['suspended_seconds']):
            warnings.append((INFO, 'journal-mismatch', 'journal timekeeping total differs from the snapshot clocks by more than 5%'))
    session['battery'] = analyze_battery(evidence, session.get('window_seconds'), session.get('hours'), warnings,
                                         session.get('suspended_seconds'))
    session['wake'] = analyze_wake(evidence, success, warnings)
    session['warnings'] = [{'severity': s, 'code': c, 'message': m} for s, c, m in warnings]
    session['valid_for_drain'] = not any(s == FATAL for s, _, _ in warnings)
    rate = session['battery'].get('drain_pct_per_hour')
    session['target_pct_per_hour'] = target_pct_per_hour
    session['meets_target'] = ((rate <= target_pct_per_hour) if target_pct_per_hour is not None
                               and session['valid_for_drain'] and rate is not None else None)
    return session


def discover(paths):
    found = []
    for item in paths:
        path = Path(item)
        if path.is_dir():
            if (path / 'attempt.json').is_file():
                found.append(path)
                continue
            for child in sorted(path.iterdir()):
                if child.is_dir() and (child / 'attempt.json').is_file():
                    found.append(child)
                elif child.is_file() and child.suffix == '.txt':
                    found.append(child)
        elif path.is_file():
            found.append(path)
        else:
            found.append(path)
    return found


def load_sessions(paths, target_pct_per_hour=DEFAULT_TARGET_PCT_PER_HOUR):
    sessions, errors = [], []
    debug = None
    for path in discover(paths):
        try:
            if path.is_dir():
                debug = debug or load_debug_module()
                if debug is None:
                    raise ValueError('armada_sleep_debug.py is unavailable; set ARMADA_SLEEP_DEBUG_LIB')
                evidence = parse_attempt_dir(path, debug)
            else:
                with path.open(encoding='utf-8', errors='replace') as stream:
                    head = stream.read(len(REPORT_HEADER))
                    if head != REPORT_HEADER:
                        raise ValueError('not an Armada sleep debug report')
                    text = head + stream.read()
                evidence = parse_report(text, path.name)
            sessions.append(analyze(evidence, target_pct_per_hour))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append({'source': path.name, 'error': str(exc)})
    sessions.sort(key=lambda s: (s.get('started_utc') or '', s['source']))
    return sessions, errors


def compare(sessions, baseline=None):
    valid = [s for s in sessions if s['valid_for_drain'] and s['battery'].get('drain_pct_per_hour') is not None]
    result = {'sessions': len(sessions), 'valid_sessions': len(valid), 'invalid_sessions': len(sessions) - len(valid)}
    if not valid:
        return result
    rates = [s['battery']['drain_pct_per_hour'] for s in valid]
    currents = [s['battery']['net_current_mA'] for s in valid if s['battery'].get('net_current_mA') is not None]
    result['drain_pct_per_hour'] = {'min': min(rates), 'max': max(rates), 'mean': round(sum(rates) / len(rates), 3)}
    if currents:
        result['net_current_mA'] = {'min': min(currents), 'max': max(currents), 'mean': round(sum(currents) / len(currents), 2)}
    result['total_hours'] = round(sum(s['hours'] for s in valid), 3)
    result['best'] = min(valid, key=lambda s: s['battery']['drain_pct_per_hour'])['cycle_id']
    result['worst'] = max(valid, key=lambda s: s['battery']['drain_pct_per_hour'])['cycle_id']
    groups = {}
    for s in sessions:
        key = (s.get('device_id'), s.get('os_version'), s.get('kernel'), s['battery'].get('charge_full_design_after'))
        groups.setdefault(key, []).append(s['cycle_id'])
    result['configurations'] = len(groups)
    result['mixed_configurations'] = len(groups) > 1
    base = None
    if baseline:
        base = next((s for s in valid if baseline in (s['cycle_id'], s['source'])), None)
    if base:
        result['baseline'] = base['cycle_id']
        result['versus_baseline'] = [
            {'cycle_id': s['cycle_id'], 'source': s['source'],
             'drain_pct_per_hour_delta': round(s['battery']['drain_pct_per_hour'] - base['battery']['drain_pct_per_hour'], 3),
             'net_current_mA_delta': (round(s['battery']['net_current_mA'] - base['battery']['net_current_mA'], 2)
                                      if s['battery'].get('net_current_mA') is not None and base['battery'].get('net_current_mA') is not None else None)}
            for s in valid if s is not base]
    return result


def fmt(value, digits=2, suffix=''):
    if value is None:
        return 'n/a'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, float):
        return f'{value:.{digits}f}{suffix}'
    return f'{value}{suffix}'


def markdown(sessions, errors, comparison):
    out = ['# Armada sleep report analysis', '']
    out.append(f"Sessions: {comparison['sessions']}; valid for drain: {comparison['valid_sessions']}; "
               f"unreadable inputs: {len(errors)}")
    out.append('Current sign: negative = battery discharging. Energy is an estimate from charge and mean voltage, positive = consumed.')
    out.append('')
    out.append('| Session | Start (UTC) | Mode | Window | Suspended | Battery | Charge | Current | Drain | Wake (confidence) | Valid |')
    out.append('|---|---|---|---|---|---|---|---|---|---|---|')
    for s in sessions:
        b = s['battery']
        battery = (f"{fmt(b.get('capacity_before'))}% to {fmt(b.get('capacity_after'))}%"
                   if b.get('capacity_before') is not None else 'n/a')
        out.append('| ' + ' | '.join([
            s['source'], s.get('started_utc') or 'n/a', s['sleep_mode'],
            fmt(s.get('window_seconds'), 0, ' s'), fmt(s.get('suspended_seconds'), 0, ' s'), battery,
            fmt(b.get('charge_delta_mAh'), 1, ' mAh'), fmt(b.get('net_current_mA'), 1, ' mA'),
            fmt(b.get('drain_pct_per_hour'), 3, ' %/h'),
            f"{s['wake']['verdict']} ({s['wake']['confidence']})", fmt(s['valid_for_drain'])]) + ' |')
    out.append('')
    for s in sessions:
        out.append(f"## {s['source']}")
        out.append(f"Attempt {s['cycle_id']}; outcome {s['outcome']}; device {s.get('device_name') or 'unknown'} "
                   f"({s.get('device_id') or 'id unknown'}); OS {s.get('os_version') or 'unknown'}; kernel {s.get('kernel') or 'unknown'}")
        out.append(f"Kernel suspends: +{fmt(s.get('suspend_success_delta'))} ok, +{fmt(s.get('suspend_fail_delta'))} failed; "
                   f"awake/transition {fmt(s.get('awake_seconds'), 1, ' s')}; mem_sleep {s.get('mem_sleep') or 'n/a'}")
        b = s['battery']
        if b.get('charge_delta_uAh') is not None:
            out.append(f"Charge {b['charge_delta_uAh']} uAh ({fmt(b.get('charge_delta_mAh'), 1)} mAh) via {b.get('charge_source')}; "
                       f"net current {fmt(b.get('net_current_mA'), 1)} mA (sleep-only upper bound "
                       f"{fmt(b.get('net_current_sleep_only_mA_upper_bound'), 1)} mA); energy consumed {fmt(b.get('energy_consumed_mWh_estimate'), 1)} mWh "
                       f"({fmt(b.get('mean_power_mW_estimate'), 1)} mW mean); drain {fmt(b.get('drain_mAh_per_hour'), 1)} mAh/h, "
                       f"{fmt(b.get('drain_pct_per_hour'), 3)} %/h ({b.get('drain_pct_basis', 'n/a')}); "
                       + (f"target {fmt(s['target_pct_per_hour'])} %/h met: {fmt(s['meets_target'])}"
                          if s['target_pct_per_hour'] is not None else 'no target set'))
        residency = [f"{name} {fmt(item.get('sleep_pct_of_window'), 1)}%" for name, item in s['residency'].items()
                     if item.get('sleep_pct_of_window') is not None]
        if residency:
            out.append('Firmware residency of window: ' + ', '.join(residency))
        if s['wake']['candidates']:
            top = s['wake']['candidates'][0]
            out.append(f"Wake: {top['label']} ({top['confidence']}); evidence: " + '; '.join(top['evidence']))
        else:
            out.append('Wake: no attributable evidence')
        for w in s['warnings']:
            out.append(f"- {w['severity']}: {w['code']}: {w['message']}")
        out.append('')
    if comparison.get('valid_sessions'):
        out.append('## Comparison')
        d = comparison['drain_pct_per_hour']
        out.append(f"Drain across {comparison['valid_sessions']} valid sessions ({fmt(comparison['total_hours'], 1)} h): "
                   f"min {d['min']:.3f}, mean {d['mean']:.3f}, max {d['max']:.3f} %/h; best {comparison['best']}; worst {comparison['worst']}")
        if comparison.get('net_current_mA'):
            c = comparison['net_current_mA']
            out.append(f"Net current: min {c['min']:.1f}, mean {c['mean']:.1f}, max {c['max']:.1f} mA")
        if comparison.get('mixed_configurations'):
            out.append(f"Caution: {comparison['configurations']} different device/OS/kernel/battery-profile configurations are mixed; compare within one configuration")
        for row in comparison.get('versus_baseline', []):
            out.append(f"- {row['source']}: {row['drain_pct_per_hour_delta']:+.3f} %/h versus baseline {comparison['baseline']}"
                       + (f", {row['net_current_mA_delta']:+.1f} mA" if row['net_current_mA_delta'] is not None else ''))
        out.append('')
    if errors:
        out.append('## Unreadable inputs')
        for e in errors:
            out.append(f"- {e['source']}: {e['error']}")
        out.append('')
    return '\n'.join(out)


CSV_FIELDS = ('source', 'cycle_id', 'started_utc', 'device_id', 'os_version', 'kernel', 'sleep_mode', 'outcome',
              'window_seconds', 'suspended_seconds', 'awake_seconds', 'suspend_success_delta', 'suspend_fail_delta',
              'capacity_before', 'capacity_after', 'capacity_delta_pct', 'charge_delta_uAh', 'net_current_mA',
              'net_current_sleep_only_mA_upper_bound', 'drain_pct_per_hour', 'drain_pct_basis', 'capacity_drain_pct_per_hour', 'drain_mAh_per_hour',
              'energy_consumed_mWh_estimate', 'voltage_now_before',
              'voltage_now_after', 'temp_before_c', 'temp_after_c', 'charge_full_after', 'charge_full_design_after',
              'wake_verdict', 'wake_confidence', 'valid_for_drain', 'warnings')


def csv_rows(sessions):
    rows = []
    for s in sessions:
        row = {k: s.get(k) for k in CSV_FIELDS if k in s}
        row.update({k: s['battery'].get(k) for k in CSV_FIELDS if k in s['battery']})
        row['wake_verdict'] = s['wake']['verdict']
        row['wake_confidence'] = s['wake']['confidence']
        row['warnings'] = ';'.join(w['code'] for w in s['warnings'])
        rows.append({k: ('' if row.get(k) is None else 'yes' if row.get(k) is True else 'no' if row.get(k) is False
                         else row.get(k)) for k in CSV_FIELDS})
    return rows


def write_output(path, text):
    if path == '-':
        sys.stdout.write(text)
    else:
        Path(path).write_text(text, encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Summarize and compare saved Armada sleep debug reports.')
    parser.add_argument('paths', nargs='+', help='report .txt files, directories of reports, or saved attempt directories')
    parser.add_argument('--json', metavar='FILE', help='write the full analysis as JSON (- for stdout)')
    parser.add_argument('--csv', metavar='FILE', help='write one row per session as CSV (- for stdout)')
    parser.add_argument('--markdown', metavar='FILE', help='write the Markdown summary (default stdout unless another output uses it)')
    parser.add_argument('--baseline', metavar='ID', help='attempt id or file name to compare the others against')
    parser.add_argument('--target-pct-per-hour', type=float, default=DEFAULT_TARGET_PCT_PER_HOUR,
                        help='optional drain target; sessions are marked as meeting it or not')
    args = parser.parse_args(argv)
    if [args.json, args.csv, args.markdown].count('-') > 1:
        parser.error('only one of --json, --csv, --markdown may write to stdout')
    if args.markdown is None and '-' not in (args.json, args.csv):
        args.markdown = '-'
    sessions, errors = load_sessions(args.paths, args.target_pct_per_hour)
    if not sessions and errors:
        for e in errors:
            print(f"{e['source']}: {e['error']}", file=sys.stderr)
        return 1
    comparison = compare(sessions, args.baseline)
    if args.json:
        write_output(args.json, json.dumps({'sessions': sessions, 'comparison': comparison, 'errors': errors}, indent=2) + '\n')
    if args.csv:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDS, lineterminator='\n')
        writer.writeheader()
        writer.writerows(csv_rows(sessions))
        write_output(args.csv, buffer.getvalue())
    if args.markdown:
        write_output(args.markdown, markdown(sessions, errors, comparison))
    return 0


if __name__ == '__main__':
    sys.exit(main())
