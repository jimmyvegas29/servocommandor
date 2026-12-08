"""Closed-loop logic test for the portrait build, driven through the mock
drive.  Run from the repo root:

    python tests/test_portrait.py

Exercises presets from servo.ini, speed/direction/enable, the four-digit
rpm readout, the custom numpad, offline and alarm overlays, the DRO datum
model and the calculator hand-off.  Exports tests/portrait_main.png.
"""
import json
import os
import sys

os.environ['SERVOCOM_MOCK'] = '1'
os.environ['SERVOCOM_ROTATE'] = '0'
os.environ['SERVOCOM_SHOT'] = ''

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
SETTINGS = os.path.join(ROOT, 'tests', 'settings_test.json')
DATUMS = os.path.join(ROOT, 'tests', 'datums_test.json')
os.environ['SERVOCOM_SETTINGS'] = SETTINGS
os.environ['SERVOCOM_DATUMS'] = DATUMS
for _p in (SETTINGS, DATUMS):
    if os.path.exists(_p):
        os.remove(_p)

import main as m                      # noqa: E402
from kivy.clock import Clock          # noqa: E402

m.PRESS_SHOW_S = 0          # popups open / close at once here; press_feedback() tests the delay
app = m.ServoCommanderApp()
fails = []


def check(label, got, want):
    ok = got == want
    print('%-40s got %-18r want %-18r %s' % (label, got, want, 'OK' if ok else 'FAIL'))
    if not ok:
        fails.append(label)


def run(dt):
    ids = app.root_layout.ids.controls.ids
    servo = app.servo
    # presets come from [rpm] in servo.ini
    check('preset 8 is SFM', ids.sp_btn8.text, 'SFM')
    check('inc buttons from ini', (ids.inc_btnp.text, ids.inc_btnn.text), ('+50', '-50'))
    check('start disabled', app.servo_state, 'disabled')
    check('start rpm readout', app.rpm_str, '0000')
    check('leading digits ghosted', app.rpm_colors[:3], [m.GHOST] * 3)

    # speed: preset -> motor rpm = display * ratio
    app.preset_press(ids.sp_btn5)               # 600
    check('command_speed = 600*ratio', app.command_speed, round(600 * app.ratio))
    check('mock got signed speed', servo.rpm, round(600 * app.ratio))
    check('readout while disabled = command', app.rpm_str, '0600')
    check('disabled digits dim', app.rpm_colors[3], m.DIM)
    app.adjust_speed(50)
    check('adjust +50', app.rpm_str, '0650')
    app.adjust_speed(-50)
    check('adjust -50', app.rpm_str, '0600')
    app.set_speed(99999)
    check('clamped to max', app.command_speed, app.max_rpm)
    app.set_speed(600)

    # direction: toggling zeroes speed; readout follows
    app.toggle_direction()
    check('direction rev', (app.direction, app.dir_text), ('rev', 'REV'))
    check('speed zeroed on direction change', (app.command_speed, servo.rpm), (0, 0))
    app.set_speed(400)
    check('rev speed negative on wire', servo.rpm, -round(400 * app.ratio))
    app.toggle_direction()
    app.set_speed(600)

    # enable: mock ramps toward command; readout shows actual when enabled
    app.toggle_enable()
    check('enabled', (app.servo_state, servo.servostate), ('enabled', 'enabled'))
    Clock.schedule_once(after_enable, 1.5)


def after_enable(dt):
    servo = app.servo
    check('rpm readout tracks drive', app.rpm_str, '0600')
    check('enabled digits white', app.rpm_colors[3], m.WHITE)
    check('load shown while enabled', app.load_str != '0', True)
    check('graph sampling while enabled', len(app.graph.hist) > 2, True)
    n = len(app.graph.hist)
    app.toggle_enable()
    check('disabled again', app.servo_state, 'disabled')
    Clock.schedule_once(lambda dt: after_disable(n), 0.8)


def after_disable(n):
    servo = app.servo
    check('graph frozen while disabled', len(app.graph.hist), n)
    check('readout back to command when disabled', app.rpm_str, '0600')

    # long-press on EN commands speed 0
    ids = app.root_layout.ids.controls.ids
    ids.servo_button._fire_long(0)
    check('long press -> speed 0', (app.command_speed, app.rpm_str), (0, '0000'))

    # custom numpad
    app.open_numpad()
    np_ = app._numpad
    for ch in '1250':
        np_.add_digit(ch)
    np_.submit()
    check('numpad set 1250', app.command_speed, round(1250 * app.ratio))
    check('numpad closed', app._numpad, None)
    app.open_numpad()
    np_ = app._numpad
    for ch in '5000':
        np_.add_digit(ch)
    check('numpad over limit flagged', np_.over, True)
    np_.submit()
    check('over limit not applied', app.command_speed, round(1250 * app.ratio))
    app.close_numpad()

    # switch sync: the poller's state/direction flow into the GUI
    servo.servostate = 'enabled'
    servo.hw_direction = 'rev'
    app._poll_ui(0)
    check('switch enable synced', app.servo_state, 'enabled')
    check('switch direction synced', (app.direction, app.dir_text), ('rev', 'REV'))
    servo.servostate = 'disabled'
    servo.hw_direction = 'fwd'
    app._poll_ui(0)
    check('switch neutral synced', (app.servo_state, app.direction), ('disabled', 'fwd'))

    # load goes red 20 points under the drive's overload alarm level (Pr070)
    check('red threshold from mock Pr070=140', app.red_at(), 120)
    app._show_load(119, False)
    check('119 not red', app.load_color, [1, 1, 1, 1])
    app._show_load(120, False)
    check('120 red', app.load_color, [0.95, 0.25, 0.2, 1])
    app.servo.params[70] = 250
    check('threshold follows Pr070=250', (app.red_at(), app.settings['overload_level']), (230, 250))
    app._show_load(229, False)
    check('229 not red at 250', app.load_color, [1, 1, 1, 1])
    app.servo.params[70] = 140
    app.red_at()
    app._on_graph_cursor(app.graph, -1)          # back to the live reading

    # load graph scrolled back: readout shows the sample at the right edge
    g = app.graph
    saved_hist = list(g.hist)
    g.hist = [10 + i for i in range(300)]        # 300 samples, newest = 309
    live_str = app.load_str
    g.view_offset = 40
    g.redraw()
    check('scrolled readout = right-edge sample', app.load_str, str(g.hist[-41]))
    g.add_sample(500)                             # history moves, view keeps its place
    check('scrolled readout tracks while data arrives', app.load_str, str(g.hist[-42]))
    g.go_live()
    check('live readout restored', (g.cursor_value, app.load_str), (-1, live_str))
    g.hist = saved_hist
    g.redraw()

    # offline overlay: dismissable, speed section locked, DRO usable
    servo.offline = True
    app._poll_ui(0)
    app._poll_ui(0)
    check('one or two misses: no popup yet', app._offline, None)
    app._poll_ui(0)
    check('offline overlay shown', app._offline is not None, True)
    app.dismiss_offline()
    check('offline dismissed', (app._offline, app.offline_dismissed), (None, True))
    app._poll_ui(0)
    check('stays dismissed while offline', app._offline, None)
    before = (app.command_speed, servo.rpm, app.direction, app.servo_state)
    app.set_speed(1500)
    check('set_speed offline re-shows popup', app._offline is not None, True)
    app.dismiss_offline()
    app.adjust_speed(50)
    check('adjust offline re-shows popup', app._offline is not None, True)
    app.dismiss_offline()
    app.toggle_direction()
    app.dismiss_offline()
    app.toggle_enable()
    check('enable offline re-shows popup', app._offline is not None, True)
    app.dismiss_offline()
    app.open_numpad()
    check('numpad offline blocked', (app._numpad, app._offline is not None), (None, True))
    check('nothing commanded while offline',
          (app.command_speed, servo.rpm, app.direction, app.servo_state), before)
    app.dismiss_offline()
    app.apply_set('X', 3.0)
    app.zero_axis('X')
    check('DRO works while offline', app.x_val, '+0.000')
    app.zero_axis('X')
    check('DRO un-zero while offline', app.x_val, '+3.000')
    app.apply_set('X', 0.0)
    servo.offline = False
    app._poll_ui(0)
    check('offline overlay cleared', (app._offline, app.offline_dismissed), (None, False))
    app.set_speed(600)
    check('speed works again online', app.rpm_str, '0600')

    # alarm overlay
    servo.alarmcode = 13
    app._poll_ui(0)
    check('alarm overlay shown', app._alarm is not None, True)
    check('alarm text', (app._alarm.code_text, app._alarm.clearable), ('Error.13', True))
    servo.alarmcode = 77
    app._alarm.set_code(77)
    check('unknown alarm handled', app._alarm.clearable, False)
    servo.alarmcode = 13
    app.alarm_clear()
    check('alarm clear disables', servo.servostate, 'disabled')
    Clock.schedule_once(after_alarm, 2.3)


def after_alarm(dt):
    app._poll_ui(0)
    check('alarm overlay cleared', app._alarm, None)

    # DRO datums start at zero with no scales wired
    check('axes at zero', (app.x_val, app.z_val), ('+0.000', '+0.000'))
    app.apply_set('X', 12.5)
    app.select_mode(1)                    # INC
    app.zero_axis('X')
    app.select_mode(0)
    check('INC zero leaves ABS', app.x_val, '+12.500')
    app.select_mode(1)
    check('INC kept', app.x_val, '+0.000')
    app.select_mode(0)
    app.toggle_units()
    check('inch readout', app.x_val, '+0.4921')
    app.toggle_units()

    # calculator hand-off
    app.open_calc()
    ov = app._calc_overlay
    for ch in '25.4':
        ov.add_dot() if ch == '.' else ov.add_digit(ch)
    ov.add_op('×')
    ov.add_digit('2')
    ov.send_to('Z')
    check('calc SET Z', app.z_val, '+50.800')
    check('calc closed', app._calc_overlay, None)

    # settings: menu / pages
    app.open_settings()
    ov = app._settings_overlay
    check('settings opens on display page', ov.page, 'display')
    check('menu has pages', sorted(ov._buttons), ['connection', 'display', 'drive', 'dro', 'sfm', 'speedpad', 'system'])
    ov.select('system')
    check('system page selected', (ov.page, ov._buttons['system'].active), ('system', True))
    check('display button inactive', ov._buttons['display'].active, False)
    app.close_settings()
    check('settings closed', app._settings_overlay, None)

    # show DRO off: block collapses, load/rpm cards grow
    ids = app.root_layout.ids
    check('dro block visible', ids.dro.height, 240)
    app.set_show_dro(False)
    check('dro hidden', (ids.dro.height, ids.dro.opacity, ids.dro.disabled), (0, 0, True))
    check('load card grows', ids.load_card.height, 290)
    check('rpm card grows', (ids.rpm_card.height, ids.rpm_card.digit_font), (170, 120))
    with open(SETTINGS, encoding='utf-8') as fh:
        saved = json.load(fh)
    check('settings saved', saved['show_dro'], False)
    app.set_show_dro(True)
    check('dro back', ids.dro.height, 240)

    # orientation: landscape rebuilds the stage, keeps state
    hist_len = len(app.graph.hist)
    app.set_speed(800)
    app.open_settings()
    app.set_orientation('landscape')
    check('landscape root', type(app.root_layout).__name__, 'RootLandscape')
    check('stage 800x480', tuple(app.stage.size), (800, 480))
    check('history carried over', len(app.graph.hist), hist_len)
    check('presets re-applied', app.control_ids().sp_btn6.text, '800')
    check('rpm readout kept', app.rpm_str, '0800')
    check('settings reopened after rebuild', app._settings_overlay is not None, True)
    check('landscape has no dro id', 'dro' in app.root_layout.ids, False)
    check('landscape direction label', app.control_ids().fwd_button.text, 'FORWARD')
    check('landscape enable label', app.control_ids().servo_button.text, 'DISABLED')
    check('landscape torque digits', (app.load_digits, len(app.load_colors)), ('000', 3))
    # parked card-style landscape still builds
    app.settings['landscape_style'] = 'cards'
    app._build_stage()
    check('cards landscape root', type(app.root_layout).__name__, 'RootLandscapeCards')
    check('cards presets', app.control_ids().sp_btn6.text, '800')
    app.settings['landscape_style'] = 'classic'
    app._build_stage()
    check('classic landscape again', type(app.root_layout).__name__, 'RootLandscape')
    app.open_settings()
    with open(SETTINGS, encoding='utf-8') as fh:
        saved = json.load(fh)
    check('orientation saved', saved['orientation'], 'landscape')
    menu = app._settings_overlay.ids.menu
    btns = list(menu.children)
    need = sum(b.height for b in btns) + menu.spacing[1] * (len(btns) - 1)
    room = app.stage.height - 2 * 10 - 53.21 - 8          # padding, title bar, spacing
    check('landscape settings menu fits under the title bar', (len(btns), need <= room), (7, True))
    app.stage.export_to_png(os.path.join(ROOT, 'tests', 'landscape_settings.png'))
    app.close_settings()
    app.stage.export_to_png(os.path.join(ROOT, 'tests', 'landscape_main.png'))
    app.set_orientation('portrait')
    check('back to portrait', (type(app.root_layout).__name__, tuple(app.stage.size)),
          ('Root', (480, 800)))
    check('same orientation is a no-op', app.set_orientation('portrait'), None)

    # system page rows + ratio calibration (servo.ini edited in place)
    app.open_settings('system')
    page = app._settings_overlay.ids.content.children[0]
    labels = [r.label for r in page.ids.rows.children]
    check('system rows present', all(l in labels for l in
          ('Speed mode', 'Orientation', 'Build')), True)
    check('drive rows moved off system', any(l in labels for l in ('Ratio', 'Drive')), False)
    ini_path = os.path.join(ROOT, 'servo.ini')
    ini_before = open(ini_path, encoding='utf-8').read()
    old_ratio = app.ratio
    app.open_ratio_cal()
    cal = app._ratio_cal
    check('cal needs running spindle', (cal.motor_rpm, cal.new_ratio), (0, 0.0))
    app.set_speed(600)
    app.toggle_enable()
    Clock.schedule_once(lambda dt: after_ratio(ini_path, ini_before, old_ratio), 1.5)


