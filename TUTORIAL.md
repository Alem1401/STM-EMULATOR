# STM32F401 with HAL and FreeRTOS — a guided tutorial

Welcome. In this tutorial we build up, piece by piece, a small but complete embedded program: a Blackpill board running
at a clock we choose ourselves, a timer that ticks every 300 ms, and FreeRTOS tasks that react to that timer and switch LEDs.
Every idea is shown on a concrete example, and wherever it helps there is a small animation you can play with.

All examples share one reference project: **HSI → PLL 80 MHz → AHB /8 = 10 MHz**, outputs **PA1–PA5**, **TIM3**, and
**FreeRTOS** (CMSIS_V2). In the simulator, the green **▶ Load** buttons put a lesson's program into the editor —
press **▶ Run** and watch the pins in the **Signals** tab while you read.

---

## 1. How a CubeMX program is put together

Before we write a single line of our own, let us look at the skeleton STM32CubeMX generates. The order of these calls
is not arbitrary — each step prepares something the next step needs:

```c
HAL_Init();               // 1. the HAL itself: tick counter, interrupt priority grouping
SystemClock_Config();     // 2. how fast the chip runs (oscillators, PLL, bus dividers)
MX_GPIO_Init();           // 3. the pins - their clocks must already be running
MX_TIM3_Init();           // 4. every peripheral you enabled
osKernelInitialize();     // 5. FreeRTOS: now create mutexes, semaphores, queues, tasks ...
osKernelStart();          // 6. hand the CPU over to the scheduler - this call never returns
```

Think of step 6 as a door that closes behind you: once the scheduler runs, the CPU only ever executes **tasks** and
**interrupts**. Any line you write *after* `osKernelStart()` will simply never run.

<!-- check: You add HAL_GPIO_TogglePin(GPIOA, GPIO_PIN_1) right after osKernelStart(). What happens? | It toggles PA1 once after the tasks start | *Nothing - that line is never reached | It toggles PA1 forever -> osKernelStart() starts the scheduler and never returns, so the line below it is dead code. Put the toggle inside a task. -->

### Where your own code goes

CubeMX regenerates `main.c` every time you change a pin or the clock. Everything it generated is rewritten — except
the text between `/* USER CODE BEGIN x */` and `/* USER CODE END x */`. Those islands are yours:

| You want to add… | Put it in section |
|---|---|
| `#include "task.h"`, `"semphr.h"` | `Includes` |
| global variables and handles (`TaskHandle_t task1handler;`) | `PV` |
| prototypes of your task functions | `PFP` |
| `mutex = xSemaphoreCreateMutex();` | `RTOS_MUTEX` |
| `xSemaphoreCreateBinary()`, queues | `RTOS_SEMAPHORES`, `RTOS_QUEUES` |
| `xTaskCreate(...)` | `RTOS_THREADS` |
| `HAL_TIM_Base_Start_IT(&htim3);` | `RTOS_EVENTS` (the tasks already exist there) |
| the task functions themselves | `4` |
| your part of `HAL_TIM_PeriodElapsedCallback` | `Callback 0` / `Callback 1` |

<!-- check: Where should xTaskCreate(...) go so that CubeMX does not delete it on the next regeneration? | Directly under osKernelInitialize(), outside any section | *Between USER CODE BEGIN RTOS_THREADS and USER CODE END RTOS_THREADS | After osKernelStart() -> Only code inside USER CODE sections survives regeneration, and RTOS_THREADS is the place where CubeMX itself creates its tasks. -->

> With FreeRTOS enabled, CubeMX moves the HAL time base from SysTick to **TIM10** (FreeRTOS needs SysTick for itself).
> That is why the generated callback contains `if (htim->Instance == TIM10) { HAL_IncTick(); }` — keep that part.

---

## 2. The clock tree — where 10 MHz comes from

A microcontroller does nothing without a clock, and the clock it runs on is *our choice*. Here is the configuration of
our reference project:

