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
If you downloaded the ZIP (*Code → Download ZIP*), **extract it first** (right-click → *Extract All…*, or WinRAR
*Extract to…*) — starting the .bat from inside the ZIP does not work. Then double-click **START SIMULATOR.bat**. A window opens. (The first Run compiles the HAL library once, ~20 s.)
The **⚙ Setup** button shows whether everything was found.

## 3. Use
1. In CubeIDE open `Core/Src/main.c`, press **Ctrl+A, Ctrl+C**; in the simulator press **📋 Paste main.c** (or Ctrl+V into the editor,
   drag & drop the file, or **📂 Open → whole CubeIDE project**).
2. Read **Problems** under the code — mistakes are explained while you type (click one to jump to the line).
3. **▶ Run** (Ctrl+Enter). Pins light up live: yellow = HIGH, dark = LOW, green = input, purple = timer/UART pin.
4. **KEY** button = PA0 (hold it). Click any green input lamp/pin to switch it HIGH/LOW.
5. Tabs: **Signals** (logic analyzer) · **Timers & clocks** (calculated *and* live periods) · **FreeRTOS** (which task runs) ·
   **Console** (printf / UART) · **Code check** (what your code configures) · **Generated files**.

### Circuit editor (like Wokwi)
The **🔌 Circuit** view shows the real Blackpill with its header pins. Add parts with **＋ LED / RGB LED / Push button /
Switch / Resistor / 7-segment / Buzzer**, then click a leg and a pin to connect a wire. Everything reacts live:
* LED: anode **A** → pin, cathode **K** → GND lights on HIGH (or A → 3V3, K → pin lights on LOW). PWM = brightness.
* Button/switch between a pin and **GND** (use `GPIO_PULLUP`) or **3V3** (use `GPIO_PULLDOWN`) drives the input.
* A pin that outputs HIGH wired straight to GND is shown as a **short circuit**.
* **⚡ Auto-wire from code** puts an LED on every output pin and a button on every input pin of your MX_GPIO_Init.
* Drag parts to move, select + `Del` deletes, `R` rotates, mouse wheel zooms. ⤓ / ⤒ save and load `circuit.json`.

Only main.c is needed: the simulator writes what CubeMX would have generated next to it (main.h, stm32f4xx_it.c,
stm32f4xx_hal_msp.c, the TIM time base, FreeRTOSConfig.h). PWM/UART pins use CubeMX's default pins
(listed under *Code check → Filled in automatically*). If your code uses pin labels like `LED_Pin`, pick their pins in *Code check*.

## Windows warnings (safe to continue)
* **"Windows protected your PC"** when starting `START SIMULATOR.bat`: Windows shows this for any unsigned `.bat`
  downloaded from the internet (e.g. *Code → Download ZIP*). Click **More info → Run anyway**.
  To stop it for good: right-click the ZIP → **Properties** → tick **Unblock** → OK *before* extracting, or run this
  in PowerShell inside the extracted folder: `Get-ChildItem -Recurse | Unblock-File`.
  Cloning with `git clone https://github.com/Alem1401/STM-EMULATOR.git` avoids the warning completely.
* **"Windows Defender Firewall has blocked some features"** for Python or Renode: the simulator only uses the local
  address `127.0.0.1` (nothing goes to the internet), so **Cancel** or **Allow** both work.

## Board facts
* STM32F401CCU6, 25 MHz HSE crystal, HSI 16 MHz, max 84 MHz, APB1 max 42 MHz.
* On-board LED **PC13 lights when the pin is LOW**. KEY button **PA0 → GND** (configure a pull-up).

## Limits
Simulated: CPU, GPIO, EXTI, NVIC, SysTick, RCC clocks, timers (interrupts, PWM, output compare), UART, FreeRTOS.
Not simulated: ADC values, I2C/SPI devices, DMA, USB. Busy loops `for(i=0;i<100000;i++)` run at an approximate speed —
`HAL_Delay`, `osDelay` and timers are exact.

## Command line (optional)
    python -m sim.headless examples\ex01_blink_pc13.c --seconds 3 --press PA0@1.0-1.2