def after_ratio(ini_path, ini_before, old_ratio):
    cal = app._ratio_cal
    cal.refresh()
    motor = round(600 * old_ratio)
    check('cal reads motor rpm', cal.motor_rpm, motor)
    check('cal shows spindle rpm', cal.shown_rpm, 600)
    for ch in '580':                      # tach says 580 instead of 600
        cal.add_digit(ch)
    want = round(motor / 580.0, 3)
    check('new ratio computed', cal.new_ratio, want)
    cal.accept()
    check('ratio applied', app.ratio, want)
    check('readout uses new ratio', app.rpm_str, str(round(app.current_speed / want)).zfill(4))
    check('cal closed, drive page reopened',
          (app._ratio_cal, app._settings_overlay.page), (None, 'drive'))
    ini_after = open(ini_path, encoding='utf-8').read()
    check('ini ratio line rewritten', 'ratio=%s\n' % app.fmt_ratio(want) in ini_after.replace('\r\n', '\n'), True)
    check('ini comments intact', ini_after.count('#'), ini_before.count('#'))
    # restore the original ratio in the file and the app
    app.apply_ratio(old_ratio)
    check('ratio restored', open(ini_path, encoding='utf-8').read() == ini_before, True)
    # back gear calibration: same method, stored as the overall back gear ratio
    app.settings.pop('back_gear_ratio', None)
    app.open_ratio_cal('back')
    cal = app._ratio_cal
    cal.refresh()
    check('back gear cal: title mode, motor rpm read', (cal.mode, cal.motor_rpm), ('back', round(600 * old_ratio)))
    for ch in '85':                       # in back gear the tach reads ~85
        cal.add_digit(ch)
    want_bg = round(round(600 * old_ratio) / 85.0, 3)
    cal.accept()
    check('back gear ratio stored, direct ratio untouched, ini untouched',
          (app.back_gear_ratio(), app.ratio, open(ini_path, encoding='utf-8').read() == ini_before),
          (want_bg, old_ratio, True))
    check('drive page lists the back gear ratio',
          dict(app.drive_rows()).get('Back gear ratio'), '%.3f' % want_bg)
    app.toggle_enable()
    app.close_settings()

    # drive page: parameters read from the (mock) drive, edited, saved
    app.open_settings('drive')
    page = app._settings_overlay.ids.content.children[0]
    page.refresh()
    rows = dict((r.key, r) for r in page.ids.params.children)
    check('drive page rows', sorted(rows), sorted(d['key'] for d in m.DRIVE_PARAMS))
    check('torque limit read', rows['torque_limit'].value, '300 %')
    check('overload level read', rows['overload_level'].value, '140 %')
    check('drive info rows', [r.label for r in page.ids.info.children][::-1][:3],
          ['Average load', 'Drive', 'Ratio'])
    app._poll_ui(0)
    page.refresh()
    check('average load row live', page._avg_row.value.endswith(' %'), True)
    check('edit allowed while disabled', (app.drive_edit_ok, page.status), (True, ''))
    app.open_param_edit('overload_level')
    ed = app._param_edit
    check('editor shows current', (ed.title, ed.current), ('Overload level', '140 %'))
    for ch in '350':
        ed.add_digit(ch)
    check('editor flags out of range', ed.over, True)
    ed.accept()
    check('out of range not written', app.servo.params[70], 140)
    ed.clear()
    for ch in '200':
        ed.add_digit(ch)
    ed.accept()
    check('overload level written both signs', (app.servo.params[70], app.servo.params[71]), (200, -200))
    check('editor closed, value kept by panel', (app._param_edit, app.settings['drive_params']),
          (None, {'70': 200, '71': -200}))
    page.refresh()
    check('row shows new value', rows['overload_level'].value, '200 %')
    app.open_drive_info()
    check('drive info popup lists the change', 'Overload level' in app._info.body, True)
    app.close_info()
    check('info closed', app._info, None)
    app.toggle_enable()
    page.refresh()
    check('no edit while enabled', (app.drive_edit_ok, page.status), (False, 'Disable the servo to change parameters'))
    check('write refused while enabled', app.apply_drive_param('overload_level', 150), False)
    app.toggle_enable()
    page.refresh()
    # the drive "forgets" at power-off: on the next link the panel writes it back
    app.servo.params[70], app.servo.params[71] = 140, -140
    app._params_requested = False
    app._poll_ui(0)                                  # first poll: read requested
    app._poll_ui(0)                                  # second poll: re-apply
    check('kept values re-applied', (app.servo.params[70], app.servo.params[71]), (200, -200))
    app.apply_drive_param('overload_level', 140)
    # stop on disable: Pr136 coast / brake, Pr063 stop time (ms read in seconds)
    page.refresh()
    check('stop rows shown', (rows['stop_mode'].value, rows['stop_decel'].value), ('Coast', '1000 ms'))
    app.open_param_edit('stop_mode')
    ch = app._param_edit
    check('stop mode opens the choice editor', (type(ch).__name__, ch.current, ch.problem),
          ('ParamChoiceOverlay', 'Coast', ''))
    ch.pick(1)
    check('brake written, kept by the panel', (app.servo.params[136], app._param_edit,
                                               app.settings['drive_params'].get('136')), (1, None, 1))
    app.open_param_edit('stop_decel')
    ed = app._param_edit
    check('ms editor says what a second is', '1000 ms = 1 second' in ed.hint, True)
    check('current stop time in seconds too', ed.current, '1000 ms  (1 second)')
    for ch_ in '500':
        ed.add_digit(ch_)
    check('new value shown in seconds', ed.aside, '0.5 seconds')
    ed.accept()
    page.refresh()
    check('stop time written', (app.servo.params[63], rows['stop_decel'].value, rows['stop_mode'].value),
          (500, '500 ms', 'Brake'))
    app.open_param_edit('accel')
    check('accel editor also in seconds', ('1000 ms = 1 second' in app._param_edit.hint,
                                           app._param_edit.current), (True, '100 ms  (0.1 seconds)'))
    app.close_param_edit()
    app.apply_drive_param('stop_mode', 0)
    app.apply_drive_param('stop_decel', 1000)
    app.settings['drive_params'] = {}
    app._save_settings()
    app.close_settings()

    # overlays swallow touches: tapping where the gear sits while SET is
    # open must not open settings (it did, through the axis label)
    from kivy.base import EventLoop
    from kivy.core.window import Window
    from kivy.input.motionevent import MotionEvent

    class UnitTestTouch(MotionEvent):
        """Synthetic touch in window pixels (kivy.tests needs pytest)."""
        def __init__(self, x, y):
            super().__init__('unittest', 99, {'x': x / Window.width, 'y': y / Window.height},
                             is_touch=True, type_id='touch')

        def depack(self, args):
            self.sx, self.sy = args['x'], args['y']
            self.profile = ['pos']
            super().depack(args)

        def touch_down(self):
            EventLoop._dispatch_input('begin', self)
            EventLoop.dispatch_input()          # process the queued event now

        def touch_up(self):
            EventLoop._dispatch_input('end', self)
            EventLoop.dispatch_input()

    app.open_set('X')
    gear = app.root_layout.children[-1].children[0]     # TitleBar's IconButton
    gx, gy = gear.center
    app.stage.do_layout()        # size the overlay now (normally next frame)
    t = UnitTestTouch(gx, gy)
    t.touch_down()
    t.touch_up()
    check('gear blocked behind SET overlay', app._settings_overlay, None)
    check('SET overlay still open', app._set_overlay is not None, True)
    app.close_set()
    t = UnitTestTouch(gx, gy)
    t.touch_down()
    t.touch_up()
    check('gear works with no overlay', app._settings_overlay is not None, True)
    app.close_settings()

    # flip display: rotation applies only on the panel, but the setting
    # persists and the stage rebuilds
    app.set_flip(True)
    check('flip on', app.flip, True)
    with open(SETTINGS, encoding='utf-8') as fh:
        check('flip saved', json.load(fh)['flip'], True)
    app.set_flip(False)
    check('flip off', app.flip, False)

    # scale feed: raw counts -> ABS through the datum offset
    from dro_serial import parse_line, DroSerial
    check('parse good line', parse_line('DRO X:12345 Z:-6789 S:3 T:100'),
          {'x': 12345, 'z': -6789, 's': 3, 't': 100})
    check('parse banner ignored', parse_line('DRO tap firmware v1'), None)
    check('parse junk ignored', parse_line('X:1 Z:2'), None)
    app.select_mode(0)
    app.apply_set('X', 0.0)
    app.apply_set('Z', 0.0)
    app.dro = DroSerial('/nonexistent')          # never opens a port
    app.dro.feed('DRO X:12345 Z:-6789 S:1 T:1')
    app._poll_dro(0)
    # x_invert / z_invert are true in servo.ini, so signs flip
    check('X from counts', app.x_val, '-12.345')
    check('Z from counts', app.z_val, '+6.789')
    check('feed live', app.dro_stale, False)
    app.zero_axis('X')
    check('ABS zero with live raw', app.x_val, '+0.000')
    app.dro.feed('DRO X:13345 Z:-6789 S:2 T:2')
    app._poll_dro(0)
    check('moves 1mm after zero', app.x_val, '-1.000')
    app.select_mode(1)                            # INC
    app.zero_axis('X')
    app.dro.feed('DRO X:13845 Z:-6789 S:3 T:3')
    app._poll_dro(0)
    check('INC tracks raw', app.x_val, '-0.500')
    app.select_mode(0)
    check('ABS still tracks raw', app.x_val, '-1.500')
    app.zero_axis('X')
    app.zero_axis('X')
    check('un-zero with live raw', app.x_val, '-1.500')
    app.apply_set('X', 0.0)
    app.dro.feed('DRO X:0 Z:0 S:4 T:4')
    app._poll_dro(0)
    app.apply_set('X', 0.0)
    app.apply_set('Z', 0.0)
    app.dro = None
    app.dro_stale = False

    Clock.schedule_once(after_layout, 0.3)     # let the rebuilt root lay out