```c
RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSI;   // HSI: internal 16 MHz oscillator
RCC_OscInitStruct.PLL.PLLM = 8;
RCC_OscInitStruct.PLL.PLLN = 80;
RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV2;
RCC_ClkInitStruct.SYSCLKSource   = RCC_SYSCLKSOURCE_PLLCLK;
RCC_ClkInitStruct.AHBCLKDivider  = RCC_SYSCLK_DIV8;
RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV1;
RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV1;
```

Follow the signal from left to right. The PLL first **divides** (to get a small, clean reference), then **multiplies**
(to get a high frequency), then divides again. Change the numbers below and watch every downstream frequency follow:

<!-- widget:clocktree -->

Worked through by hand:

| Stage | Calculation | Result |
|---|---|---|
| PLL input | 16 MHz / M = 16 / 8 | **2 MHz** (allowed: 1–2 MHz) |
| VCO | 2 MHz × N = 2 × 80 | **160 MHz** (allowed: 100–432 MHz) |
| SYSCLK | 160 MHz / P = 160 / 2 | **80 MHz** (maximum 84 MHz) |
| HCLK — CPU and SysTick | 80 MHz / AHB = 80 / 8 | **10 MHz** |
| PCLK1, PCLK2 | 10 MHz / 1 | 10 MHz |
| Timer clock | APB divider is 1 → equal to PCLK | **10 MHz** |

One rule surprises almost everybody: **if an APB prescaler is not 1, the timers on that bus run at twice the PCLK.**
The silicon does this so timers keep a fine resolution even when the bus is slowed down.

<!-- check: SYSCLK = 84 MHz, AHB /1, APB1 /2. At what frequency does TIM3 (an APB1 timer) count? | 42 MHz | *84 MHz | 21 MHz -> PCLK1 = 84 / 2 = 42 MHz, but because the APB1 prescaler is not 1 the timer clock is 2 × 42 = 84 MHz. -->

<details><summary>Try it: HSE 25 MHz, M = 25, N = 336, P = 4, AHB /1, APB1 /2 — what is the TIM3 clock?</summary>

25 / 25 = 1 MHz → × 336 = 336 MHz → / 4 = **84 MHz** SYSCLK. APB1 = 84 / 2 = 42 MHz; the prescaler is not 1, so TIM3 counts at **84 MHz**.
</details>

---

## 3. Timers — prescaler, period and how to calculate them

A hardware timer is nothing more than a **counter fed by a clock**. Two registers shape its behaviour:

- **PSC — the prescaler.** The timer clock first goes through a divider: the counter advances by one only every
  **PSC + 1** clock pulses. Think of a gearbox that slows the motor down.
- **ARR — the auto-reload (period).** The counter goes **0, 1, 2 … ARR** and then wraps back to 0. That wrap is the
  *update event*; with `HAL_TIM_Base_Start_IT()` it produces an interrupt, which ends up in `HAL_TIM_PeriodElapsedCallback()`.

Watch both stages at work. The small numbers make it slow enough to follow every step; the LED changes at each update event:

<!-- widget:timer -->

From that picture the formula writes itself:

```
f_counter = f_timer / (PSC + 1)
T_update  = (PSC + 1) × (ARR + 1) / f_timer
```

### Our TIM3: PSC = 9999, ARR = 299
1. The timer clock is **10 MHz** (section 2).
2. 10 000 000 / (9 999 + 1) = **1 000 Hz** — the counter advances once every **1 ms**.
3. 1 000 / (299 + 1) = **3.33 Hz** — the counter wraps, and the interrupt fires, every **300 ms**.

With ARR = 999 instead, the same timer would fire every **1 000 ms**.

**Why "+ 1"?** Both registers count from zero. PSC = 9 999 divides by 10 000; ARR = 299 means 300 counts (0 … 299).

### The method, from a wanted time to PSC and ARR
1. Find the **timer clock** (section 2).
2. Choose a convenient counter frequency. **1 kHz** is the friendliest: one count is one millisecond.
   **PSC = f_timer / 1 000 − 1** → at 10 MHz, PSC = **9 999**.
