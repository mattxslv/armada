#!/usr/bin/env python3
import contextlib
import csv
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LIB = Path(os.environ.get('ARMADA_SLEEP_ANALYZE_TEST_LIB', ROOT / 'system_files/usr/lib/armada/armada_sleep_analyze.py'))
DEBUG_LIB = Path(os.environ.get('ARMADA_SLEEP_DEBUG_TEST_LIB', ROOT / 'system_files/usr/lib/armada/armada_sleep_debug.py'))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analyze = load('sleep_analyze', LIB)
debug = load('sleep_debug', DEBUG_LIB)

DEVICE_ENV = ("ARMADA_DEVICE_ID=ayn-odin-3-portal\nARMADA_DEVICE_NAME='AYN Odin 3 Portal'\n"
              "ARMADA_SOC_CLASS=SM8750\nARMADA_SUSPEND_MODE=s2idle\n")
JOURNAL = ['PM: suspend entry (s2idle)', 'Timekeeping suspended for 3594.812 seconds',
           'PM: suspend exit', 'Power key pressed short.']


class Fixture:
    """Drive the upstream logger against a synthetic sysfs tree to produce real reports."""

    def __init__(self, root, cycle):
        self.root = root
        self.cycle = cycle
        self.now = {'wall': 1_798_545_779.0, 'boottime': 86_130.0, 'monotonic': 86_130.0}
        self.journal = list(JOURNAL)
        self.device_env = DEVICE_ENV
        self.boot_id = 'boot-one'
        self.stack = contextlib.ExitStack()
        for key in ('SYS', 'PROC', 'RUN', 'STATE'):
            (root / key.lower()).mkdir(exist_ok=True)
            self.stack.enter_context(patch.object(debug, key, root / key.lower()))
        self.stack.enter_context(patch.object(debug, 'clock', lambda: dict(self.now)))
        self.stack.enter_context(patch.object(debug, 'pipewire', return_value={'status': 'unavailable'}))
        self.stack.enter_context(patch.object(debug, 'command', self.command))
        self.sys, self.proc = debug.SYS, debug.PROC
        self.baseline()

    def close(self):
        self.stack.close()

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)

    def command(self, args, timeout=2, limit=0):
        ok = {'status': 'complete', 'returncode': 0, 'truncated': False, 'error': ''}
        if args and args[0] == debug.DEVICE_ENV:
            return dict(ok, text=self.device_env)
        if args and args[0] == debug.JOURNAL and '-n' in args:
            return dict(ok, text='{"__CURSOR":"cursor-one"}\n')
        if args and args[0] == debug.JOURNAL:
            events = [{'MESSAGE': m, '_TRANSPORT': 'kernel', '__REALTIME_TIMESTAMP': str(1_767_000_000_000_000 + i),
                       '__MONOTONIC_TIMESTAMP': str(5_000_000_000 + i)} for i, m in enumerate(self.journal)]
            return dict(ok, text='\n'.join(json.dumps(e) for e in events))
        return dict(ok, text='')

    def battery(self, **values):
        for key, value in values.items():
            self.write(self.sys / 'class/power_supply/battery' / key, str(value))

    def usb(self, online):
        self.write(self.sys / 'class/power_supply/usb/type', 'USB')
        self.write(self.sys / 'class/power_supply/usb/online', str(online))

    def wakeup(self, name, active, event, wakeup):
        d = self.sys / f'class/wakeup/wakeup-{name}'
        for key, value in (('name', name), ('active_count', active), ('event_count', event),
                           ('wakeup_count', wakeup), ('expire_count', 0)):
            self.write(d / key, str(value))

    def baseline(self):
        self.write(self.proc / 'sys/kernel/random/boot_id', self.boot_id)
        self.write(self.proc / 'sys/kernel/osrelease', '7.4.0-armada')
        self.write(self.proc / 'interrupts', '           CPU0\n 11:    1000   GICv3  27 Level     arch_timer\n199:       5   pm8xxx  Edge      pwrkey\n')
        self.write(self.sys / 'power/suspend_stats/success', '41')
        self.write(self.sys / 'power/suspend_stats/fail', '2')
        self.write(self.sys / 'power/mem_sleep', '[s2idle]')
        self.write(self.sys / 'power/pm_wakeup_irq', '')
        self.battery(type='Battery', status='Discharging', present=1, temp=285, capacity=78, current_now=-182000,
                     voltage_now=3912000, charge_counter=6240000, charge_now=6240000, charge_full=9100000,
                     charge_full_design=9281000)
        self.usb(0)
        self.write(self.sys / 'kernel/debug/qcom_stats/aosd', 'Count: 5\nAccumulated Duration: 192000000')
        self.write(self.sys / 'kernel/debug/qcom_stats/cxsd', 'Count: 3\nAccumulated Duration: 153600000')
        self.wakeup('pwrkey', 3, 3, 2)
        self.wakeup('alarmtimer', 10, 10, 0)

    def resumed(self, seconds=3600, suspended=3596, charge_counter=6212000, capacity=77, voltage=3905000,
                success='42', fail='2', wake_irq='199', status='Discharging'):
        self.now = {'wall': self.now['wall'] + seconds, 'boottime': self.now['boottime'] + seconds,
                    'monotonic': self.now['monotonic'] + (seconds - suspended)}
        self.write(self.sys / 'power/suspend_stats/success', success)
        self.write(self.sys / 'power/suspend_stats/fail', fail)
        self.write(self.sys / 'power/pm_wakeup_irq', wake_irq)
        self.write(self.proc / 'interrupts', '           CPU0\n 11:    1013   GICv3  27 Level     arch_timer\n199:       6   pm8xxx  Edge      pwrkey\n')
        self.battery(capacity=capacity, charge_counter=charge_counter, charge_now=charge_counter,
                     voltage_now=voltage, status=status, temp=262)
        ticks = int(19_200_000 * (suspended - 6))
        self.write(self.sys / 'kernel/debug/qcom_stats/aosd', f'Count: 6\nAccumulated Duration: {192000000 + ticks}')
        self.write(self.sys / 'kernel/debug/qcom_stats/cxsd', f'Count: 4\nAccumulated Duration: {153600000 + ticks}')
        self.wakeup('pwrkey', 4, 4, 3)

    def run(self, resume=True, **kwargs):
        debug.begin(self.cycle)
        if resume:
            self.resumed(**kwargs)
        debug.finish(self.cycle)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            debug.report(self.cycle)
        return out.getvalue()

    def attempt_dir(self):
        return debug.STATE / 'attempts' / self.cycle


class SleepAnalyzeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.reports = self.root / 'sleep-logs'
        self.reports.mkdir()
        self.count = 0

    def fixture(self):
        self.count += 1
        cycle = format(self.count, 'x') * 32
        work = self.root / f'work{self.count}'
        work.mkdir()
        fixture = Fixture(work, cycle[:32])
        self.addCleanup(fixture.close)
        return fixture

    def save(self, text, name=None):
        self.count += 1
        path = self.reports / (name or f'armada-sleep-debug-auto-20261229-01000{self.count}-{"a" * 32}.txt')
        path.write_text(text, encoding='utf-8')
        return path

    def session(self, text, **kwargs):
        sessions, errors = analyze.load_sessions([str(self.save(text))], **kwargs)
        self.assertEqual(errors, [])
        self.assertEqual(len(sessions), 1)
        return sessions[0]

    def codes(self, session):
        return {w['code'] for w in session['warnings']}

    def test_clean_cycle_measurements_match_upstream_formulas(self):
        s = self.session(self.fixture().run())
        self.assertEqual(s['device_id'], 'ayn-odin-3-portal')
        self.assertEqual(s['device_name'], 'AYN Odin 3 Portal')
        self.assertEqual(s['sleep_mode'], 's2idle')
        self.assertEqual(s['outcome'], 'returned')
        self.assertEqual(s['window_seconds'], 3600)
        self.assertEqual(s['suspended_seconds'], 3596)
        self.assertEqual(s['awake_seconds'], 4)
        self.assertEqual(s['suspend_success_delta'], 1)
        self.assertEqual(s['suspend_fail_delta'], 0)
        b = s['battery']
        self.assertEqual(b['charge_delta_uAh'], -28000)
        self.assertAlmostEqual(b['net_current_mA'], -28000 * 3.6 / 3600, places=2)
        self.assertEqual(b['capacity_delta_pct'], -1)
        self.assertAlmostEqual(b['capacity_drain_pct_per_hour'], 1.0, places=3)
        self.assertAlmostEqual(b['drain_pct_per_hour'], 28000 / 9100000 * 100, places=3)
        self.assertEqual(b['drain_pct_basis'], 'charge counter delta over charge_full')
        self.assertAlmostEqual(b['drain_mAh_per_hour'], 28.0, places=2)
        self.assertAlmostEqual(b['energy_consumed_mWh_estimate'], 28000 * ((3912000 + 3905000) / 2) / 1e9, places=2)
        self.assertEqual(b['temp_before_c'], 28.5)
        self.assertEqual(s['residency']['aosd']['count_delta'], 1)
        self.assertAlmostEqual(s['residency']['aosd']['sleep_seconds'], 3590.0, places=1)
        self.assertEqual(s['journal']['timekeeping_suspended_seconds'], 3594.812)
        self.assertEqual(s['warnings'], [])
        self.assertTrue(s['valid_for_drain'])
        self.assertIsNone(s['meets_target'])
        self.assertAlmostEqual(b['net_current_sleep_only_mA_upper_bound'], -28000 * 3.6 / 3596, places=2)
        self.assertEqual(s['started_utc'], '2026-12-29T12:02:59+00:00')

    def test_wake_attribution_combines_independent_evidence(self):
        s = self.session(self.fixture().run())
        self.assertEqual(s['wake']['verdict'], 'power-key')
        self.assertEqual(s['wake']['confidence'], 'high')
        self.assertEqual(s['wake']['wake_irq'], '199')
        self.assertEqual(s['wake']['wake_irq_description'], 'pm8xxx Edge pwrkey')
        kinds = {e.split(' ', 1)[0] for e in s['wake']['candidates'][0]['evidence']}
        self.assertTrue({'pm_wakeup_irq', 'wakeup', 'journal:'} <= kinds)
        self.assertEqual(s['wake']['candidates'][0]['independent_sources'], 2)

    def test_kernel_evidence_alone_is_medium_confidence(self):
        f = self.fixture()
        f.journal = ['PM: suspend entry (s2idle)', 'PM: suspend exit']
        s = self.session(f.run())
        self.assertEqual(s['wake']['verdict'], 'power-key')
        self.assertEqual(s['wake']['confidence'], 'medium')
        self.assertEqual(analyze.classify('xhci-hcd'), 'usb-or-charger')
        self.assertEqual(analyze.classify('hci0'), 'bluetooth')
        self.assertIsNone(analyze.classify('resin'))

    def test_stale_wake_irq_without_kernel_suspend_is_not_evidence(self):
        f = self.fixture()
        f.journal = ['PM: suspend entry (s2idle)', 'PM: suspend exit']
        text = f.run(success='41', suspended=0)
        s = self.session(text)
        self.assertIn('no-kernel-suspend', self.codes(s))
        self.assertFalse(s['valid_for_drain'])
        self.assertTrue(s['wake']['wake_irq_stale'])
        stale = [c for c in s['wake']['candidates'] if any('stale' in e for e in c['evidence'])]
        self.assertTrue(stale)
        self.assertNotIn(s['wake']['confidence'], ('high',))

    def test_charger_present_or_changed_invalidates_drain(self):
        f = self.fixture()
        text = f.run(status='Charging', charge_counter=6300000, capacity=79)
        s = self.session(text)
        self.assertIn('charger-connected', self.codes(s))
        self.assertNotIn('gauge-discontinuity', self.codes(s))
        self.assertFalse(s['valid_for_drain'])
        f = self.fixture()
        f.usb(1)
        text = f.run()
        s = self.session(text)
        self.assertIn('charger-connected', self.codes(s))
        self.assertFalse(s['valid_for_drain'])

    def test_failed_suspend_and_counter_reset_are_invalid(self):
        s = self.session(self.fixture().run(fail='3'))
        self.assertIn('suspend-failed', self.codes(s))
        self.assertEqual(s['suspend_fail_delta'], 1)
        s = self.session(self.fixture().run(charge_counter=6300000))
        self.assertIn('gauge-discontinuity', self.codes(s))
        self.assertFalse(s['valid_for_drain'])

    def test_short_windows_are_flagged_by_severity(self):
        s = self.session(self.fixture().run(seconds=120, suspended=110, charge_counter=6239000, capacity=78))
        self.assertIn('short-window', self.codes(s))
        self.assertTrue(s['valid_for_drain'])
        s = self.session(self.fixture().run(seconds=30, suspended=25, charge_counter=6239900, capacity=78))
        self.assertIn('very-short-window', self.codes(s))
        self.assertFalse(s['valid_for_drain'])

    def test_mostly_awake_window_is_flagged(self):
        s = self.session(self.fixture().run(seconds=3600, suspended=1800))
        self.assertIn('mostly-awake', self.codes(s))

    def test_fake_suspend_is_a_caution_not_a_native_measurement(self):
        f = self.fixture()
        f.device_env = DEVICE_ENV.replace('s2idle', 'fake')
        s = self.session(f.run(success='41', suspended=0))
        self.assertEqual(s['sleep_mode'], 'fake')
        self.assertIn('fake-suspend', self.codes(s))
        self.assertNotIn('no-kernel-suspend', self.codes(s))
        self.assertEqual(s['battery']['charge_delta_uAh'], -28000)

    def test_cross_boot_report_has_no_measurements(self):
        f = self.fixture()
        debug.begin(f.cycle)
        f.write(f.proc / 'sys/kernel/random/boot_id', 'boot-two')
        debug.finish(f.cycle)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            debug.report(f.cycle)
        s = self.session(out.getvalue())
        self.assertEqual(s['outcome'], 'incomplete-previous-boot')
        self.assertIn('no-measurements', self.codes(s))
        self.assertIsNone(s['window_seconds'])
        self.assertFalse(s['valid_for_drain'])
        self.assertNotIn('drain_pct_per_hour', s['battery'])

    def test_missing_charge_counter_falls_back_to_capacity(self):
        f = self.fixture()
        for key in ('charge_counter', 'charge_now'):
            (f.sys / 'class/power_supply/battery' / key).unlink()
        debug.begin(f.cycle)
        f.resumed()
        for key in ('charge_counter', 'charge_now'):
            (f.sys / 'class/power_supply/battery' / key).unlink()
        debug.finish(f.cycle)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            debug.report(f.cycle)
        s = self.session(out.getvalue())
        self.assertIn('charge-counter-missing', self.codes(s))
        self.assertIn('coarse-drain', self.codes(s))
        self.assertNotIn('charge_delta_uAh', s['battery'])
        self.assertEqual(s['battery']['drain_pct_per_hour'], 1.0)
        self.assertEqual(s['battery']['drain_pct_basis'], 'capacity percent steps; resolution 1 percent')
        self.assertTrue(s['valid_for_drain'])

    def test_odin3_profile_on_portal_is_flagged(self):
        f = self.fixture()
        f.battery(charge_full_design=7838000, charge_full=7838000)
        s = self.session(f.run())
        self.assertIn('odin3-battery-profile', self.codes(s))
        self.assertTrue(s['valid_for_drain'])

    def test_incomplete_report_marker_is_surfaced(self):
        text = self.fixture().run() + 'report_incomplete=collector failed; partial output retained\n'
        s = self.session(text)
        self.assertIn('incomplete-report', self.codes(s))

    def test_attempt_directory_and_text_report_agree(self):
        f = self.fixture()
        text = f.run()
        copy = self.root / 'attempt-copy' / f.cycle
        shutil.copytree(f.attempt_dir(), copy)
        with patch.dict(os.environ, {'ARMADA_SLEEP_DEBUG_LIB': str(DEBUG_LIB)}):
            sessions, errors = analyze.load_sessions([str(copy.parent), str(self.save(text))])
        self.assertEqual(errors, [])
        self.assertEqual(len(sessions), 2)
        by_format = {s['format']: s for s in sessions}
        self.assertEqual(set(by_format), {'json', 'text'})
        for key in ('cycle_id', 'window_seconds', 'suspended_seconds', 'suspend_success_delta', 'device_id',
                    'sleep_mode', 'valid_for_drain', 'started_utc'):
            self.assertEqual(by_format['json'][key], by_format['text'][key], key)
        for key in ('charge_delta_uAh', 'net_current_mA', 'drain_pct_per_hour', 'capacity_delta_pct',
                    'energy_consumed_mWh_estimate'):
            self.assertEqual(by_format['json']['battery'][key], by_format['text']['battery'][key], key)
        self.assertEqual(by_format['json']['wake']['verdict'], by_format['text']['wake']['verdict'])
        self.assertEqual(by_format['json']['residency'], by_format['text']['residency'])

    def test_unreadable_inputs_are_reported_not_fatal(self):
        good = self.save(self.fixture().run())
        bad = self.save('not a report\nreport_incomplete=1\n', 'notes.txt')
        (self.reports / 'empty.txt').write_text('')
        sessions, errors = analyze.load_sessions([str(self.reports)])
        self.assertEqual([s['source'] for s in sessions], [good.name])
        self.assertEqual({e['source'] for e in errors}, {bad.name, 'empty.txt'})
        self.assertEqual(analyze.main([str(self.reports / 'missing.txt')]), 1)

    def test_comparison_and_baseline(self):
        first = self.fixture().run()
        second = self.fixture().run(charge_counter=6226000, capacity=78)
        invalid = self.fixture().run(fail='3')
        paths = [str(self.save(t)) for t in (first, second, invalid)]
        sessions, _ = analyze.load_sessions(paths)
        comparison = analyze.compare(sessions, baseline=sessions[0]['cycle_id'])
        self.assertEqual(comparison['valid_sessions'], 2)
        self.assertEqual(comparison['invalid_sessions'], 1)
        full = 28000 / 9100000 * 100
        half = 14000 / 9100000 * 100
        self.assertAlmostEqual(comparison['drain_pct_per_hour']['max'], full, places=3)
        self.assertAlmostEqual(comparison['drain_pct_per_hour']['min'], half, places=3)
        self.assertAlmostEqual(comparison['net_current_mA']['mean'], -21.0, places=1)
        self.assertEqual(comparison['best'], sessions[1]['cycle_id'])
        self.assertAlmostEqual(comparison['versus_baseline'][0]['drain_pct_per_hour_delta'], half - full, places=3)
        self.assertAlmostEqual(comparison['versus_baseline'][0]['net_current_mA_delta'], 14.0, places=1)
        self.assertFalse(comparison['mixed_configurations'])
        self.assertEqual(comparison['total_hours'], 2.0)

    def test_two_unavailable_subsystems_are_not_a_residency_row(self):
        summary = analyze.parse_summary_lines([
            'Firmware sleep residency over the window:',
            '  Subsystem  Count  Seconds  Percent',
            '  cxsd  1  590.0  98.5',
            '  Unavailable residency: adsp, cdsp',
        ])
        self.assertEqual(sorted(summary['residency']), ['adsp', 'cdsp', 'cxsd'])
        self.assertIsNone(summary['residency']['adsp']['sleep_pct_of_window'])
        self.assertEqual(summary['residency']['cxsd']['sleep_pct_of_window'], 98.5)

    def test_markdown_lists_only_reported_residency(self):
        sessions, _ = analyze.load_sessions([str(self.save(self.fixture().run()))])
        sessions[0]['residency']['unreported'] = {'sleep_pct_of_window': None}
        text = analyze.markdown(sessions, [], analyze.compare(sessions))
        self.assertIn('aosd', text)
        self.assertNotIn('unreported', text)
        self.assertNotIn('n/a%', text)

    def test_mixed_configurations_are_called_out(self):
        f = self.fixture()
        first = f.run()
        g = self.fixture()
        g.battery(charge_full_design=7838000)
        second = g.run()
        sessions, _ = analyze.load_sessions([str(self.save(first)), str(self.save(second))])
        comparison = analyze.compare(sessions)
        self.assertTrue(comparison['mixed_configurations'])
        self.assertIn('compare within one configuration', analyze.markdown(sessions, [], comparison))

    def test_exports_are_consistent_and_private(self):
        text = self.fixture().run()
        path = self.save(text)
        out_json = self.root / 'out.json'
        out_csv = self.root / 'out.csv'
        out_md = self.root / 'out.md'
        self.assertEqual(analyze.main([str(path), '--json', str(out_json), '--csv', str(out_csv),
                                       '--markdown', str(out_md), '--target-pct-per-hour', '1.5']), 0)
        with self.assertRaises(SystemExit):
            analyze.main([str(path), '--json', '-', '--csv', '-'])
        data = json.loads(out_json.read_text())
        self.assertEqual(data['sessions'][0]['battery']['charge_delta_uAh'], -28000)
        self.assertTrue(data['sessions'][0]['meets_target'])
        rows = list(csv.DictReader(out_csv.read_text().splitlines()))
        self.assertEqual(rows[0]['net_current_mA'], '-28.0')
        self.assertEqual(rows[0]['wake_verdict'], 'power-key')
        self.assertEqual(rows[0]['valid_for_drain'], 'yes')
        md = out_md.read_text()
        self.assertIn('| ' + path.name + ' |', md)
        self.assertIn('negative = battery discharging', md)
        for secret in (str(self.root), str(self.reports)):
            self.assertNotIn(secret, md)
            self.assertNotIn(secret, out_json.read_text())
            self.assertNotIn(secret, out_csv.read_text())

    def test_stdout_markdown_by_default_and_json_to_stdout(self):
        path = self.save(self.fixture().run())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            analyze.main([str(path)])
        self.assertTrue(out.getvalue().startswith('# Armada sleep report analysis'))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            analyze.main([str(path), '--json', '-'])
        self.assertEqual(json.loads(out.getvalue())['comparison']['valid_sessions'], 1)

    def test_parse_tree_round_trips_render_output(self):
        value = {'scalar': 'text', 'flag': True, 'missing': None, 'empty': '',
                 'nested': {'inner': 5, 'deeper': {'list': [{'a': 1}, {'b': 2}], 'names': ['x', 'y']}},
                 'none_dict': {}, 'multi': 'line one\nline two'}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            debug.render(value)
        parsed = analyze.parse_tree(out.getvalue().splitlines(), 0)
        self.assertEqual(parsed['scalar'], 'text')
        self.assertIs(parsed['flag'], True)
        self.assertIsNone(parsed['missing'])
        self.assertEqual(parsed['empty'], '')
        self.assertEqual(parsed['nested']['inner'], '5')
        self.assertEqual(parsed['nested']['deeper']['list'], [{'a': '1'}, {'b': '2'}])
        self.assertEqual(parsed['nested']['deeper']['names'], ['x', 'y'])
        self.assertEqual(parsed['none_dict'], {})
        self.assertEqual(parsed['multi'], 'line one\nline two')
        many = {'k' + str(i): None for i in range(40)}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            debug.render({'group': many}, 2)
        parsed = analyze.parse_tree(out.getvalue().splitlines(), 2)
        self.assertEqual(set(parsed['group']), set(many))

    def test_several_suspends_cap_confidence_at_medium(self):
        s = self.session(self.fixture().run(success='44'))
        self.assertEqual(s['suspend_success_delta'], 3)
        self.assertEqual(s['wake']['confidence'], 'medium')
        self.assertIn('multiple-suspends', self.codes(s))

    def test_legacy_text_report_is_rejected_with_a_reason(self):
        path = self.save('Armada sleep debug report\ngenerated=2026-08-20T00:00:00\n\n## System\nkernel=6.1\n', 'legacy.txt')
        sessions, errors = analyze.load_sessions([str(path)])
        self.assertEqual(sessions, [])
        self.assertIn('legacy', errors[0]['error'])

    def test_unknown_schema_is_a_caution(self):
        text = self.fixture().run().replace('logger_schema=3', 'logger_schema=4', 1)
        s = self.session(text)
        self.assertIn('unknown-schema', self.codes(s))


if __name__ == '__main__':
    unittest.main()