def one_line_fits(lbl):
    """(fits on one line, font size) for a laid-out label."""
    lbl.texture_update()
    return (len(lbl._label._cached_lines) <= 1 and lbl.texture_size[0] <= lbl.width + 1, lbl.font_size)


def pump(n=4):
    from kivy.base import EventLoop
    for _ in range(n):
        EventLoop.idle()


def after_layout(dt):
    from dro_serial import DroSerial
    # number entry boxes: one line, one font size, whatever is typed
    app.open_param_edit('stop_decel')
    ed = app._param_edit
    pump()
    lbl = ed.ids.value
    first = one_line_fits(lbl)
    for ch_ in '88888':
        ed.add_digit(ch_)
    pump()
    check('edit box: longest ms entry one line, same size', one_line_fits(lbl), (True, first[1]))
    check('edit box: no New value label',
          any(str(getattr(w, 'text', '')).startswith('New value') for w in ed.walk()), False)
    ed.unit = 'm/min'
    ed.allow_dot = True
    ed.clear()
    for ch_ in '8888888':
        ed.add_digit(ch_)
    pump()
    check('edit box: 8888888 m/min one line, same size', one_line_fits(lbl), (True, first[1]))
    app.close_param_edit()
    for units, typed in (('mm', '-888.888'), ('inch', '-88.8888')):
        if app.units != units:
            app.toggle_units()
        app.open_set('X')
        so = app._set_overlay
        size0 = so.font_px
        so.toggle_sign()
        for ch_ in typed[1:]:
            so.add_char(ch_)
        pump()
        check('SET %s: size fixed while typing' % units, (so.entry, so.font_px), (typed, size0))
        app.close_set()
    if app.units != 'mm':
        app.toggle_units()
    app.open_calc()
    co = app._calc_overlay
    size0 = co.font_px
    for ch_ in '123456789012345678':
        co.add_digit(ch_)
    pump()
    calc_lbl = [w for w in co.walk() if getattr(w, 'shorten_from', '') == 'left'][0]
    calc_lbl.texture_update()
    check('calc: size fixed, long entry one line',
          (co.font_px, len(calc_lbl._label._cached_lines) <= 1), (size0, True))
    app.close_calc()
    # tabular digits: the decimal point and every digit slot stay put no
    # matter which digits are showing
    card = app.root_layout.ids.dro.children[-1]          # X AxisCard
    fd = [w for w in card.children if type(w).__name__ == 'FixedDigits'][0]
    app.dro = DroSerial('/nonexistent')
    app.dro.feed('DRO X:-111111 Z:0 S:1 T:1')       # x_invert -> +111.111
    app._poll_dro(0)
    cells_1 = fd.cells()
    app.dro.feed('DRO X:-888888 Z:0 S:2 T:2')
    app._poll_dro(0)
    cells_8 = fd.cells()
    check('digit strings differ', (fd.text, [c[0] for c in cells_1] != [c[0] for c in cells_8]),
          ('+888.888', True))
    check('slot positions identical', [(x, w) for _c, x, w in cells_1],
          [(x, w) for _c, x, w in cells_8])
    dot_1 = [x for c, x, _w in cells_1 if c == '.'][0]
    dot_8 = [x for c, x, _w in cells_8 if c == '.'][0]
    check('decimal point does not move', dot_1, dot_8)
    check('font size fixed', fd.font_px > 40, True)
    app.dro.feed('DRO X:0 Z:0 S:3 T:3')
    app._poll_dro(0)

    # DRO settings: direction and resolution per axis
    app.dro.feed('DRO X:2000 Z:2000 S:4 T:4')
    app._poll_dro(0)
    app.apply_set('X', 0.0)
    app.apply_set('Z', 0.0)
    app.set_dro_invert('X', False)
    check('X invert off flips reading', app.x_val, '+4.000')      # -2 -> +2 around datum -2
    app.set_dro_um('Z', 5)
    check('Z at 5um per count', app.z_val, '-8.000')              # -10 - (-2)
    with open(SETTINGS, encoding='utf-8') as fh:
        s = json.load(fh)
    check('dro settings saved', (s['dro_x_invert'], s['dro_z_um']), (False, 5))
    app.set_dro_invert('X', True)
    app.set_dro_um('Z', 1)
    app.apply_set('X', 0.0)
    app.apply_set('Z', 0.0)

    # datums persist: save, then simulate a power cycle
    app.apply_set('X', 25.0)                      # ABS reads 25 at raw -2
    app.select_mode(3)                            # SDM 2
    app.apply_set('X', 3.0)
    app.select_mode(0)
    app._save_datums()
    with open(DATUMS, encoding='utf-8') as fh:
        d = json.load(fh)
    check('datums file written', (round(d['raw']['X'], 3), d['mode_index']), (-2.0, 0))
    # "power cycle": fresh in-memory state, board restarts counting at 0
    saved_abs = app.x_val
    app.abs_off = {'X': 0.0, 'Z': 0.0}
    app.offs = {ax: {'INC': 0.0, 'SDM': [0.0] * app.SDM_COUNT} for ax in ('X', 'Z')}
    app._load_datums()
    check('datums reloaded (SDM 2 kept)', app.offs['X']['SDM'][1] != 0.0, True)
    app.dro.feed('DRO X:0 Z:0 S:1 T:1')           # board rebooted: counts from 0
    app._poll_dro(0)
    check('reading restored after power cycle', app.x_val, saved_abs)
    app.select_mode(3)
    check('SDM 2 restored', app.x_val, '+3.000')
    app.select_mode(0)
    app.dro.feed('DRO X:-1000 Z:0 S:2 T:2')       # move 1mm (inverted axis)
    app._poll_dro(0)
    check('still tracks after resync', app.x_val, '+26.000')
    # app-only restart with the board still counting: no false shift
    app._save_datums()
    app._load_datums()
    app.dro.feed('DRO X:-1000 Z:0 S:3 T:3')
    app._poll_dro(0)
    check('app restart, board kept counting', app.x_val, '+26.000')
    app.apply_set('X', 0.0)
    app.dro.feed('DRO X:0 Z:0 S:4 T:4')
    app._poll_dro(0)
    app.apply_set('X', 0.0)
    app.dro = None
    app.dro_stale = False

    # 1/2 centerline function
    app.select_mode(0)
    app.apply_set('X', 25.0)
    app.apply_set('Z', -8.0)
    app.axis_tap('X')
    check('letter inert when not armed', app.x_val, '+25.000')
    app.arm_half()
    check('armed', app.half_armed, True)
    app.axis_tap('X')
    check('X halved', app.x_val, '+12.500')
    check('disarmed after use', app.half_armed, False)
    check('Z untouched', app.z_val, '-8.000')
    app.arm_half()
    app.arm_half()
    check('arm toggles off', app.half_armed, False)
    app.select_mode(1)                            # INC: halve the INC reading
    app.zero_axis('Z')
    app.apply_set('Z', 5.0)
    app.arm_half()
    app.axis_tap('Z')
    check('halve in INC', app.z_val, '+2.500')
    app.select_mode(0)
    check('ABS Z unaffected by INC halve', app.z_val, '-8.000')
    app.arm_half()
    app._disarm_half()
    app.apply_set('X', 0.0)
    app.apply_set('Z', 0.0)

    # copy a reading into several datums (double-tap picker)
    app.select_mode(0)
    app.apply_set('X', 40.0)
    app.select_mode(2)                            # SDM 1 reads 40 too (offset 0)
    app.zero_axis('X')                            # SDM 1 -> 0
    app.open_copy('X')
    ov = app._copy_overlay
    check('copy picker title value', (ov.axis, ov.value_text), ('X', '+0.000'))
    check('current datum greyed', ov._buttons['SDM 1'].disabled, True)
    ov.toggle('SDM 3')
    ov.toggle('SDM 7')
    ov.toggle('INC')
    ov.toggle('SDM 7')                            # untoggle
    check('selection', ov.selected(), ['INC', 'SDM 3'])
    ov.apply()
    check('picker closed', app._copy_overlay, None)
    app.select_mode(4)                            # SDM 3
    check('SDM 3 now reads 0', app.x_val, '+0.000')
    app.select_mode(1)                            # INC
    check('INC now reads 0', app.x_val, '+0.000')
    app.select_mode(8)                            # SDM 7 untouched
    check('SDM 7 untouched', app.x_val, '+40.000')
    app.select_mode(0)
    check('ABS untouched', app.x_val, '+40.000')
    app.open_copy('X')
    ov = app._copy_overlay
    ov.select_all(True)
    check('ALL selects 21', ov.selected_count, 21)
    ov.select_all(False)
    check('NONE clears', ov.selected_count, 0)
    app.close_copy()
    app.apply_set('X', 0.0)
    for ax in ('X', 'Z'):
        app.offs[ax]['INC'] = 0.0
        app.offs[ax]['SDM'] = [0.0] * app.SDM_COUNT

    # DRO link switch: USB <-> Bluetooth keeps the readout continuous
    import struct
    from dro_ble import DroBle, parse_packet
    check('ble packet parse', parse_packet(struct.pack('<IiiI', 7, 1234, -50, 999)),
          {'s': 7, 'x': 1234, 'z': -50, 't': 999})
    check('ble bad packet', parse_packet(b'short'), None)
    app.select_mode(0)
    app.dro = DroSerial('/nonexistent')
    app.dro.feed('DRO X:-5000 Z:0 S:1 T:1')        # raw X = +5.000 (inverted)
    app._poll_dro(0)
    app.apply_set('X', 10.0)                        # ABS reads 10 at raw 5
    check('usb reading', app.x_val, '+10.000')
    app.set_dro_link('ble')
    check('link is ble', (app.dro_link, type(app.dro).__name__), ('ble', 'DroBle'))
    with open(SETTINGS, encoding='utf-8') as fh:
        check('link saved', json.load(fh)['dro_link'], 'ble')
    # the BLE board's counter happens to be at a different raw value
    app.dro.feed(struct.pack('<IiiI', 1, -8000, 0, 1))      # raw X = +8.000
    app._poll_dro(0)
    check('reading continuous across link switch', app.x_val, '+10.000')
    app.dro.feed(struct.pack('<IiiI', 2, -9000, 0, 2))      # +1 mm
    app._poll_dro(0)
    check('tracks on ble', app.x_val, '+11.000')
    check('status mentions BT', app.dro_status.startswith('BT'), True)
    picker = m.BlePickerOverlay()
    app._show('_ble_picker', picker)
    picker.populate([('AA:BB:CC:DD:EE:01', 'SERVOCOM-DRO-0001', -50),
                     ('AA:BB:CC:DD:EE:02', 'SERVOCOM-DRO-0002', -70)], '')
    check('picker lists boards', len(picker.ids.grid.children), 2)
    app.select_ble_board('AA:BB:CC:DD:EE:02', 'SERVOCOM-DRO-0002')
    check('board chosen', (app.ble_address, app.ble_name, app._ble_picker),
          ('AA:BB:CC:DD:EE:02', 'SERVOCOM-DRO-0002', None))
    check('reader targets the board', app.dro.address, 'AA:BB:CC:DD:EE:02')
    app.set_dro_link('usb')
    check('back to usb', type(app.dro).__name__, 'DroSerial')
    app.dro.stop()
    app.dro = DroSerial('/nonexistent')
    app.dro.feed('DRO X:0 Z:0 S:1 T:1')
    app._poll_dro(0)
    app.apply_set('X', 0.0)
    app.ble_address = ''
    app.ble_name = ''
    app._save_settings()
    app.dro = None
    app.dro_stale = False

    # speed pad: presets 1-6 editable, 7-9 are the tools menu / SFM / JOG
    import speedpad
    ids = app.control_ids()
    check('buttons 7-9 relabelled', (ids['sp_btn7'].text, ids['sp_btn8'].text, ids['sp_btn9'].text),
          ('[font=' + app.fa + ']\uf0c9[/font]', 'SFM', 'JOG'))
    check('preset 1 default from ini', app.preset_value(1), 50)
    app._set_preset(1, 75)
    check('preset 1 override applied', (ids['sp_btn1'].text, app.preset_value(1),
                                         app.settings['speed_pad']['rpm']['1']), ('75', 75, 75))
    app.preset_press(ids['sp_btn1'])
    check('override preset sets speed', app.command_speed, round(75 * app.ratio))
    app.open_settings('speedpad')
    page = app._settings_overlay.ids.content.children[0]
    labels = [r.label for r in page.ids.rows.children][::-1]
    check('speed pad rows', (labels[0], labels[1], labels[6], labels[7], len(labels)),
          ('Step buttons', 'Button 1', 'Button 6', 'Jog speed', 8))
    app._settings_overlay.select('sfm')
    sfm_page = app._settings_overlay.ids.content.children[0]
    sfm_labels = [r.label for r in sfm_page.ids.rows.children][::-1]
    check('sfm page rows', (sfm_labels[0], sfm_labels[2], sfm_labels[8], len(sfm_labels)),
          ('Mild steel', 'High carbon', 'Mild steel', 16))
    app._settings_overlay.select('speedpad')
    page = app._settings_overlay.ids.content.children[0]
    check('step default from ini', (app.step_value(), ids['inc_btnp'].text, ids['inc_btnn'].text), (50, '+50', '-50'))
    app.open_pad_edit('step')
    for ch in '10':
        app._param_edit.add_digit(ch)
    app._param_edit.accept()
    check('step changed', (app.step_value(), ids['inc_btnp'].text, ids['inc_btnn'].text), (10, '+10', '-10'))
    app.set_speed(600)
    app.adjust_speed(int(ids['inc_btnp'].text))
    check('step button adds 10', app.command_speed, round(610 * app.ratio))
    app.open_pad_edit('preset:1')
    ed = app._param_edit
    check('pad editor generic', (ed.title, ed.accept_text, ed.current), ('Button 1', 'SAVE', '75 rpm'))
    for ch in '50':
        ed.add_digit(ch)
    ed.accept()
    check('pad editor saved and closed', (app.preset_value(1), app._param_edit), (50, None))
    app.open_pad_edit('jog')
    for ch in '12':
        app._param_edit.add_digit(ch)
    app._param_edit.accept()
    check('jog rpm saved', app.jog_rpm(), 12)
    app.close_settings()

    # button 7 is the tools menu; Drill opens the drill popup and closes the menu
    app.open_tools()
    check('tools menu open', app._tools is not None, True)
    app.tools_pick('tap')
    check('Tap opens its setup, menu closes', (app._tools, app._tap is not None), (None, True))
    check('Tap without a 3.17 node: ACTIVATE refused', (app.tap_activate(), app.tap_mode), (False, False))
    app.close_tap()
    app.open_tools()
    app.tools_pick('drill')
    check('drill from the menu', (app._tools, app._drill is not None), (None, True))
    app.close_drill()

    # drill: 1/4 in mild steel at 90 SFM -> 1375 rpm
    check('rpm_for', round(speedpad.rpm_for(90, 0.25)), 1375)
    app.open_drill()
    d = app._drill
    d.set_tool('hss')
    d.set_material('Mild steel')
    d.choose('1/4', 0.25)
    check('drill rpm', (d.rpm, d.capped), (1375, False))
    d.set_tool('cbd')
    check('drill carbide capped', (d.rpm, d.capped), (6112, True))
    d.set_tool('hss')
    d.choose('1/8', 0.125)
    check('drill capped at spindle max', (d.rpm, d.rpm_set, d.capped), (2750, app.max_spindle_rpm(), True))
    d.set_unit('mm')
    check('mm presets 6..20', [b.text for b in d.ids.sizes.children][::-1][:3] + [d.ids.sizes.children[0].text],
          ['6', '7', '8', '20'])
    for ch in '6.5':
        d.add_dot() if ch == '.' else d.add_digit(ch)
    check('drill typed mm', (d.entry, d.size_text, d.rpm), ('6.5', '6.5 mm', round(speedpad.rpm_for(90, 6.5 / 25.4))))
    check('drill in mm shows m/min', ' at 27 m/min ' in d.result_text, True)
    d.backspace()
    d.backspace()
    check('drill backspace', (d.entry, d.size_text), ('6', '6 mm'))
    d.choose('8', 8 / 25.4)
    check('picking a preset clears the entry', (d.entry, d.size_text), ('', '8 mm'))
    for ch in '6.5':
        d.add_dot() if ch == '.' else d.add_digit(ch)
    d.accept()
    check('drill set speed and closed', (app.command_speed, app._drill),
          (round(round(speedpad.rpm_for(90, 6.5 / 25.4)) * app.ratio), None))
    d_unit = app.settings['speed_pad']['drill_unit']
    check('drill unit remembered', d_unit, 'mm')

    # sfm calculator: 2.125 in at 445 SFM -> 800 rpm, feed line
    app.open_sfm()
    o = app._sfm
    o.set_unit('inch')
    o.set_diameter(2.125)
    o.set_tool('cbd')
    o.set_material('Mild steel')
    check('sfm material button', (o.sfm, o.rpm), (400, 719))
    o.set_tool('hss')
    check('sfm tool switch reloads', (o.sfm, o.rpm), (90, 162))
    o.set_tool('cbd')
    o.set_sfm(445)
    check('sfm rpm', (o.rpm, o.material), (800, ''))
    check('inch popup shows SFM', o.result_text.split(' on ')[0], '445 SFM')
    # mm: the surface speed is shown and typed in m/min, stored in SFM
    o.set_unit('mm')
    check('mm popup shows m/min', o.result_text.split(' on ')[0], '136 m/min')
    o.set_sfm(136)
    check('m/min typed back to SFM', o.sfm, 446)
    o.set_unit('inch')
    o.set_sfm(445)
    import speedpad as spd
    check('surface speed helpers', (spd.surf_text(400, True), spd.surf_text(400, False),
                                    spd.sfm_from(122, True), spd.surf_value(90, True)),
          ('122 m/min', '400 SFM', 400, 27))
    o.accept()
    check('sfm set speed and closed', (app.command_speed, app._sfm), (round(800 * app.ratio), None))

    # settings SFM tables follow the DRO units; editing in mm types m/min
    units_before = app.units
    app.units = 'mm'
    app.open_settings('sfm')
    page = app._settings_overlay.ids.content.children[0]
    vals = [r.value for r in page.ids.rows.children]
    check('SFM tables in m/min when the DRO is in mm', all(v.endswith(' m/min') for v in vals), True)
    app.open_pad_edit('sfm:hss:Mild steel')
    ed = app._param_edit
    check('table editor in m/min', (ed.unit, ed.current), ('m/min', '27 m/min'))
    ed.callback(30)
    check('30 m/min stored as SFM', app.sfm_for('hss', 'Mild steel'), 98)
    app._hide('_param_edit')
    app._set_sfm('hss', 'Mild steel', 90)
    app.units = 'in'
    page.refresh()
    check('SFM tables in SFM when the DRO is in inches',
          all(r.value.endswith(' SFM') for r in page.ids.rows.children), True)
    app.units = units_before
    app.close_settings()

    # constant SFM: learn the way to centre (needed before ACTIVATE),
    # ACTIVATE swaps in the CSS panel, START anchors the pass where X is,
    # IN: past centre + run-over the pass is DONE; OUT: past the OD +
    # run-over.  STOP = drive off + old speed.  The DRO display is never
    # touched.
    app.dro = DroSerial('/nonexistent')
    seq = [0]
    x0 = 40000                                    # counts; on this lathe 'in' = counts going down

    def feed_x(counts):
        seq[0] += 1
        app.dro.feed('DRO X:%d Z:0 S:%d T:%d' % (counts, seq[0], seq[0]))
        app._poll_dro(0)

    def at_radius(r_mm):
        # counts that put the tool r_mm from centre, for a pass started at x0 on a 2 in part
        feed_x(round(x0 - (25.4 - r_mm) * 1000.0 / app.dro_x_um))

    def rpm_m(rpm):
        return round(rpm * app.ratio)

    feed_x(x0)
    app.set_speed(400)
    base = app.command_speed
    app.save_speed_pad(css_sfm=400, css_top=1500, css_material='', css_tool='cbd', css_over_mm=0.5,
                       css_start_dia_mm=0, css_in_sign=0, css_dir='in')
    x_shown = app.x_val
    app.open_tools()
    app.tools_pick('css')
    o = app._css
    check('css popup from the menu', (app._tools, o is not None), (None, True))
    check('css not learned yet', (o.learn_btn, o.learned), ('LEARN', False))
    o.primary()
    check('ACTIVATE refused until the direction is learned', (app.css_mode, app._css is o), (False, True))
    app.open_pad_edit('css_learn')
    check('learn waits for movement', (app.css_learning, app._param_edit), (True, None))
    feed_x(x0 - 20)                               # 0.02 mm: not enough yet
    app._css_learn_tick(0)
    check('learn ignores a small wiggle', app.css_learning, True)
    feed_x(x0 - 80)
    app._css_learn_tick(0)
    o.refresh()
    check('learned: counts going down = toward centre',
          (app.css_learning, app.css_config()['in_sign'], o.learn_btn, o.learned), (False, -1, 'RELEARN', True))
    o.set_start_dia(2.0 if app.units == 'in' else 50.8)
    check('css live line (DRO in mm: m/min)', o.live_text, '122 m/min at OD %s  ->  764 rpm at START' % o.start_dia)
    o.primary()
    check('css ACTIVATE: panel in, popup closed, speed untouched',
          (app.css_mode, app.css_state, app._css, app.command_speed), (True, 'ready', None, base))
    check('css ready card', (app.css_badge, app.css_left_text, app.css_right_text, app.css_frac, app.css_can_start),
          ('READY', '764 rpm', '1500 rpm', 0.0, True))
    kinds = sorted(k for _f, k in app.css_marks)
    check('bar marks: 9 minor, the center, the top-speed point',
          (kinds.count('minor'), kinds.count('major'), kinds.count('cap')), (9, 1, 1))
    check('ready: the whole radius is left to cut', (app.css_rem_label, app.css_dia_text),
          ('Cut remaining', app.css_len_text(25.4)))
    app.set_speed(600)
    app.adjust_speed(50)
    check('pad speed changes ignored while CSS is up', app.command_speed, base)
    feed_x(x0)                                    # user brings X back to the start point
    check('css START', app.css_start(), True)
    check('css running at the start diameter', (app.css_state, app.css_badge, app.command_speed),
          ('running', 'RUNNING', rpm_m(764)))
    app.css_exit()
    check('EXIT does nothing while running', (app.css_mode, app.css_state), (True, 'running'))
    at_radius(13.03)                              # 1490 rpm: just under the top
    app._css_tick(0)
    check('near the top', app.command_speed, rpm_m(round(speedpad.rpm_for(400, 2 * 13.03 / 25.4))))
    at_radius(12.9)                               # 1504 wanted: capped, a step under 1 %
    app._css_tick(0)
    check('small last step still reaches the top limit', app.command_speed, rpm_m(1500))
    check('bar fills with the travel', round(app.css_frac, 3), round((25.4 - 12.9) / 25.9, 3))
    at_radius(12.7)                               # half the radius: 1528 rpm wanted
    app._css_tick(0)
    check('toward centre stops at the top limit', app.command_speed, rpm_m(1500))
    check('cut remaining is the radius to center', app.css_dia_text, app.css_len_text(12.7))
    at_radius(50.8)                               # out to a 4 in diameter
    app._css_tick(0)
    check('bigger diameter slows down', app.command_speed, rpm_m(382))
    sends = app.servo.rpm
    at_radius(50.9)                               # 381 rpm: inside the 1 % deadband
    app._css_tick(0)
    check('deadband: no resend for 1 rpm', (app.command_speed, app.servo.rpm), (rpm_m(382), sends))
    at_radius(-0.3)                               # past centre, inside the run-over
    app._css_tick(0)
    check('past centre: top speed, still running', (app.css_state, app.command_speed), ('running', rpm_m(1500)))
    check('cut remaining holds at 0 in the run-over', app.css_dia_text, app.css_len_text(0.0))
    at_radius(-0.6)                               # past the 0.5 mm run-over
    app._css_tick(0)
    check('run-over reached: pass DONE, speed held', (app.css_state, app.css_badge, app.command_speed),
          ('done', 'DONE', rpm_m(1500)))
    check('bar full when done', app.css_frac, 1.0)
    at_radius(-5.0)
    app._css_tick(0)
    check('DONE holds, no slowing back down', app.command_speed, rpm_m(1500))
    app.toggle_enable()
    check('drive enabled for the STOP check', app.servo_state, 'enabled')
    app.css_stop()
    check('STOP: drive off, speed back to before CSS', (app.css_state, app.servo_state, app.command_speed),
          ('ready', 'disabled', base))
    at_radius(25.4)
    check('second pass starts', app.css_start(), True)
    app.dro_stale = True
    app._css_tick(0)
    check('DRO lost mid-pass: hold', (app.css_badge, app.command_speed), ('HOLD', rpm_m(764)))
    app.dro_stale = False
    at_radius(10.0)
    app._css_tick(0)
    check('DRO back: stays on hold until restarted', (app.css_badge, app.command_speed), ('HOLD', rpm_m(764)))
    app.css_stop()

    # OUT: start at centre, top speed there, slows as the tool moves out,
    # DONE past the OD plus the run-over
    app.save_speed_pad(css_dir='out')
    app._css_tick(0)
    check('OUT ready card', (app.css_badge, app.css_left_text, app.css_right_text, app.css_dia_text),
          ('READY', '1500 rpm', '764 rpm', app.css_len_text(25.4)))
    feed_x(x0)                                    # tool at centre
    check('OUT start', app.css_start(), True)
    check('OUT starts at the top speed', app.command_speed, rpm_m(1500))

    def out_at(r_mm):                             # outward = counts going up here
        feed_x(round(x0 + r_mm * 1000.0 / app.dro_x_um))

    out_at(19.05)                                 # 1.5 in diameter
    app._css_tick(0)
    check('OUT slows as the diameter grows', app.command_speed, rpm_m(1019))
    check('OUT cut remaining is the way out to the OD', app.css_dia_text, app.css_len_text(25.4 - 19.05))
    out_at(25.7)                                  # past the 1 in radius, inside the run-over
    app._css_tick(0)
    check('OUT past the OD, inside the run-over', app.css_state, 'running')
    out_at(26.0)
    app._css_tick(0)
    check('OUT run-over reached: DONE', (app.css_state, app.css_badge, app.css_fill), ('done', 'DONE', [0.4, 0.85, 0.5, 1]))
    app.css_stop()
    app.save_speed_pad(css_dir='in')

    # "Disable drive when done": the pass ends by itself like STOP
    app.save_speed_pad(css_auto_stop=True)
    at_radius(25.4)
    app.toggle_enable()
    check('auto-stop pass starts', (app.css_start(), app.servo_state), (True, 'enabled'))
    at_radius(-0.6)
    app._css_tick(0)
    check('auto-stop: drive off, speed back, READY', (app.css_state, app.servo_state, app.command_speed),
          ('ready', 'disabled', base))
    app.save_speed_pad(css_auto_stop=False)
    app.css_exit()
    check('EXIT: pad back, speed as before', (app.css_mode, app.css_state, app.command_speed), (False, '', base))
    feed_x(x0)
    check('DRO display never touched by CSS', app.x_val, x_shown)
    app.set_speed(600)
    check('pad works again after EXIT', app.command_speed, rpm_m(600))
    app.dro = None
    app.dro_stale = False

    # jog: hold sends keep-alives at the jog speed, release stops and restores
    app.set_speed(600)
    app.servo.hw_direction = None            # lever OFF (an earlier check left it in FWD)
    app._poll_ui(0)
    check('jog allowed while disabled', app.jog_ok, True)
    before = app.servo.jog_calls if hasattr(app.servo, 'jog_calls') else 0
    check('jog press', app.jog_press(), True)
    check('jog running', (app.jogging, app.servo.servostate, app.servo.rpm), (True, 'enabled', round(12 * app.ratio)))
    check('jog readout shows jog rpm lit', (app.rpm_str, app.rpm_colors[3]), ('0012', m.WHITE))
    app._jog_tick(0)
    check('jog keep-alives', app.servo.jog_calls - before, 2)
    app.jog_release()
    check('jog stopped', (app.jogging, app.servo.servostate, app.servo_state), (False, 'disabled', 'disabled'))
    check('readout back to the setpoint, dim', (app.rpm_str, app.rpm_colors[3]), ('0600', m.DIM))
    app.toggle_enable()
    app._poll_ui(0)
    check('no jog while enabled', (app.jog_ok, app.jog_press()), (False, False))
    app.toggle_enable()

    # phone remote: the phone's buttons run the panel's own paths
    import phone_remote as pr
    import time
    app.phone_command('dir', 'rev')
    check('phone REV: direction, speed zeroed like the panel button', (app.direction, app.command_speed), ('rev', 0))
    app.phone_command('dir', 'rev')
    check('phone REV again: no change', app.direction, 'rev')
    app.phone_command('dir', 'fwd')
    app.set_speed(600)
    step = app.step_value()
    app.adjust_speed(step)                            # the panel's own + button
    want_up = app.command_speed
    app.set_speed(600)
    app.phone_command('step', 1)
    check('phone +: same as the panel + button', app.command_speed, want_up)
    app.set_speed(600)
    app.adjust_speed(-step)
    want_down = app.command_speed
    app.set_speed(600)
    app.phone_command('step', -1)
    check('phone -: same as the panel - button', (app.command_speed, want_down < want_up), (want_down, True))
    for pos in (1, 3, 6):
        app.set_speed(0)
        app.phone_command('preset', pos)
        want = app.command_speed
        app.set_speed(app.preset_value(pos))
        check('phone preset %d: same as the panel button' % pos, want, app.command_speed)
    app.phone_command('custom', 333)
    custom = app.command_speed
    app.set_speed(333)
    check('phone custom: same as the numpad', custom, app.command_speed)
    app.phone_command('custom', app.display_max() + 1)
    check('phone custom over the top: refused', app.command_speed, custom)
    # phone X / Z ZERO: the panel's ZERO, un-zero memory included
    app._apply_mm('X', 12.5)
    app.phone_command('zero', 'X')
    check('phone ZERO X zeroes X', round(app.disp_mm('X'), 3), 0.0)
    app.phone_command('zero', 'X')
    check('phone ZERO X again: back to the old reading', round(app.disp_mm('X'), 3), 12.5)
    app._apply_mm('Z', -3.25)
    app.phone_command('zero', 'Z')
    check('phone ZERO Z zeroes Z, X untouched', (round(app.disp_mm('Z'), 3), round(app.disp_mm('X'), 3)),
          (0.0, 12.5))
    app.set_speed(600)
    app.phone_command('enable', True)
    check('phone EN on', (app.servo_state, app.servo.servostate), ('enabled', 'enabled'))
    app.phone_command('enable', True)
    check('phone EN on again: stays on (no toggle off)', app.servo_state, 'enabled')
    check('state to the phone: enabled, fwd, online', app._phone_flags() & (pr.F_ENABLED | pr.F_REV | pr.F_ONLINE),
          pr.F_ENABLED | pr.F_ONLINE)
    app.phone_command('enable', False)
    check('phone EN off', (app.servo_state, app.servo.servostate), ('disabled', 'disabled'))
    app._poll_ui(0)
    app.phone_command('jog', True)
    check('phone jog held: jogging, started by the phone', (app.jogging, app._phone_jog), (True, True))
    app._phone_jog_until = time.monotonic() + 0.3
    app._phone_tick(0)
    check('keep-alives keep it going', app.jogging, True)
    app._phone_jog_until = time.monotonic() - 0.01      # the phone went quiet
    app._phone_tick(0)
    check('no word from the phone: jog stops by itself', (app.jogging, app._phone_jog, app.servo.servostate),
          (False, False, 'disabled'))
    app.phone_command('jog', True)
    app.phone_command('jog', False)
    check('phone jog released: stops', app.jogging, False)
    app.phone_command('jog', True)
    app.phone_command('gone', None)
    check('phone disconnects mid-jog: stops at once', app.jogging, False)
    app.jog_press()                                   # the panel's own JOG button
    app.phone_command('jog', False)
    check("phone release does not stop the panel's own jog", app.jogging, True)
    app.jog_release()
    app.toggle_enable()
    app._poll_ui(0)
    app.phone_command('jog', True)
    check('no phone jog while enabled', (app.jogging, app._phone_jog), (False, False))
    app.toggle_enable()
    check('phone remote off by default', (app.settings.get('phone_remote'), app._remote, app.phone_status),
          (False, None, 'off'))
    app.settings['speed_pad'] = {}
    app._save_settings()
    app._apply_presets(app.root_layout)


    # machine node: drive data and commands through the Bluetooth packet
    from dro_ble import parse_packet as _pp, F_ONLINE, F_FWD, F_ENABLED, F_CONTROL, F_CMD_OK
    pkt = struct.pack('<IiiIhhHB', 9, 100, 200, 5, -6600, 42, 0, F_ONLINE | F_FWD | F_CMD_OK)
    nd = _pp(pkt)
    check('node packet parsed', (nd['rpm'], nd['torque'], nd['online'], nd['switch'], nd['control']),
          (-6600, 42, True, 'fwd', False))
    app.set_dro_link('ble')
    app.set_drive_link('node')
    check('drive link is node', (app.drive_link, type(app.servo).__name__), ('node', 'NodeServo'))
    app.dro.feed(pkt)
    app._poll_dro(0)
    app._poll_ui(0)
    check('node rpm decoded (-6600 x0.1 -> 660 motor rpm)', app.current_speed, 660)
    check('node torque decoded', app.current_torque, 42)
    check('node direction synced from switch', app.direction, 'fwd')
    check('node read-only flagged', app.node_control, False)
    check('offline overlay not shown when node online', app._offline, None)
    sent_before = app.dro.cmds_sent
    app.set_speed(600)                      # goes out as a command, node will refuse
    check('command attempted over BLE (no link => 0 sent)', app.dro.cmds_sent, sent_before)
    pkt2 = struct.pack('<IiiIhhHB', 10, 100, 200, 6, 0, 0, 0, F_CMD_OK)   # node says drive offline
    app.dro.feed(pkt2)
    app._poll_dro(0)
    for _ in range(3):                      # popup only after three missed polls
        app._poll_ui(0)
    check('node reports drive offline -> popup', app._offline is not None, True)
    # DRO capture: ring holds raw + UI lines, save writes a file, old ones pruned
    check('capture ring has raw and UI lines',
          (any(' UI ' in l for l in app.dro.ring), any(' raw=' in l for l in app.dro.ring)), (True, True))
    cap_path = app.save_dro_capture()
    check('capture saved', cap_path is not None and os.path.exists(cap_path), True)
    check('capture status', app.capture_status.startswith('Saved'), True)
    if cap_path:
        os.remove(cap_path)
    # SEND LOG: bundle built, uploaded through a fake transport, folder cleared
    import diag_upload
    uploaded = []

    def fake_put(token, repo_path, data, message):
        uploaded.append((repo_path, len(data)))
    app.uploader = diag_upload.Uploader(transport=fake_put)
    app.settings['panel_name'] = 'Test Panel #1'
    manifest = app._diag_manifest()
    check('manifest has build and settings', ('build' in manifest, 'settings' in manifest, manifest['panel']),
          (True, True, 'Test-Panel-1'))
    cap_path = app.save_dro_capture()
    bundle = diag_upload.build_bundle(app._panel_name(), cap_path, manifest, None)
    check('bundle pending', len(diag_upload.pending_bundles()), 1)
    app.uploader.send_now()
    app.uploader._thread.join(10)
    check('bundle uploaded and cleared',
          (sorted(p.split('/')[0] for p, n in uploaded), len(uploaded), diag_upload.pending_bundles()),
          (['Test-Panel-1', 'Test-Panel-1'], 2, []))
    check('upload status', app.uploader.status()[0], 'sent')
    app.settings['panel_name'] = ''
    if cap_path and os.path.exists(cap_path):
        os.remove(cap_path)
    app.dismiss_offline()
    app.set_drive_link('hat')
    check('back to hat', type(app.servo).__name__, 'ServoCommunicator')
    app.set_dro_link('usb')
    app.dro.stop()
    app.dro = DroSerial('/nonexistent')
    app.dro.feed('DRO X:0 Z:0 S:1 T:1')
    app._poll_dro(0)
    app.apply_set('X', 0.0)
    app.apply_set('Z', 0.0)
    app.dro = None
    app.dro_stale = False
    app.servo.offline = False
    app._poll_ui(0)

    # units persist
    app.toggle_units()
    with open(SETTINGS, encoding='utf-8') as fh:
        saved = json.load(fh)
    check('units saved', saved['units'], 'in')
    app.toggle_units()

    app.stage.export_to_png(os.path.join(ROOT, 'tests', 'portrait_main.png'))
    Clock.schedule_once(taps_setup, 0.2)