3. **ARR = wanted time in ms − 1** → 300 ms gives 299, 250 ms gives 249, 2 s gives 1 999.
4. Check the limits: PSC ≤ 65 535 and ARR ≤ 65 535 (TIM2 and TIM5 are 32-bit, their ARR can be much larger).
   If a value is too large, choose a different counter frequency — 10 kHz or 100 Hz.

Try the calculator: it takes the timer clock from the code in your editor, and the suggestions can be clicked:

<!-- calc:prescaler -->

<!-- check: The timer clock is 10 MHz and PSC = 9999. Which ARR gives an interrupt every 250 ms? | 250 | *249 | 2499 -> PSC = 9999 makes a 1 kHz counter (1 count = 1 ms). 250 counts are 0 … 249, so ARR = 249. -->

<!-- check: The timer clock is 84 MHz and you want a 1 kHz counter. PSC would be 83 999. Can you use it? | Yes | *No - PSC is a 16-bit register (max 65 535); use a 10 kHz counter, PSC = 8 399 | Only on TIM2 -> The prescaler is 16 bits on every timer. 84 MHz / 10 kHz = 8 400, so PSC = 8 399, and for 500 ms ARR = 4 999. -->

<details><summary>Try it: timer clock 10 MHz, PSC = 999, ARR = 49 — how often is the interrupt?</summary>

10 MHz / 1 000 = 10 kHz counter (0.1 ms per count); 50 counts → **5 ms**, i.e. 200 times per second.
</details>

### PWM — the same timer with a compare value

In PWM mode the counter runs exactly as above, and a third number, the **compare value CCR** (the `Pulse` in CubeMX),
decides when the output pin switches: high while the counter is below CCR, low from CCR up to ARR.

- PWM frequency = f_timer / ((PSC + 1) × (ARR + 1))
- Duty cycle = **CCR / (ARR + 1)**

Drag the duty cycle and watch both the waveform and the LED. Your eye averages the fast pulses, so a 25 % duty cycle
looks like a dim LED:

<!-- widget:pwm -->

```c
__HAL_TIM_SET_COMPARE(&htim3, TIM_CHANNEL_1, 250);   // with ARR = 999 -> 25 % duty
```

<!-- check: ARR = 999 and you want a 70 % duty cycle. Which CCR (Pulse)? | 70 | *700 | 699 -> Duty = CCR / (ARR + 1) = CCR / 1000, so 70 % needs CCR = 700. -->

---

## 4. GPIO — a pin is a bit, not a number

Each GPIO port has 16 pins, and the hardware addresses them as the **bits of a 16-bit number**. That is exactly what the
`GPIO_PIN_x` constants are: `GPIO_PIN_3` is not 3, it is **1 << 3 = 8**. Click the pins below, or type a number, and
see which pins a value really selects:

<!-- widget:bits -->

This is why a call that *looks* reasonable can quietly do something else:

| Call | The number means | Pins that change |
|---|---|---|
| `HAL_GPIO_WritePin(GPIOA, 3, 1)` | 0b0011 | **PA0 and PA1** — not PA3 |
| `HAL_GPIO_WritePin(GPIOA, 4, 1)` | 0b0100 | **PA2** — not PA4 |
| `HAL_GPIO_WritePin(GPIOA, GPIO_PIN_3, GPIO_PIN_SET)` | 0b1000 | PA3 ✓ |

So always use the names: `GPIO_PIN_3`, and `GPIO_PIN_SET` / `GPIO_PIN_RESET` for the level. Several pins at once are
combined with `|`, for example `GPIO_PIN_1 | GPIO_PIN_2`.

<!-- check: HAL_GPIO_WritePin(GPIOA, 6, GPIO_PIN_SET); - which pins go high? | PA6 | *PA1 and PA2 | PA0, PA1 and PA2 -> 6 = 0b0110: bits 1 and 2 are set, so PA1 and PA2. PA6 would be GPIO_PIN_6 = 64. -->

