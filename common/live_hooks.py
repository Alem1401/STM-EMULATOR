# Loaded into Renode's monitor for the live GUI. Records pin edges and answers snap() with a JSON snapshot.
import sys as _sys
_sys.path.append(COMMON_DIR)
import clocksync, json
m = self.Machine
BOARD = BOARD_NAME
def _t():
    return m.ElapsedVirtualTime.TimeElapsed.TotalMilliseconds
_pins = {}
_edges = []
_ports = {}
def _mk(st, key):
    def h(s):
        v = 1 if s else 0
        if v == st[0]:
            return
        t = _t()
        if st[0]:
            st[2] += t - st[1]
        st[1] = t; st[0] = v; st[3] += 1
        if len(_edges) < 3000:
            _edges.append((key, round(t, 4), v))
    return h
for _p in PORTS:
    try:
        _ports[_p] = m['sysbus.gpioPort' + _p]
    except Exception:
        continue
    for _n in range(16):
        _st = [0, 0.0, 0.0, 0]
        _pins[_p + str(_n)] = _st
        _ports[_p].Connections[_n].AddStateChangedHook(_mk(_st, _p + str(_n)))
_uart = []
def _mku(name):
    def h(c):
        _uart.append((name, int(c)))
    return h
_uarts = []
for _u in ['usart1', 'usart2', 'usart6', 'usart3']:
    try:
        m['sysbus.' + _u].CharReceived += _mku(_u)
        _uarts.append(_u)
    except Exception:
        pass
_last = [0.0]
_rd = m.SystemBus.ReadDoubleWord
def _regs(base, offs):
    return [int(_rd(base + o)) for o in offs]
GPIO_OFFS = [0x00, 0x04, 0x0C, 0x10, 0x14, 0x20, 0x24]   # MODER OTYPER PUPDR IDR ODR AFRL AFRH
TIM_OFFS = [0x00, 0x0C, 0x10, 0x18, 0x1C, 0x20, 0x24, 0x28, 0x2C, 0x34, 0x38, 0x3C, 0x40]
TIMERS = [('TIM1', 0x40010000), ('TIM2', 0x40000000), ('TIM3', 0x40000400), ('TIM4', 0x40000800),
          ('TIM5', 0x40000C00), ('TIM9', 0x40014000), ('TIM10', 0x40014400), ('TIM11', 0x40014800)]
GPIO_BASES = {'A': 0x40020000, 'B': 0x40020400, 'C': 0x40020800, 'D': 0x40020C00, 'E': 0x40021000, 'H': 0x40021C00}
MEM = MEM_LIST
def _mem():
    out = {}
    for name, addr, size in MEM:
        try:
            out[name] = ''.join('%02x' % x for x in bytearray(m.SystemBus.ReadBytes(addr, size)))
        except Exception:
            pass
    return out
def snap():
    clocksync.sync(m, BOARD)
    t = _t()
    dt = max(t - _last[0], 1e-6)
    _last[0] = t
    pins = {}
    for k, st in _pins.items():
        hi = st[2] + ((t - st[1]) if st[0] else 0.0)
        pins[k] = [st[0], round(hi / dt, 3), st[3]]
        st[2] = 0.0; st[1] = t; st[3] = 0
    edges = list(_edges)
    del _edges[:]
    uart = {}
    for name, c in _uart:
        uart.setdefault(name, []).append(c)
    del _uart[:]
    out = {
        't': float(t), 'pc': int(m['sysbus.cpu'].PC.RawValue), 'pins': pins, 'edges': edges, 'uart': uart,
        'gpio': dict((p, _regs(b, GPIO_OFFS)) for p, b in GPIO_BASES.items()),
        'rcc': _regs(0x40023800, [0x00, 0x04, 0x08, 0x30, 0x40, 0x44]),
        'tim': dict((n, _regs(b, TIM_OFFS)) for n, b in TIMERS),
        'nvic': _regs(0xE000E100, [0, 4, 8]),
        'clocks': [int(x) for x in (clocksync.state['clocks'] or [])],
        'lr': int(m['sysbus.cpu'].LR.RawValue), 'mem': _mem(),
    }
    print('SNAP ' + json.dumps(out))
print('LIVE_HOOKS_OK')