# ---- real taps (through the window, like the touchscreen) -----------------
from kivy.base import EventLoop                 # noqa: E402
from kivy.input.motionevent import MotionEvent  # noqa: E402
from dro_serial import DroSerial              # noqa: E402


class Tap(MotionEvent):
    """A touch dispatched through the window, like kivy.tests' UnitTestTouch."""
    def __init__(self, x, y):
        win = EventLoop.window
        super().__init__('unittest', 1, [x / float(win.width), y / float(win.height)])

    def depack(self, args):
        self.is_touch = True
        self.sx, self.sy = args[0], args[1]
        super().depack(args)

    def tap(self):
        EventLoop.post_dispatch_input('begin', self)
        EventLoop.post_dispatch_input('end', self)


def points_on(w):
    wx, wy = w.to_window(w.x, w.y)
    return [(wx + w.width * fx, wy + w.height * fy) for fy in (0.1, 0.5, 0.9) for fx in (0.05, 0.3, 0.5, 0.7, 0.95)]


def taps_setup(dt):
    # the lathe sequence that broke the menu button: a CSS session with a
    # live DRO (so the hidden card's 'Cut remaining' label has a width), EXIT
    app.dro = DroSerial('/nonexistent')
    app.dro.feed('DRO X:40000 Z:0 S:1 T:1')
    app._poll_dro(0)
    app.save_speed_pad(css_in_sign=-1, css_start_dia_mm=38.1, css_dir='in')
    app.css_activate()
    app._css_tick(0)
    check('tap test: CSS card shows cut remaining', app.css_rem_label, 'Cut remaining')
    b1 = app.control_ids()['sp_btn1']
    speed = app.command_speed
    for x, y in points_on(b1)[5:10]:
        Tap(x, y).tap()
    check('taps on the hidden 50 button do nothing in CSS mode', app.command_speed, speed)
    Clock.schedule_once(taps_exit, 0.3)


