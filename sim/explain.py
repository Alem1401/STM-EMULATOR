"""Turn FreeRTOS / HAL failure messages into plain language for students."""
import os, re
RTOS_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "FreeRTOS", "Source")

BY_FUNC = {
    "prvTaskExitError": "A FreeRTOS task reached the end of its function and returned. Every task needs an endless loop "
                        "for(;;) { ... } (or must end with osThreadExit(); / vTaskDelete(NULL);).",
    "vPortValidateInterruptPriority": "An interrupt with a too HIGH priority (NVIC priority 0-4) called a FreeRTOS function "
                                      "(...FromISR, osSemaphoreRelease, osMessageQueuePut...). Give that interrupt priority 5..15: "
                                      "HAL_NVIC_SetPriority(xxx_IRQn, 5, 0); (CubeMX: NVIC tab, tick 'Uses FreeRTOS functions').",
    "xTaskGenericNotify": "A task notification was sent to a task handle that is NULL - the task was never created (check xTaskCreate(..., &handle)).",
    "vTaskGenericNotifyGiveFromISR": "A task notification was sent from an interrupt to a NULL task handle - create the task first (xTaskCreate(..., &handle)).",
    "vTaskNotifyGiveFromISR": "A task notification was sent from an interrupt to a NULL task handle - create the task first (xTaskCreate(..., &handle)), "
                              "and don't start the timer/interrupt before the task exists.",
    "xTaskGenericNotifyFromISR": "A task notification was sent from an interrupt to a NULL task handle - create the task first.",
    "xQueueGenericSend": "A queue/semaphore was used before it was created (its handle is NULL), or from an interrupt without the FromISR version.",
    "xQueueGenericSendFromISR": "A queue/semaphore was used in an interrupt before it was created (handle is NULL).",
    "xQueueGiveFromISR": "A semaphore was given in an interrupt before it was created (handle is NULL).",
    "xQueueReceive": "A queue was read before it was created (handle is NULL).",
    "xQueueSemaphoreTake": "A semaphore/mutex was taken before it was created (handle is NULL), or inside an interrupt.",
    "vTaskDelay": "vTaskDelay()/osDelay() was called while the scheduler is suspended or from an interrupt.",
    "vTaskStartScheduler": "The scheduler could not start (not enough heap for the idle/timer task).",
    "xTaskCreate": "A task could not be created (bad parameters).",
    "vTaskSwitchContext": "A task overflowed its stack - give it a bigger stack_size.",
}


def enclosing_function(path, line):
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except Exception:
        return None
    for i in range(min(line, len(lines)) - 1, -1, -1):
        m = re.match(r"^\s*(?:static\s+|inline\s+)*[A-Za-z_]\w*(?:\s+|\s*\*+\s*)(\w+)\s*\(", lines[i])
        if not m or "=" in lines[i] or lines[i].rstrip().endswith(";") or m.group(1) in ("if", "while", "for", "switch", "return"):
            continue
        nxt = "\n".join(lines[i:i + 4])
        if re.search(r"\)\s*(PRIVILEGED_FUNCTION\s*)?\n?\s*\{", nxt):
            return m.group(1)
    return None


def explain(msg, current_task=None):
    """'FreeRTOS check failed: configASSERT in port.c line 202' -> (plain text, function)"""
    if not msg:
        return msg, None
    m = re.search(r"configASSERT in ([\w.]+) line (\d+)", msg)
    if not m:
        return msg, None
    fname, line = m.group(1), int(m.group(2))
    path = None
    for d, _, files in os.walk(RTOS_SRC):
        if fname in files:
            path = os.path.join(d, fname)
            if "ARM_CM3" in d or fname != "port.c":
                break
    func = enclosing_function(path, line) if path else None
    text = BY_FUNC.get(func) or f"FreeRTOS stopped the program: a check failed in {func or fname}() ({fname} line {line})."
    if current_task and func == "prvTaskExitError":
        text = text.replace("A FreeRTOS task", f"Task '{current_task}'")
    return text, func