> Two details of the Blackpill board: the on-board LED is on **PC13** and lights when the pin is **LOW**
> (it is connected between 3.3 V and the pin). The KEY button connects **PA0** to ground, so the pin needs a **pull-up**:
> it reads 1 when released and 0 when pressed.

---

## 5. FreeRTOS tasks and the scheduler

Without an operating system, `main()` is one long loop and everything happens one after another. FreeRTOS lets you
write several small loops — **tasks** — that *appear* to run at the same time. In reality there is one CPU, and the
**scheduler** decides, many times per second, which task gets it.

Every task is always in one of three states:

- **Running** — it has the CPU right now (only one task at a time).
- **Ready** — it could run, but a more important task is running.
- **Blocked** — it is waiting: for time to pass (`vTaskDelay`), for a notification, a semaphore or a mutex.
  A blocked task costs no CPU time at all.

When nothing is ready, FreeRTOS runs its own **IDLE** task. Here is our first example: two tasks, one toggles PA1 every
200 ms, the other PA2 every 500 ms. Notice how short the running moments are — the tasks spend almost all their time blocked:

<!-- widget:sched:delay -->

[▶ Load: two tasks blinking PA1 and PA2](examples/tutorial/t1_tasks_blink.c)

```c
xTaskCreate(task1Function, "t1", 128, NULL, 1, &task1handler);
//          function       name  stack  argument priority  handle (filled in for you)
```

- **The stack size is given in words** (4 bytes each): 128 means 512 bytes.
- **Priority**: a larger number is more important. CubeMX's `defaultTask` uses `osPriorityNormal` (24).
- **The handle** is written by FreeRTOS into `task1handler`; you need it later to notify or delete that task.
- **A task never returns.** Its body is always an endless `for (;;)` loop.
- **To wait, use `vTaskDelay(pdMS_TO_TICKS(200))`** or `osDelay(200)`. The task becomes *blocked* and the others run.
  `HAL_Delay` would keep the CPU busy doing nothing. And `pdMS_TO_TICKS()` always needs a number — empty parentheses
  are a compile error (*expected expression before ')' token*, reported inside `projdefs.h`).

<!-- check: Inside a task you need to wait 200 ms while the other tasks keep working. What do you write? | HAL_Delay(200); | *vTaskDelay(pdMS_TO_TICKS(200)); | for (i = 0; i < 200000; i++); -> vTaskDelay blocks only this task and lets the scheduler run the others. HAL_Delay and busy loops keep the CPU occupied. -->

<!-- check: xTaskCreate(task1Function, "t1", 128, NULL, 1, &h); - how many bytes of stack does the task get? | 128 | *512 | 1024 -> The stack size is in words of 4 bytes: 128 × 4 = 512 bytes. -->

---

## 6. A timer interrupt that wakes tasks

Now the parts come together. TIM3 fires every 300 ms; in its interrupt we wake one of two tasks, taking turns. Each
woken task switches its LED on for 500 ms. Play the timeline and follow one cycle: the **ISR** marker, the task jumping
from *blocked* to *running*, its LED switching on, the task blocking again inside `vTaskDelay`:

<!-- widget:sched:notify -->

[▶ Load: TIM3 every 300 ms wakes task 1 / task 2 in turn](examples/tutorial/t2_timer_notify.c)

Step by step, what happens at every timer update:

1. TIM3 wraps → the HAL calls `HAL_TIM_PeriodElapsedCallback(htim)`.
2. That callback is shared by **all** timers (TIM10 calls it 1 000 times per second for the HAL tick), so we first
   ask: **`htim->Instance == TIM3`?**
3. A `static int turn` remembers whose turn it is — `static` keeps the value between interrupts.
4. `vTaskNotifyGiveFromISR(task1handler, &woken)` gives task 1 a notification. Inside an interrupt we must always use the
   **…FromISR** versions of FreeRTOS functions.
5. `portYIELD_FROM_ISR(woken)` asks the scheduler to switch to the woken task as soon as the interrupt ends.
6. In the task, `ulTaskNotifyTake(pdTRUE, portMAX_DELAY)` had been blocking until exactly that notification arrived.

