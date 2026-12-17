"""Builds examples/tutorial/*.c: the reference project (PLL 80 MHz / AHB 8 = 10 MHz, PA1..PA5, TIM3, FreeRTOS)
with different USER CODE, one file per tutorial lesson. Run:  python tests/make_tutorial_examples.py"""
import os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from sim import projgen

def base(tim3=True, period=299):
    c = projgen.default_config()
    c["name"] = "ExamProject"
    c["clock"].update(sysclk_source="PLL", pll_source="HSI", pllm=8, plln=80, pllp=2, pllq=4, ahb=8, apb1=1, apb2=1)
    for p in ("PA1", "PA2", "PA3", "PA4", "PA5"):
        c["pins"][p] = {"mode": "output", "level": 0}
    if tim3:
        c["timers"]["TIM3"] = {"mode": "base", "prescaler": 9999, "period": period, "interrupt": True, "priority": 5}
    c["freertos"]["enabled"] = True
    c["extras"]["start_calls"] = False
    return projgen.generate(c)["files"]["main.c"]

def fill(text, sections, title):
    for name, code in sections.items():
        pat = re.compile(r"(/\* USER CODE BEGIN " + re.escape(name) + r" \*/\n)(.*?)([ \t]*/\* USER CODE END " + re.escape(name) + r" \*/)", re.S)
        assert pat.search(text), name
        text = pat.sub(lambda m: m.group(1) + code.rstrip("\n") + "\n" + m.group(3), text, count=1)
    return f"/* EXAMPLE: {title} */\n" + text