def taps_exit(dt):
    app.css_exit()
    Clock.schedule_once(taps_menu, 0.3)


def taps_menu(dt):
    b7 = app.control_ids()['sp_btn7']
    missed = []
    for x, y in points_on(b7):
        app.close_tools()
        Tap(x, y).tap()
        if app._tools is None:
            missed.append((round(x), round(y)))
    app.close_tools()
    check('after CSS: every tap on the menu button opens the menu', missed, [])
    app.dro = None
    app.dro_stale = False
    Clock.schedule_once(tap_flow, 0.2)


# ---- tapping: the panel side, against a fake 3.17 node ---------------------
import struct                                   # noqa: E402
from dro_ble import DroBle                      # noqa: E402


class FakeNode(DroBle):
    """Stands in for the node over BLE: the panel's commands land in .sent,
    the tap fields and lever position are set by the test."""
    stale = False

    def __init__(self):
        self.sent = []
        self.tap = {'state': 0, 'reason': 0, 'counts': 0, 'peak': 0}
        self.switch = 'neutral'
        self.enabled = False
        self.node_version = 'node 3.17'
        self.connected = True
        self.device_name, self.rssi, self.frames, self.dropped = 'fake', None, 0, 0
        self.ota_state, self.ota_progress = '', 0.0
        self.is_node = True

    torque = 0

    def latest(self):
        return {'s': 1, 'x': 0, 'z': 0, 't': 0, 'rpm': 0, 'torque': self.torque, 'alarm': 0, 'flags': 0,
                'avg_load': 0, 'online': True, 'switch': self.switch, 'enabled': self.enabled,
                'control': True, 'cmd_ok': True, 'tap': dict(self.tap)}

    def send_cmd(self, data):
        self.sent.append(bytes(data))
        return True

    def start(self):
        pass

    def stop(self):
        pass