```c
void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim)
{
  static int turn = 1;
  BaseType_t woken = pdFALSE;
  if (htim->Instance == TIM10) { HAL_IncTick(); }
  if (htim->Instance == TIM3)
  {
    if (turn == 1) { vTaskNotifyGiveFromISR(task1handler, &woken); turn = 2; }
    else           { vTaskNotifyGiveFromISR(task2handler, &woken); turn = 1; }
    portYIELD_FROM_ISR(woken);
  }
}
```

Three details make the difference between a program that works and one that stops:

- **Start the timer after the tasks exist** (`HAL_TIM_Base_Start_IT` in `RTOS_EVENTS`). An interrupt that tries to
  notify a task handle that is still `NULL` makes FreeRTOS halt the program.
- **An interrupt that calls FreeRTOS needs NVIC priority 5 … 15.** Priorities 0–4 are "too important" for FreeRTOS
  to manage safely; CubeMX uses 5 by default when FreeRTOS is enabled.
- **Pins by name** — `GPIO_PIN_3`, not `3` (section 4).

<!-- check: Looking at the timeline: why are PA3 and PA4 both on between 600 and 800 ms? | The scheduler runs two tasks at once | *Each LED stays on for 500 ms, but the next turn already starts 300 ms later | The timer fires twice -> The ON time (500 ms) is longer than the timer period (300 ms), so the next task starts while the previous one is still in its vTaskDelay. With 250 ms ON time only one LED would be lit at a time. -->

<!-- check: In the callback you call vTaskNotifyGive(task1handler) instead of vTaskNotifyGiveFromISR(...). Is that fine? | Yes, they do the same | *No - inside an interrupt only the ...FromISR functions may be used | Only with priority 0 -> The non-ISR functions may block or reschedule in ways that are not allowed in an interrupt. -->

---

## 7. A mutex — taking turns with a shared resource

Sometimes two tasks need the same thing: one LED, one UART, one variable. If both use it whenever they like, the results
mix. A **mutex** solves this the way a single key solves a shared room: only the task holding the key may go in,
and everybody else waits outside — *blocked*, using no CPU.

In this example both tasks pulse the same LED on PA2, with different patterns. Watch the key move between them and
notice that the waiting task is blocked until the key is free:

<!-- widget:sched:mutex -->

[▶ Load: two tasks share PA2 with a mutex](examples/tutorial/t3_mutex.c)

```c
mutex = xSemaphoreCreateMutex();            // section RTOS_MUTEX, before the tasks
...
xSemaphoreTake(mutex, portMAX_DELAY);       // wait (as long as needed) for the key
HAL_GPIO_WritePin(GPIOA, GPIO_PIN_2, GPIO_PIN_SET);
vTaskDelay(pdMS_TO_TICKS(500));
HAL_GPIO_WritePin(GPIOA, GPIO_PIN_2, GPIO_PIN_RESET);
xSemaphoreGive(mutex);                      // hand the key back
vTaskDelay(pdMS_TO_TICKS(50));              // step aside so the other task can take it
```

- `portMAX_DELAY` means "wait as long as necessary". A limited wait is a number of ticks, e.g. `pdMS_TO_TICKS(100)`.
- The task that **took** the mutex is the one that **gives** it back.
- A mutex is **never** used inside an interrupt — an interrupt cannot wait.

<!-- check: Why is there a short vTaskDelay after xSemaphoreGive? | To save power | *Otherwise the same task could immediately take the key again and the other one would rarely get it | FreeRTOS requires it after every Give -> Both tasks have the same priority. Stepping aside for a moment lets the waiting task grab the mutex. -->

---

## 8. Signalling from an interrupt: the binary semaphore

A **binary semaphore** is a signal flag rather than a key: someone *gives* it ("something happened"), someone else
*takes* it ("I'll handle it"). An interrupt may give it, which makes it the classic way to say "the timer fired" or
"the button was pressed". Here TIM3 gives the semaphore every 300 ms and a task toggles PA3 each time:

<!-- widget:sched:sem -->

