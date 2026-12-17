# Shared by Renode hooks: derive SYSCLK/HCLK/PCLK/timer clocks from RCC registers and apply them.
HPRE = {8: 2, 9: 4, 10: 8, 11: 16, 12: 64, 13: 128, 14: 256, 15: 512}
PPRE = {4: 2, 5: 4, 6: 8, 7: 16}
F4_APB1_TIM = ['timer2', 'timer3', 'timer4', 'timer5']
F4_APB2_TIM = ['timer1', 'timer9', 'timer10', 'timer11']
F1_APB1_TIM = ['timer2', 'timer3', 'timer4', 'timer5', 'timer6', 'timer7', 'timer12', 'timer13', 'timer14']
F1_APB2_TIM = ['timer1', 'timer8', 'timer9', 'timer10', 'timer11']
state = {'clocks': None}
try:
    import clr
    from System.Reflection import BindingFlags
    _FL = BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Public
except Exception:
    clr = None

def _set_timer(t, f):
    t.Frequency = f
    if clr is None:
        return
    try:   # capture/compare channels run on their own LimitTimer - keep them in step (PWM duty)
        fi = clr.GetClrType(type(t)).GetField('channels', _FL)
        for ch in fi.GetValue(t):
            ch.GetType().GetField('Timer', _FL).GetValue(ch).Frequency = f
    except Exception:
        pass

def compute(m, board):
    rd = m.SystemBus.ReadDoubleWord
    if board == 'blackpill':
        cfgr = rd(0x40023808); pll = rd(0x40023804)
        sws = (cfgr >> 2) & 3
        if sws == 1:
            sys = 25000000
        elif sws == 2:
            src = 25000000 if (pll >> 22) & 1 else 16000000
            mdiv = pll & 0x3F or 1; n = (pll >> 6) & 0x1FF; p = 2 * (((pll >> 16) & 3) + 1)
            sys = src // mdiv * n // p
        else:
            sys = 16000000
        hpre = (cfgr >> 4) & 0xF; p1 = (cfgr >> 10) & 7; p2 = (cfgr >> 13) & 7
    else:
        cfgr = rd(0x40021004)
        sws = (cfgr >> 2) & 3
        if sws == 2:
            src = (8000000 // (2 if (cfgr >> 17) & 1 else 1)) if (cfgr >> 16) & 1 else 4000000
            mul = min(((cfgr >> 18) & 0xF) + 2, 16)
            sys = src * mul
        else:
            sys = 8000000
        hpre = (cfgr >> 4) & 0xF; p1 = (cfgr >> 8) & 7; p2 = (cfgr >> 11) & 7
    hclk = sys // HPRE.get(hpre, 1)
    d1 = PPRE.get(p1, 1); d2 = PPRE.get(p2, 1)
    pclk1 = hclk // d1; pclk2 = hclk // d2
    tim1 = pclk1 * (1 if d1 == 1 else 2); tim2 = pclk2 * (1 if d2 == 1 else 2)
    return (sys, hclk, pclk1, pclk2, tim1, tim2)

def sync(m, board):
    c = compute(m, board)
    if c == state['clocks'] or c[1] < 100000:
        return None
    state['clocks'] = c
    sys, hclk, pclk1, pclk2, tim1, tim2 = c
    m['sysbus.nvic'].Frequency = hclk
    try:
        m['sysbus.cpu'].PerformanceInMips = max(1, hclk // 1000000)
    except Exception:
        pass
    a1, a2 = (F4_APB1_TIM, F4_APB2_TIM) if board == 'blackpill' else (F1_APB1_TIM, F1_APB2_TIM)
    for names, f in ((a1, tim1), (a2, tim2)):
        for nm in names:
            try:
                _set_timer(m['sysbus.' + nm], f)
            except Exception:
                pass
    return c