def tap_flow(dt):
    global rpm_m_base
    rpm_m_base = app.command_speed
    fake = FakeNode()
    old_servo, old_dro = app.servo, app.dro
    app.servo, app.dro = m.NodeServo(fake), fake
    cpt = app.tap_counts_per_turn()
    import tapdata
    app.save_speed_pad(tap_thread='M6x1', tap_mode='bottom', tap_depth_mm=10.0, tap_confirm=2,
                       tap_rpm=100, tap_tlim_manual=0, tap_margin=2.0, tap_hand='rh', tap_drag={})
    app.settings['motor_rated_nm'] = 6.0
    app.settings.setdefault('drive_params', {})['70'] = 300
    # M6x1 uses the #12 row (next smaller inch size): breaks at 70 in-lb,
    # the cap is 90 % of that
    auto_cap = int(round(tapdata.pct_of_spindle(63, 6.0, app.ratio)))

    def node(state, reason=0, turns=0.0, peak=0.0):
        fake.tap = {'state': state, 'reason': reason, 'counts': int(turns * cpt), 'peak': int(peak * cpt)}
        app._tap_tick(0)

    def last_T():
        cmd = [c for c in fake.sent if c[:1] == b'T'][-1]
        return struct.unpack('<hHIIHB', cmd[1:16])

    app.open_tools()
    app.tools_pick('tap')
    o = app._tap
    o.refresh()
    check('tap setup: thread and auto cap', (o.thread_text, o.tlim_text, o.tlim_hint),
          ('M6 x 1', 'auto %d %%' % auto_cap, '63 in-lb at the tap: 90 % of 70 breaking (as #12) + drag'))
    check('tap setup: to the bottom needs no depth', (o.ok, o.live_text),
          (True, 'To the bottom at 100 rpm, cap %d %%: 2 stalls at the same depth end it' % auto_cap))
    app.save_speed_pad(tap_depth_mm=0)
    o.refresh()
    check('... not even an empty one', o.ok, True)
    check('to the bottom: the Depth row is greyed out', o.ids.depth_row.off, True)
    key = [w for w in o.ids.depth_row.walk() if type(w).__name__ == 'SetKey'][0]
    check('... its EDIT key is disabled', key.disabled, True)
    app.save_speed_pad(tap_mode='depth')
    o.refresh()
    check('to a depth: the Depth row is live', o.ids.depth_row.off, False)
    check('... its EDIT key works again', key.disabled, False)
    check('to a depth: the depth is required', (o.ok, o.live_text), (False, 'Enter the depth'))
    app.save_speed_pad(tap_depth_mm=10.0)
    o.refresh()
    check('to a depth: ready', (o.ok, o.live_text.split('. ')[0]),
          (True, 'Depth %s = 10 turns at 100 rpm, cap %d %%' % (app.css_len_text(10.0), auto_cap)))
    app.save_speed_pad(tap_mode='bottom')
    check('motor torque and ratio feed the cap', tapdata.pct_of_spindle(50, 6.0, 1.65) > 56, True)
    app.settings['motor_rated_nm'] = 3.0
    check('smaller motor -> bigger percent for the same tap', app.tap_config()['tlim'],
          int(round(tapdata.pct_of_spindle(63, 3.0, app.ratio))))
    app.settings['motor_rated_nm'] = 6.0
    # thread picker
    app.open_pad_edit('tap_thread')
    th = app._threads
    check('thread picker opens on the thread family', (th is not None, th.family), (True, 'M'))
    th.set_family('UNC')
    check('UNC sizes listed, smallest first', [b.text for b in th.ids.grid.children][::-1][:3],
          ['#8-32', '#10-24', '1/4-20'])
    check('metric starts at M3', [t['label'] for t in tapdata.family('M')][:4], ['M3', 'M4', 'M5', 'M6'])
    check('UNF starts at #8-36, #10-32', [t['label'] for t in tapdata.family('UNF')][:2], ['#8-36', '#10-32'])
    btn = {b.text: b for b in th.ids.grid.children}
    check('no greyed sizes, no note', (min(b.color[0] for b in btn.values()) > 0.5, th.note), (True, ''))
    th.pick('1/4-20')
    check('picked size is lit and the picker is still showing it',
          (app._threads is th, [b.text for b in th.ids.grid.children if b.active]), (True, ['1/4-20']))
    th._picked()                                   # the quarter second is up
    c = app.tap_config()
    check('picked 1/4-20: 20 TPI, breaks at 100 in-lb, cap 90', (app._threads, round(c['pitch_mm'], 3),
                                                               c['thread']['break'], c['tlim']),
          (None, 1.27, 100, int(round(tapdata.pct_of_spindle(90, 6.0, app.ratio)))))
    # custom pitch has no torque data: the cap must be set by hand
    app.open_threads()
    th = app._threads
    th.set_family('custom')
    th.set_unit('mm')
    th.set_pitch(1.0)
    o.refresh()
    check('custom thread: cap by hand required', (o.ok, 'by hand' in o.live_text, o.tlim_text), (False, True, '-'))
    app.close_threads()
    o.set_tlim(35)
    check('manual cap', (o.ok, o.tlim_text, app.tap_config()['tlim']), (True, '35 %', 35))
    app.settings['drive_params']['70'] = 30
    o.refresh()
    check('tap: torque cap at the overload level refused', (o.ok, 'overload' in o.live_text), (False, True))
    app.settings['drive_params']['70'] = 300
    o.set_tlim(0)
    app.save_speed_pad(tap_thread='M6x1')
    o.refresh()
    check('0 = back to auto', o.tlim_text, 'auto %d %%' % auto_cap)
    # a 1/2-13 needs more than the lathe's tapping cap
    app.save_speed_pad(tap_thread='1/2-13')
    o.refresh()
    check('1/2-13: capped by the lathe, still allowed', (o.ok, o.tlim_text, o.tlim_hint),
          (True, 'auto 300 %', "lathe max: can't break this tap"))
    # every size: 90 % of its breaking torque, never under the most it
    # takes to cut, at most the lathe's 300 %
    app.save_speed_pad(tap_thread='5/16-18')
    o.refresh()
    p516 = int(round(tapdata.pct_of_spindle(135, 6.0, app.ratio)))
    check('5/16-18: 90 % of 150 in-lb', (o.tlim_text, o.tlim_hint),
          ('auto %d %%' % p516, '135 in-lb at the tap: 90 % of 150 breaking + drag'))
    app.save_speed_pad(tap_thread='3/8-16')
    o.refresh()
    check('3/8-16: 90 % of 260 in-lb, under the lathe max',
          (app.tap_config()['tlim'], app.tap_config()['lathe_capped']),
          (int(round(tapdata.pct_of_spindle(234, 6.0, app.ratio))), False))
    for t in tapdata.THREADS:
        check('%s: cap is above the most it takes to cut' % t['label'], t['cap_in_lb'] >= t['max'], True)
    o.set_tlim(140)
    app.save_speed_pad(tap_thread='5/16-18')
    check('a hand-typed limit still wins', (app.tap_config()['tlim'], app.tap_config()['auto']), (140, False))
    o.set_tlim(0)
    app.settings['back_gear_ratio'] = 11.8
    app.save_speed_pad(tap_bg=True)
    check('back gear: the same 135 in-lb through the back gear',
          app.tap_config()['tlim'], int(round(tapdata.pct_of_spindle(135, 6.0, 11.8))))
    app.save_speed_pad(tap_bg=False, tap_thread='1/2-13')
    app.settings['back_gear_ratio'] = 0
    o.refresh()
    # the small sizes (how small a tap the lathe can drive): from the table
    for key, label, brk in (('#8-32', '#8-32', 60), ('#10-24', '#10-24', 60), ('#8-36', '#8-36', 60),
                            ('#10-32', '#10-32', 60), ('M3x0.5', 'M3', 50),
                            ('M4x0.7', 'M4', 50), ('M5x0.8', 'M5', 60)):
        app.save_speed_pad(tap_thread=key)
        c = app.tap_config()
        check('small size %s: in the table, breaks at %d in-lb' % (key, brk),
              (c['thread']['label'], c['thread']['break'], c['auto'], c['tlim'] > 0), (label, brk, True, True))
    o.refresh()
    check('no material line any more', 'needs ~' in o.live_text or 'estimate' in o.live_text, False)
    app.save_speed_pad(tap_thread='M6x1')
    # spindle drag: a short jog, torque averaged after spin-up
    fake.torque = 9
    check('drag measure starts a jog', (app.tap_measure_drag(), app.tap_drag_busy, fake.sent[-1][:1]),
          ('', True, b'J'))
    app._drag['t0'] -= 1.5
    for _ in range(4):
        app._drag_tick(0)
    app._drag['t0'] -= 2.0
    app._drag_tick(0)
    c = app.tap_config()
    check('drag stored, jog stopped, cap includes it', (app.tap_drag_busy, fake.sent[-1], c['drag'], c['tlim']),
          (False, b'j', 9, auto_cap + 9))
    o.refresh()
    check('drag shown', o.drag_text, '9 %')
    # measured points: interpolated between, end value outside
    app.save_speed_pad(tap_drag={'50': 14, '100': 18, '200': 25, '400': 35})
    check('drag interpolated between points', app.tap_drag_for(150), (22, 150))
    check('drag exact at a point', app.tap_drag_for(100), (18, 100))
    check('drag below the range uses the end point', app.tap_drag_for(30), (14, 50))
    check('drag above the range uses the end point', app.tap_drag_for(900), (35, 400))
    app.save_speed_pad(tap_rpm=30)
    o.refresh()
    check('drag outside the range says where it came from', o.drag_text, '14 % (at 50 rpm)')
    app.save_speed_pad(tap_rpm=100)
    app.save_speed_pad(tap_drag={})
    fake.torque = 0
    auto_cap_now = app.tap_config()['tlim']
    o.refresh()
    o.primary()
    check('tap ACTIVATE: panel in, popup closed', (app.tap_mode, app.tap_state, app._tap), (True, 'ready', None))
    check('tap ready: can start', (app.tap_badge, app.tap_can_start, app.tap_btn_text), ('READY', True, 'START'))
    fake.switch = 'fwd'
    app._tap_tick(0)
    check('lever not OFF: START blocked and says why', (app.tap_can_start, app.tap_big_text),
          (False, 'Lever to OFF'))
    check('START refused with the lever on', app.tap_start(), False)
    fake.switch = 'neutral'
    app.set_speed(600)
    check('pad speed ignored while tapping', app.command_speed, rpm_m_base)

    # one START is one hole, run by the node: stall at 6.3 turns, chip
    # break, stall there again -> bottom, backed right out
    app.tap_startstop()
    speed, tlim, target, margin, stall_ms, keep = last_T()
    check('START sends the hole', (speed, tlim, target, margin, stall_ms, keep),
          (round(100 * app.ratio), auto_cap_now, app.TAP_NO_DEPTH, round(2 * cpt), 150, 0))
    cmd = [c_ for c_ in fake.sent if c_[:1] == b'T'][-1]
    pk, confirm, same = struct.unpack('<HBB', cmd[16:20])
    check('... with the chip break: 2 turns back, 2 stalls, a quarter turn is "same"',
          (len(cmd), round(pk * 64 / cpt, 1), confirm, round(same * 256 / cpt, 2)), (20, 2.0, 2, 0.25))
    node(1, 0, 3.0)
    check('tapping: depth shows', (app.tap_state, app.tap_badge, app.tap_big_text, round(app.tap_frac, 2)),
          ('in', 'TAPPING', app.css_len_text(3.0), 0.0))        # no bottom known yet: no scale
    node(5, 0, 6.0, 6.3)
    check('stall: shown while it backs off', (app.tap_state, app.tap_badge, app.tap_big_label, app.tap_btn_text),
          ('in', 'STALL', 'Depth  stall 1', 'STOP'))
    check('no stall mark without a scale', [k for _f, k in app.tap_marks].count('major'), 0)
    node(5, 0, 4.5, 6.3)
    check('still the same stall while it backs off', app._tap_pecks, 1)
    node(1, 0, 5.5, 6.3)
    check('going in again', (app.tap_badge, app.tap_big_label), ('TAPPING', 'Depth  stall 1'))
    node(5, 0, 6.2, 6.3)
    check('second stall counted', (app.tap_badge, app._tap_pecks), ('STALL', 2))
    node(2, 2, 5.0, 6.3)
    check('backing out', (app.tap_state, app.tap_badge), ('out', 'BACK OUT'))
    node(3, 2, -2.0, 6.3)
    check('bottom found: done', (app.tap_state, app.tap_badge, app.tap_big_label, app.tap_big_text),
          ('done', 'DONE', 'Bottom', app.css_len_text(6.3)))
    check('bottom marked on the bar', [k for _f, k in app.tap_marks].count('major'), 1)
    check('the next hole is scaled to this bottom', (app.tap_right_text, round(app.tap_frac, 2)),
          ('last ' + app.css_len_text(6.3), 1.0))
    sent = len([c_ for c_ in fake.sent if c_[:1] == b'T'])
    app._tap_tick(0)
    app._tap_tick(0)
    check('the panel never sends a second pass', len([c_ for c_ in fake.sent if c_[:1] == b'T']), sent)

    # chips on the way: stalls at different depths, then the depth is reached
    app.save_speed_pad(tap_mode='depth')
    app.tap_startstop()
    check('next START is a new hole', (last_T()[5], app._tap_pecks), (0, 0))
    node(1, 0, 3.0)
    node(5, 0, 3.0, 3.0)
    node(1, 0, 5.0, 3.0)
    node(5, 0, 6.0, 6.0)
    node(1, 0, 8.0, 6.0)
    node(2, 1, 9.0, 10.0)
    node(3, 1, -2.0, 10.0)
    check('depth reached after two chip breaks', (app.tap_state, app.tap_big_label, app.tap_big_text, app._tap_pecks),
          ('done', 'Depth', app.css_len_text(10.0), 2))
    app.tap_startstop()
    node(1, 0, 3.0)
    node(2, 2, 3.0, 4.0)
    node(3, 2, -2.0, 4.0)
    check('depth mode, stalled out early: says short', (app.tap_big_label, app.tap_big_text),
          ('Short of depth', app.css_len_text(4.0)))
    app.tap_startstop()
    node(1, 0, 3.0)
    node(2, 10, 3.0, 7.0)
    node(3, 10, -2.0, 7.0)
    check('too many stalls: gave up', (app.tap_state, app.tap_big_label, app.tap_big_text),
          ('done', 'Gave up at', app.css_len_text(7.0)))
    app.save_speed_pad(tap_mode='bottom', tap_peck=3.0, tap_confirm=3)
    app.tap_startstop()
    cmd = [c_ for c_ in fake.sent if c_[:1] == b'T'][-1]
    pk, confirm, same = struct.unpack('<HBB', cmd[16:20])
    check('chip break and stall count follow the setup', (round(pk * 64 / cpt, 1), confirm), (3.0, 3))
    node(1, 0, 1.0)
    node(2, 1, 9.0, 10.0)
    node(3, 1, -2.0, 10.0)
    app.save_speed_pad(tap_peck=2.0, tap_confirm=2)

    # STOP mid-hole, then REVERSE OUT
    app.tap_startstop()
    node(1, 0, 4.0)
    check('while tapping the button is STOP', app.tap_btn_text, 'STOP')
    app.tap_startstop()
    check('STOP sends t', fake.sent[-1], b't')
    node(4, 3, 4.0)
    check('stopped: tap left in the hole', (app.tap_state, app.tap_badge, app.tap_btn_text, app.tap_big_label),
          ('stopped', 'STOPPED', 'REVERSE', 'Stopped'))
    app.tap_exit()
    check('EXIT allowed when stopped', app.tap_mode, False)
    app.tap_activate()
    app.tap_startstop()                      # START
    node(1, 0, 4.0)
    app.tap_startstop()                      # STOP
    node(4, 3, 4.0)
    app.tap_startstop()                      # REVERSE
    check('REVERSE sends U', fake.sent[-1], b'U')
    node(2, 9, 1.0)
    node(3, 9, -2.0, 0.0)
    check('backed out, says from how deep', (app.tap_state, app.tap_big_label, app.tap_big_text),
          ('done', 'Backed out from', app.css_len_text(4.0)))

    # tap FWD / REV: hold to run at half the tapping speed (100 -> 50)
    c = app.tap_config()
    want = min(app.NODE_JOG_MAX, int(round(c['rpm'] / 2.0 * c['eff_ratio'])))
    app._tap_tick(0)
    check('tap jog: shows half the tap speed', app.tap_jog_shown, int(round(want / c['eff_ratio'])))
    check('tap jog: usable when done, lever OFF', app.tap_jog_ok, True)
    check('tap jog FWD held: jogs forward at it', (app.tap_jog_press('fwd'), app.tap_jogging, fake.sent[-1]),
          (True, 'fwd', b'J' + struct.pack('<h', want)))
    check('tap jog: readout shows it', app.rpm_str, '%04d' % app.tap_jog_shown if app.mode == 'rpm' else app.rpm_str)
    n = len(fake.sent)
    app._tap_jog_tick(0)
    check('tap jog: keep-alive repeats', fake.sent[n:], [b'J' + struct.pack('<h', want)])
    check('tap jog: JOG button refused meanwhile', app.jog_press(), False)
    check('tap jog: the other direction refused meanwhile', app.tap_jog_press('rev'), False)
    n = len(fake.sent)
    app.tap_startstop()
    check('tap jog: START does nothing meanwhile', fake.sent[n:], [])
    app.tap_jog_release()
    check('tap jog released: stop sent', (app.tap_jogging, fake.sent[-1]), ('', b'j'))
    check('tap jog REV held: jogs in reverse', (app.tap_jog_press('rev'), fake.sent[-1]),
          (True, b'J' + struct.pack('<h', -want)))
    app.tap_exit()
    check('tap jog: EXIT stops it', (app.tap_jogging, fake.sent[-1], app.tap_mode), ('', b'j', False))
    app.tap_activate()
    fake.switch = 'fwd'
    app._poll_ui(0)
    check('tap jog: refused with the lever not OFF', app.tap_jog_press('fwd'), False)
    fake.switch = 'neutral'
    app._poll_ui(0)

    # jogging after a STOP: a node that follows the tap (3.19) moves the
    # depth and the bar with it; an older one can't, so REVERSE is refused
    def node_t(state, reason=0, turns=0.0, peak=0.0):
        fake.tap = {'state': state, 'reason': reason, 'counts': int(turns * cpt), 'peak': int(peak * cpt)}
        app._tap_tick(0)
    app.tap_startstop()                          # START
    node_t(1, 0, 3.0)
    app.tap_startstop()                          # STOP
    node_t(4, 3, 3.0)
    check('jog after stop: stopped at 3 turns', (app.tap_state, app.tap_big_label), ('stopped', 'Stopped'))
    fake.node_version = 'node 3.19'
    app.tap_jog_press('fwd')
    node_t(4, 3, 4.0)
    check('jog FWD (node 3.19): depth goes up live', (app.tap_big_label, app.tap_big_text),
          ('Depth  jogged', app.css_len_text(app.tap_counts_to_mm(int(4.0 * cpt), app.tap_config()))))
    app.tap_jog_release()
    app.tap_jog_press('rev')
    node_t(4, 3, 2.5)
    app.tap_jog_release()
    check('jog REV: depth goes down, still shown after release', app.tap_big_text,
          app.css_len_text(app.tap_counts_to_mm(int(2.5 * cpt), app.tap_config())))
    n = len(fake.sent)
    check('REVERSE allowed after the jog (node follows)', (app.tap_reverse(), fake.sent[n:]), (True, [b'U']))
    node_t(2, 9, 1.0)
    node_t(3, 9, -2.0, 2.5)
    check('backed out: the jog display ends', app.tap_big_label, 'Backed out from')
    # the same on an older node
    fake.node_version = 'node 3.18'
    app.tap_startstop()
    node_t(1, 0, 3.0)
    app.tap_startstop()
    node_t(4, 3, 3.0)
    app.tap_jog_press('fwd')
    node_t(4, 3, 3.0)                            # 3.18 does not follow: counts stay
    app.tap_jog_release()
    n = len(fake.sent)
    check('older node: REVERSE after a jog refused, says why', (app.tap_reverse(), fake.sent[n:], app.tap_big_label),
          (False, [], 'Jogged: back out with REV'))
    app.tap_jog_press('rev')
    app.tap_jog_release()
    app.tap_exit()
    app.tap_activate()
    fake.node_version = 'node 3.17'
    fake.tap = {'state': 0, 'reason': 0, 'counts': 0, 'peak': 0}

    # the card's top line and the button: one line, nothing cut off, for
    # every thread in the table beside the widest badge
    from kivy.core.text import Label as CoreLabel
    card = [w for w in app.root_layout.walk() if type(w).__name__ == 'TapCard'][0]
    btns = [w for w in app.root_layout.walk() if type(w).__name__ == 'TapButtons'][0]

    def text_w(text, lbl):
        cl = CoreLabel(text=text, font_size=lbl.font_size, font_name=lbl.font_name)
        cl.refresh()
        return cl.texture.width

    app.tap_state = 'out'
    node(2, 9, 1.0)
    pump()
    check('widest badge showing', app.tap_badge, 'BACK OUT')
    setup = card.ids.setup
    worst = ('', 0)
    for th in tapdata.BY_KEY.values():
        cfg = dict(app.tap_config(), thread=th, rpm=999, bg=True)
        w = text_w(app.tap_card_text(cfg), setup)
        if w > worst[1]:
            worst = (app.tap_card_text(cfg), w)
    for unit, pitch in (('tpi', 11.5), ('mm', 1.75)):
        cfg = dict(app.tap_config(), thread=None, unit=unit, pitch=pitch, rpm=999, bg=True)
        w = text_w(app.tap_card_text(cfg), setup)
        if w > worst[1]:
            worst = (app.tap_card_text(cfg), w)
    check('longest setup line fits beside the widest badge (%s)' % worst[0], worst[1] <= setup.width, True)
    check('badge and setup do not overlap', card.ids.badge.right <= setup.x, True)
    node(3, 9, -2.0, 0.0)
    check('REVERSE fits its button', text_w('REVERSE', btns.ids.go) <= btns.ids.go.width - 16, True)

    # to a depth
    app.save_speed_pad(tap_mode='depth', tap_depth_mm=5.0)
    app.tap_startstop()
    node(1, 0, 2.0)
    node(3, 1, -2.0, 5.0)
    check('depth reached', (app.tap_state, app.tap_big_label, app.tap_big_text), ('done', 'Depth', app.css_len_text(5.0)))

    # the node refuses (e.g. drive enabled) -> say so
    app.tap_startstop()
    app._tap_sent_at -= 3
    app._tap_tick(0)
    check('node refused the pass', (app.tap_state, app.tap_big_label), ('done', 'Node refused the pass'))

    # EN during a pass stops it; EXIT is refused while running
    app.tap_startstop()
    node(1, 0, 1.0)
    app.toggle_enable()
    check('EN during a pass = STOP', fake.sent[-1], b't')
    app.tap_exit()
    check('EXIT refused while tapping', app.tap_mode, True)
    node(4, 3, 1.0)
    app.tap_exit()
    check('EXIT after the stop', (app.tap_mode, app.tap_state), (False, ''))

    # back gear: counts, motor speed, cap and drag all go through the back gear
    app.save_speed_pad(tap_thread='1/2-13', tap_mode='depth', tap_depth_mm=12.7, tap_rpm=40,
                       tap_tlim_manual=0, tap_bg=False,
                       tap_drag={'50': 14, '100': 18}, tap_drag_bg={})
    c = app.tap_config()
    check('direct: 1/2-13 capped by the lathe', (c['tlim'], c['drag']), (300, 14))
    app.settings['back_gear_ratio'] = 0
    app.save_speed_pad(tap_bg=True)
    c = app.tap_config()
    check('back gear not calibrated: refused, says where to calibrate',
          'CALIBRATE BACK GEAR' in app.tap_problem(c), True)
    app.settings['back_gear_ratio'] = round(app.ratio * 7.0, 3)
    c = app.tap_config()
    eff = round(app.ratio * 7.0, 3)
    check('back gear: effective ratio', round(c['eff_ratio'], 4), round(eff, 4))
    check('back gear: no bg drag measured -> none used', c['drag'], None)
    check('back gear: 90 % of the breaking torque through the back gear',
          c['tlim'], int(round(tapdata.pct_of_spindle(540, 6.0, eff))))
    check('back gear: counts per spindle turn', app.tap_counts_per_turn(c), 10000 * eff)
    check('back gear: max tapping rpm', app.tap_max_rpm(c), int(min(app.max_rpm, 1000) / eff))
    app.tap_activate()
    check('back gear shown on the card', app.tap_setup_text.endswith('BG'), True)
    app.tap_startstop()
    speed, tlim, target, margin, stall_ms, keep = last_T()
    check('back gear pass: motor speed, cap, depth counts',
          (speed, tlim, target), (round(40 * eff), c['tlim'], round(12.7 / (25.4 / 13) * 10000 * eff)))
    node(1, 0, 7.0)                  # the helper counts direct-drive turns: 7 of them = 1 back-gear turn
    check('back gear depth readout in spindle turns', app.tap_big_text, app.css_len_text(25.4 / 13))
    app.tap_stop()
    node(4, 3, 1.0)
    app.tap_exit()
    app.save_speed_pad(tap_bg=False)
    check('back to direct', round(app.tap_config()['eff_ratio'], 4), round(app.ratio, 4))

    app.servo, app.dro = old_servo, old_dro
    Clock.schedule_once(picker_setup, 0.2)