INCLUDES = '#include "FreeRTOS.h"\n#include "task.h"\n#include "semphr.h"\n'
CB_TURN2 = """  if (htim->Instance == TIM3)
  {
    if (turn == 1) { vTaskNotifyGiveFromISR(task1handler, &woken); turn = 2; }   /* 1st, 3rd, 5th tick -> task 1 */
    else           { vTaskNotifyGiveFromISR(task2handler, &woken); turn = 1; }   /* 2nd, 4th, 6th tick -> task 2 */
    portYIELD_FROM_ISR(woken);   /* if a woken task has higher priority, switch to it right after the ISR */
  }
"""
LESSONS = {
 "t1_tasks_blink.c": ("Tutorial 1 - two FreeRTOS tasks: PA1 blinks every 200 ms, PA2 every 500 ms", False, {
   "Includes": INCLUDES,
   "PV": "TaskHandle_t task1handler;\nTaskHandle_t task2handler;\n",
   "PFP": "void task1Function(void *argument);\nvoid task2Function(void *argument);\n",
   "RTOS_THREADS": '  xTaskCreate(task1Function, "t1", 128, NULL, 1, &task1handler);   /* stack 128 WORDS = 512 bytes, priority 1 */\n'
                   '  xTaskCreate(task2Function, "t2", 128, NULL, 1, &task2handler);\n',
   "4": """void task1Function(void *argument)
{
  for (;;)                                   /* a task must never return */
  {
    HAL_GPIO_TogglePin(GPIOA, GPIO_PIN_1);
    vTaskDelay(pdMS_TO_TICKS(200));          /* sleep 200 ms - other tasks run meanwhile */
  }
}

void task2Function(void *argument)
{
  for (;;)
  {
    HAL_GPIO_TogglePin(GPIOA, GPIO_PIN_2);
    vTaskDelay(pdMS_TO_TICKS(500));
  }
}
"""}),
 "t2_timer_notify.c": ("Tutorial 2 - TIM3 every 300 ms wakes task 1 / task 2 in turn (PA3, PA4 on for 500 ms)", True, {
   "Includes": INCLUDES,
   "PV": "TaskHandle_t task1handler;\nTaskHandle_t task2handler;\n",
   "PFP": "void task1Function(void *argument);\nvoid task2Function(void *argument);\n",
   "RTOS_THREADS": '  xTaskCreate(task1Function, "t1", 128, NULL, 1, &task1handler);\n'
                   '  xTaskCreate(task2Function, "t2", 128, NULL, 1, &task2handler);\n',
   "RTOS_EVENTS": "  HAL_TIM_Base_Start_IT(&htim3);   /* start the timer AFTER the tasks exist (their handles are not NULL any more) */\n",
   "4": """void task1Function(void *argument)
{
  for (;;)
  {
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);         /* sleep until the TIM3 interrupt notifies us */
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_3, GPIO_PIN_SET);   /* GPIO_PIN_3, not 3 ! */
    vTaskDelay(pdMS_TO_TICKS(500));
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_3, GPIO_PIN_RESET);
  }
}

void task2Function(void *argument)
{
  for (;;)
  {
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_4, GPIO_PIN_SET);
    vTaskDelay(pdMS_TO_TICKS(500));
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_4, GPIO_PIN_RESET);
  }
}
""",
   "Callback 0": "  static int turn = 1;            /* static: keeps its value between interrupts */\n  BaseType_t woken = pdFALSE;\n",
   "Callback 1": CB_TURN2}),
 "t3_mutex.c": ("Tutorial 3 - mutex: two tasks share the LED on PA2 and take turns (500 ms and 100 ms pulses)", False, {
   "Includes": INCLUDES,
   "PV": "TaskHandle_t task1handler;\nTaskHandle_t task2handler;\nSemaphoreHandle_t mutex;\n",
   "PFP": "void task1Function(void *argument);\nvoid task2Function(void *argument);\n",
   "RTOS_MUTEX": "  mutex = xSemaphoreCreateMutex();   /* create BEFORE the tasks that use it */\n",
   "RTOS_THREADS": '  xTaskCreate(task1Function, "t1", 128, NULL, 1, &task1handler);\n'
                   '  xTaskCreate(task2Function, "t2", 128, NULL, 1, &task2handler);\n',
   "4": """void task1Function(void *argument)
{
  for (;;)
  {
    xSemaphoreTake(mutex, portMAX_DELAY);              /* wait until the LED is free */
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_2, GPIO_PIN_SET);
    vTaskDelay(pdMS_TO_TICKS(500));
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_2, GPIO_PIN_RESET);
    vTaskDelay(pdMS_TO_TICKS(100));
    xSemaphoreGive(mutex);                             /* the same task that took it gives it back */
    vTaskDelay(pdMS_TO_TICKS(50));                     /* let the other task get the mutex */
  }
}

void task2Function(void *argument)
{
  for (;;)
  {
    xSemaphoreTake(mutex, portMAX_DELAY);
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_2, GPIO_PIN_SET);
    vTaskDelay(pdMS_TO_TICKS(100));
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_2, GPIO_PIN_RESET);
    vTaskDelay(pdMS_TO_TICKS(400));
    xSemaphoreGive(mutex);
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}
"""}),
 "t4_semaphore_isr.c": ("Tutorial 4 - binary semaphore from an interrupt: TIM3 (300 ms) gives the semaphore, the task toggles PA3", True, {
   "Includes": INCLUDES,
   "PV": "TaskHandle_t task1handler;\nSemaphoreHandle_t semaphore;\n",
   "PFP": "void task1Function(void *argument);\n",
   "RTOS_SEMAPHORES": "  semaphore = xSemaphoreCreateBinary();   /* starts EMPTY (count 0) */\n",
   "RTOS_THREADS": '  xTaskCreate(task1Function, "t1", 128, NULL, 1, &task1handler);\n',
   "RTOS_EVENTS": "  HAL_TIM_Base_Start_IT(&htim3);\n",
   "4": """void task1Function(void *argument)
{
  for (;;)
  {
    xSemaphoreTake(semaphore, portMAX_DELAY);   /* blocks until the ISR gives the semaphore */
    HAL_GPIO_TogglePin(GPIOA, GPIO_PIN_3);
  }
}
""",
   "Callback 0": "  BaseType_t woken = pdFALSE;\n",
   "Callback 1": """  if (htim->Instance == TIM3)
  {
    xSemaphoreGiveFromISR(semaphore, &woken);   /* in an ISR always the ...FromISR version */
    portYIELD_FROM_ISR(woken);
  }
"""}),
 "t5_three_tasks_solution.c": ("Tutorial 5 - practice solution: TIM3 every 300 ms wakes task 1, 2, 3 in turn (PA3, PA4, PA5)", True, {
   "Includes": INCLUDES,
   "PV": "TaskHandle_t task1handler;\nTaskHandle_t task2handler;\nTaskHandle_t task3handler;\n",
   "PFP": "void ledTask(void *argument);\n",
   "RTOS_THREADS": '  /* one function, three tasks: the pin is passed as the task argument */\n'
                   '  xTaskCreate(ledTask, "t1", 128, (void *)GPIO_PIN_3, 1, &task1handler);\n'
                   '  xTaskCreate(ledTask, "t2", 128, (void *)GPIO_PIN_4, 1, &task2handler);\n'
                   '  xTaskCreate(ledTask, "t3", 128, (void *)GPIO_PIN_5, 1, &task3handler);\n',
   "RTOS_EVENTS": "  HAL_TIM_Base_Start_IT(&htim3);\n",
   "4": """void ledTask(void *argument)
{
  uint16_t pin = (uint16_t)(uint32_t)argument;
  for (;;)
  {
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
    HAL_GPIO_WritePin(GPIOA, pin, GPIO_PIN_SET);
    vTaskDelay(pdMS_TO_TICKS(250));                /* shorter than 300 ms -> only one LED on at a time */
    HAL_GPIO_WritePin(GPIOA, pin, GPIO_PIN_RESET);
  }
}
""",
   "Callback 0": "  static int turn = 0;\n  BaseType_t woken = pdFALSE;\n",
   "Callback 1": """  if (htim->Instance == TIM3)
  {
    TaskHandle_t t[3] = {task1handler, task2handler, task3handler};
    vTaskNotifyGiveFromISR(t[turn], &woken);
    turn = (turn + 1) % 3;                        /* 0, 1, 2, 0, 1, 2 ... */
    portYIELD_FROM_ISR(woken);
  }
"""}),
}

if __name__ == "__main__":
    out = os.path.join(ROOT, "examples", "tutorial"); os.makedirs(out, exist_ok=True)
    for name, (title, tim3, sections) in LESSONS.items():
        open(os.path.join(out, name), "w", encoding="utf-8", newline="\n").write(fill(base(tim3), sections, title))
        print("wrote", name)
