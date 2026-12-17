/* emu_support.c - added by the STM32 Simulator (not part of your project).
   Reports crashes / FreeRTOS asserts / stack overflows to the simulator, captures printf(),
   and records which FreeRTOS task is running. Everything here is "weak": your own code wins. */
#include "stm32f4xx_hal.h"
#include <stdint.h>
#ifdef EMU_RTOS
#include "FreeRTOS.h"
#include "task.h"
#endif

volatile char     emu_msg[160];
volatile uint32_t emu_msg_seq;
volatile uint32_t emu_fault_pc, emu_fault_lr;
/* printf buffer: head counts all characters ever written, buf is a 1 KB ring (layout read by the simulator) */
volatile struct { char buf[1024]; uint32_t head; } emu_console;

static void emu_cat(int *n, const char *s) { while (s && *s && *n < 159) emu_msg[(*n)++] = *s++; }
static void emu_num(int *n, uint32_t v, int hex) {
    char b[12]; int i = 0;
    if (hex) { emu_cat(n, "0x"); do { int d = v & 15; b[i++] = d < 10 ? '0' + d : 'A' + d - 10; v >>= 4; } while (v); }
    else { do { b[i++] = '0' + v % 10; v /= 10; } while (v); }
    while (i && *n < 159) emu_msg[(*n)++] = b[--i];
}
static const char *base(const char *f) { const char *b = f; for (; f && *f; f++) if (*f == '/' || *f == '\\') b = f + 1; return b; }
static void emu_report(const char *a, const char *b, const char *c, int line) {
    int n = 0; emu_cat(&n, a); emu_cat(&n, b); emu_cat(&n, c);
    if (line >= 0) { emu_cat(&n, " line "); emu_num(&n, (uint32_t)line, 0); }
    emu_msg[n] = 0; emu_msg_seq++;
}

/* ---------- printf -> simulator console ---------- */
__attribute__((weak)) int __io_putchar(int ch) { emu_console.buf[emu_console.head & 1023u] = (char)ch; emu_console.head++; return ch; }
__attribute__((weak)) int _write(int file, char *ptr, int len) { (void)file; for (int i = 0; i < len; i++) __io_putchar(ptr[i]); return len; }

/* ---------- faults ---------- */
void emu_fault_c(uint32_t *sp, uint32_t kind) {
    static const char *names[] = {"HardFault", "MemManage fault", "BusFault", "UsageFault"};
    emu_fault_pc = sp[6]; emu_fault_lr = sp[5];
    int n = 0; emu_cat(&n, names[kind & 3]); emu_cat(&n, " (crash) at PC=");
    emu_num(&n, emu_fault_pc, 1); emu_msg[n] = 0; emu_msg_seq++;
    __disable_irq();
    for (;;) { }
}
#define EMU_FAULT(name, k) __attribute__((weak, naked)) void name(void) { \
    __asm volatile("tst lr, #4\n ite eq\n mrseq r0, msp\n mrsne r0, psp\n movs r1, #" #k "\n b emu_fault_c\n"); }
EMU_FAULT(HardFault_Handler, 0)
EMU_FAULT(MemManage_Handler, 1)
EMU_FAULT(BusFault_Handler, 2)
EMU_FAULT(UsageFault_Handler, 3)
__attribute__((weak)) void NMI_Handler(void) { for (;;) { } }

#ifdef USE_FULL_ASSERT
__attribute__((weak)) void assert_failed(uint8_t *file, uint32_t line) { emu_report("HAL assert_param failed in ", base((const char *)file), "", (int)line); }
#endif

/* ---------- SysTick ---------- */
#if EMU_SYSTICK_MODE == 0          /* bare-metal HAL: SysTick drives HAL_Delay */
__attribute__((weak)) void SysTick_Handler(void) { HAL_IncTick(); }
#elif EMU_SYSTICK_MODE == 2        /* FreeRTOS without a TIM time base: tick both HAL and the kernel */
extern void xPortSysTickHandler(void);
void SysTick_Handler(void) {
    HAL_IncTick();
    if (xTaskGetSchedulerState() != taskSCHEDULER_NOT_STARTED) xPortSysTickHandler();
}
#elif EMU_SYSTICK_MODE == 3        /* CMSIS-RTOS v1 */
extern void osSystickHandler(void);
__attribute__((weak)) void SysTick_Handler(void) {
#if !EMU_HAS_TIMEBASE
    HAL_IncTick();
#endif
    osSystickHandler();
}
#endif                             /* mode 1: cmsis_os2.c provides SysTick_Handler, HAL ticks on a TIM */

#ifdef EMU_RTOS
/* ---------- FreeRTOS diagnostics ---------- */
static TaskHandle_t emu_running_task;
static char emu_running_name[configMAX_TASK_NAME_LEN];

/* Copy out of the TCB before the task runs, since its stack may later overwrite the TCB. */
void emu_remember_task_name(TaskHandle_t task, const char *name) {
    unsigned int i = 0;
    while (i + 1 < sizeof emu_running_name && name[i]) {
        emu_running_name[i] = name[i];
        i++;
    }
    emu_running_name[i] = '\0';
    emu_running_task = task;
}

void emu_rtos_assert(const char *file, int line) {
    taskDISABLE_INTERRUPTS();
    emu_report("FreeRTOS check failed: configASSERT in ", base(file), "", line);
    for (;;) { }
}
__attribute__((weak)) void vApplicationStackOverflowHook(TaskHandle_t t, char *name) {
    (void)name;
    taskDISABLE_INTERRUPTS();
    if (t == emu_running_task && emu_running_name[0])
        emu_report("Stack overflow in task '", emu_running_name, "' - give it a bigger stack_size", -1);
    else
        emu_report("A task overflowed its stack - give it a bigger stack_size", "", "", -1);
    for (;;) { }
}
__attribute__((weak)) void vApplicationMallocFailedHook(void) {
    taskDISABLE_INTERRUPTS();
    emu_report("FreeRTOS ran out of heap (too many/too big tasks, queues or semaphores)", "", "", -1);
    for (;;) { }
}

typedef struct { char name[16]; uint32_t handle, prio, switches, ticks, last_in; } emu_task_t;
volatile emu_task_t emu_tasks[16];
volatile uint32_t emu_task_count, emu_task_cur = 0xFFFFFFFFu;
static uint32_t emu_in_tick;

void emu_trace_switched_in(void) {
    TaskHandle_t h = xTaskGetCurrentTaskHandle();
    uint32_t now = xTaskGetTickCount(), i;   /* plain read on 32-bit ticks: safe in any context */
    if (emu_task_cur < 16) emu_tasks[emu_task_cur].ticks += now - emu_in_tick;
    emu_in_tick = now;
    for (i = 0; i < emu_task_count; i++) if (emu_tasks[i].handle == (uint32_t)h) break;
    if (i == emu_task_count) {
        if (i >= 16) { emu_task_cur = 0xFFFFFFFFu; return; }
        const char *nm = pcTaskGetName(h);
        for (int k = 0; k < 15 && nm[k]; k++) emu_tasks[i].name[k] = nm[k];
        emu_tasks[i].handle = (uint32_t)h;
        emu_task_count++;
    }
    /* priority read straight from the TCB (uxPriority follows pxTopOfStack + 2 list items);
       verified by checking that the task name sits where expected. No FreeRTOS API calls here. */
    if (pcTaskGetName(h) == (char *)h + 52) emu_tasks[i].prio = *(uint32_t *)((uint8_t *)h + 44);
    emu_tasks[i].switches++;
    emu_tasks[i].last_in = now;
    emu_task_cur = i;
}
#endif