def find_widget(root, cls_name, text):
    for w in root.walk():
        if type(w).__name__ == cls_name and getattr(w, 'text', None) == text:
            return w
    return None


def tap_on(w):
    x, y = w.to_window(w.center_x, w.center_y)
    Tap(x, y).tap()


def picker_setup(dt):
    # the thread picker with real taps, on top of the Tap setup popup
    fake = FakeNode()
    app._picker_saved = (app.servo, app.dro)
    app.servo, app.dro = m.NodeServo(fake), fake
    app.save_speed_pad(tap_thread='1/4-20')
    app.open_tap()
    app.open_threads()
    Clock.schedule_once(picker_taps, 0.4)          # let it lay out


def picker_taps(dt):
    th = app._threads
    tap_on(find_widget(th, 'SegButton', 'UNF'))
    check('picker: real tap on the UNF tab', th.family, 'UNF')
    tap_on(find_widget(th, 'SegButton', 'Metric'))
    check('picker: real tap on the Metric tab', th.family, 'M')
    Clock.schedule_once(picker_taps2, 0.3)


def picker_taps2(dt):
    th = app._threads
    m8 = find_widget(th, 'PickButton', 'M8')
    tap_on(m8)
    check('picker: real tap on a size picks it at once and lights it', (app.tap_config()['thread_key'], m8.active),
          ('M8x1.25', True))
    th._picked()
    check('picker: then it closes', app._threads, None)
    app.open_threads()
    th._picked()
    check('a stale close does not shut a re-opened picker', app._threads is not None, True)
    Clock.schedule_once(picker_taps3, 0.4)