[▶ Load: TIM3 gives a semaphore, the task toggles PA3](examples/tutorial/t4_semaphore_isr.c)

```c
semaphore = xSemaphoreCreateBinary();                    // starts EMPTY
/* task */  xSemaphoreTake(semaphore, portMAX_DELAY);    // block until signalled
/* ISR  */  xSemaphoreGiveFromISR(semaphore, &woken);  portYIELD_FROM_ISR(woken);
```

Which tool for which job:

| Tool | Use it when | From an interrupt? |
|---|---|---|
| **Task notification** | you wake **one specific** task — the lightest and fastest option | ✓ `vTaskNotifyGiveFromISR` |
| **Binary semaphore** | you signal "it happened", any task may be the one waiting | ✓ `xSemaphoreGiveFromISR` |
| **Mutex** | you protect a shared resource (LED, UART, variable) | ✗ never |
| **Queue** | you send **data** — numbers, structs — between tasks | ✓ `xQueueSendFromISR` |

<!-- check: A task must receive the temperature values measured by another task. Which tool? | Mutex | Binary semaphore | *Queue -> A queue carries the data itself; semaphores and notifications only carry the fact that something happened. -->

---

## 9. When something does not work — a checklist

Most problems come from a handful of small mistakes. Go through this list before searching anywhere else:

- [ ] `GPIO_PIN_3`, not `3` — and `GPIO_PIN_SET` / `GPIO_PIN_RESET` for the level
- [ ] `pdMS_TO_TICKS(100)` has a number; waiting for a mutex or semaphore uses `portMAX_DELAY`
- [ ] every task is an endless `for (;;)` loop and is created with `&handle`
- [ ] mutexes, semaphores and queues are created **before** the tasks that use them
- [ ] the timer is started (`HAL_TIM_Base_Start_IT`) — after the tasks exist
- [ ] the callback checks `htim->Instance == TIM3` and keeps the `TIM10 → HAL_IncTick()` part
- [ ] inside interrupts: only `…FromISR` functions, no `HAL_Delay`, no `vTaskDelay`, and `portYIELD_FROM_ISR` at the end
- [ ] interrupts that call FreeRTOS have NVIC priority 5 or higher
- [ ] your code is inside `USER CODE` sections
- [ ] timer period = (PSC + 1) × (ARR + 1) / timer clock — and timer clock = 2 × PCLK when the APB prescaler is not 1

---

## 10. Exercises

Load the code of a lesson, change it, press **▶ Run** and check your result in the **Signals** tab.

**Exercise A.** Make TIM3 fire every **250 ms** (timer clock 10 MHz). Which PSC and ARR do you need?
<details><summary>Solution</summary>

Keep PSC = 9 999 (1 kHz counter) and set ARR = **249**: 10 MHz / 10 000 / 250 = 4 Hz → every 250 ms.
</details>

**Exercise B.** Extend lesson 6 to **three** tasks: TIM3 every 300 ms wakes task 1, 2 and 3 in turn, and they light PA3,
PA4 and PA5 for 250 ms each, so that only one LED is ever on.
<details><summary>Solution</summary>

[▶ Load the solution](examples/tutorial/t5_three_tasks_solution.c) — one task function is created three times with the
pin passed as the task argument, and the callback uses `turn = (turn + 1) % 3`.
</details>

**Exercise C.** Rewrite lesson 6 with **binary semaphores** instead of task notifications — one semaphore per task.
<details><summary>Hint</summary>

Create two semaphores with `xSemaphoreCreateBinary()` in `RTOS_SEMAPHORES`. In the callback call
`xSemaphoreGiveFromISR(sem1, &woken)` or `sem2`; in the tasks replace `ulTaskNotifyTake` with `xSemaphoreTake(semX, portMAX_DELAY)`.
</details>

**Exercise D.** Add the mutex of lesson 7 to lesson 6, so that the two LEDs can never be on at the same time.
<details><summary>Hint</summary>

Take the mutex before switching the LED on and give it back after switching it off. The second task now waits until the
first has finished — compare the timeline with the one from lesson 6.
</details>
