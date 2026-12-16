# STM32 Simulator — STM32F401CCU6 "Blackpill" (no board needed)

Paste the **main.c** that STM32CubeIDE generated, press **▶ Run**, and watch the pins, LED, timers,
FreeRTOS tasks and UART on a virtual Blackpill. Built on the Renode emulator, so it runs your real compiled code.

## 1. Install (once)
| What | Where | Why |
|---|---|---|
| **Python 3.10+** | python.org/downloads — tick **"Add python.exe to PATH"** | runs the simulator window |
| **Renode** (Windows `.msi`) | github.com/renode/renode/releases | the emulator |
| **STM32CubeIDE** *or* Arm GNU Toolchain | st.com / developer.arm.com | the C compiler (you probably already have CubeIDE) |

HAL drivers, CMSIS and FreeRTOS are already inside the `vendor` folder.

## 2. Start
Double-click **START SIMULATOR.bat**. A window opens. (The first Run compiles the HAL library once, ~20 s.)
The **⚙ Setup** button shows whether everything was found.

## 3. Use
1. In CubeIDE open `Core/Src/main.c`, press **Ctrl+A, Ctrl+C**; in the simulator press **📋 Paste main.c** (or Ctrl+V into the editor,
   drag & drop the file, or **📂 Open → whole CubeIDE project**).
2. Read **Problems** under the code — mistakes are explained while you type (click one to jump to the line).
3. **▶ Run** (Ctrl+Enter). Pins light up live: yellow = HIGH, dark = LOW, green = input, purple = timer/UART pin.
4. **KEY** button = PA0 (hold it). Click any green input lamp/pin to switch it HIGH/LOW.
5. Tabs: **Signals** (logic analyzer) · **Timers & clocks** (calculated *and* live periods) · **FreeRTOS** (which task runs) ·
   **Console** (printf / UART) · **Code check** (what your code configures) · **Generated files**.

Only main.c is needed: the simulator writes what CubeMX would have generated next to it (main.h, stm32f4xx_it.c,
stm32f4xx_hal_msp.c, the TIM time base, FreeRTOSConfig.h). PWM/UART pins use CubeMX's default pins
(listed under *Code check → Filled in automatically*). If your code uses pin labels like `LED_Pin`, pick their pins in *Code check*.

## Board facts
* STM32F401CCU6, 25 MHz HSE crystal, HSI 16 MHz, max 84 MHz, APB1 max 42 MHz.
* On-board LED **PC13 lights when the pin is LOW**. KEY button **PA0 → GND** (configure a pull-up).

## Limits
Simulated: CPU, GPIO, EXTI, NVIC, SysTick, RCC clocks, timers (interrupts, PWM, output compare), UART, FreeRTOS.
Not simulated: ADC values, I2C/SPI devices, DMA, USB. Busy loops `for(i=0;i<100000;i++)` run at an approximate speed —
`HAL_Delay`, `osDelay` and timers are exact.

## Command line (optional)
    python -m sim.headless examples\ex01_blink_pc13.c --seconds 3 --press PA0@1.0-1.2
