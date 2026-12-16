# Minimal STM32F1 RCC model: registers keep written values, ready flags follow enable bits.
if request.IsInit:
    regs = {0x00: 0x00000083, 0x04: 0, 0x08: 0, 0x0C: 0, 0x10: 0, 0x14: 0x14,
            0x18: 0, 0x1C: 0, 0x20: 0, 0x24: 0x0C000000}
elif request.IsRead:
    request.Value = regs.get(request.Offset, 0)
elif request.IsWrite:
    off = request.Offset
    v = request.Value
    if off == 0x00:   # CR: HSIRDY/HSERDY/PLLRDY mirror HSION/HSEON/PLLON
        v &= ~((1 << 1) | (1 << 17) | (1 << 25))
        if v & (1 << 0):  v |= (1 << 1)
        if v & (1 << 16): v |= (1 << 17)
        if v & (1 << 24): v |= (1 << 25)
    elif off == 0x04: # CFGR: SWS mirrors SW
        v = (v & ~(3 << 2)) | ((v & 3) << 2)
    regs[off] = v