def picker_taps3(dt):
    th = app._threads
    close = [w for w in th.walk() if type(w).__name__ == 'IconButton'][0]
    tap_on(close)
    check('picker: one real tap on the close button closes it', app._threads, None)
    app.close_tap()
    app.servo, app.dro = app._picker_saved
    press_feedback()


def press_feedback():
    # a popup opens / closes a moment after the tap, so the pressed button is seen
    m.PRESS_SHOW_S = 0.15
    app.open_drill()
    check('feedback: the popup is not drawn in the same instant', app._drill.parent, None)
    Clock.schedule_once(press_feedback2, 0.4)


def press_feedback2(dt):
    dr = app._drill
    check('feedback: then it is', dr.parent is app.stage, True)
    dr.set_unit('inch')
    b = find_widget(dr, 'FlatButton', '1/4')
    tap_on(b)
    from kivy.lang import Builder
    Builder.sync()
    drawn = [tuple(round(v, 2) for v in i.rgba) for i in b.canvas.before.children if hasattr(i, 'rgba')]
    check('feedback: a tapped drill size goes straight to blue (no grey press)', drawn, [(0, 0.5, 1, 1)])
    check('feedback: and the picked size stays blue', (dr.size_text, tuple(b.fill)), ('1/4 in', (0, 0.5, 1, 1)))
    app.close_drill()
    check('feedback: closing drops it from the app at once', app._drill, None)
    check('feedback: but it stays on screen a moment', dr.parent is app.stage, True)
    Clock.schedule_once(lambda dt: press_feedback3(dr, b), 0.4)


def press_feedback3(dr, b):
    check('feedback: then it is gone', dr.parent, None)
    check('feedback: and the size button is back to normal', b.state, 'normal')
    app.open_tools()
    app.close_tools()
    Clock.schedule_once(lambda dt: press_feedback4(), 0.4)


def press_feedback4():
    check('feedback: a popup closed before it showed is never left up',
          [type(w).__name__ for w in app.stage.children if type(w).__name__ == 'ToolsOverlay'], [])
    m.PRESS_SHOW_S = 0
    print('RESULT:', 'ALL PASS' if not fails else fails)
    app.stop()


Clock.schedule_once(run, 1.0)
app.run()
