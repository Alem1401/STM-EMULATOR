"""Autocomplete word list for the editor: HAL / CMSIS-RTOS2 / FreeRTOS functions (with parameters) and constants."""
import glob, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
V = os.path.join(ROOT, "vendor")
HAL_MODULES = ("hal", "hal_gpio", "hal_gpio_ex", "hal_tim", "hal_tim_ex", "hal_uart", "hal_rcc", "hal_rcc_ex", "hal_cortex",
               "hal_adc", "hal_adc_ex", "hal_i2c", "hal_spi", "hal_pwr", "hal_def", "hal_exti", "hal_flash", "hal_dma")
CONST_PREFIX = re.compile(r"^(GPIO_|TIM_|UART_|RCC_|ADC_|I2C_|SPI_|NVIC_|PWR_|FLASH_|HAL_|EXTI_|DMA_)")
_cache = None


def _clean(params):
    return re.sub(r"\s+", " ", params.replace("\n", " ")).strip()


def _funcs(text, prefix_re):
    out = []
    for m in re.finditer(r"^[ \t]*(?:extern\s+)?[A-Za-z_][\w \t\*]*?\b(" + prefix_re + r")\s*\(([^;{)]*)\)\s*;", text, re.M):
        out.append((m.group(1), _clean(m.group(2))))
    return out


def build():
    global _cache
    if _cache is not None:
        return _cache
    items = {}
    def add(name, kind, sig="", detail=""):
        if name not in items:
            items[name] = {"n": name, "k": kind, "s": sig, "d": detail}
    inc = os.path.join(V, "STM32F4xx_HAL_Driver", "Inc")
    for mod in HAL_MODULES:
        path = os.path.join(inc, f"stm32f4xx_{mod}.h")
        if not os.path.exists(path):
            continue
        text = open(path, encoding="utf-8", errors="replace").read()
        for name, params in _funcs(text, r"HAL_\w+"):
            if "MspInit" in name or "MspDeInit" in name or name.endswith("Callback"):
                add(name, "f", f"({params})", "write this yourself (weak)" if name.endswith("Callback") else "")
            else:
                add(name, "f", f"({params})")
        for m in re.finditer(r"#define\s+(__HAL_\w+)(\([^)]*\))?", text):
            add(m.group(1), "m", m.group(2) or "")
        for m in re.finditer(r"#define\s+([A-Z][A-Z0-9_]+)\s+", text):
            if CONST_PREFIX.match(m.group(1)) and not m.group(1).startswith(("IS_", "HAL_TIM_STATE")):
                add(m.group(1), "c")
    # device: peripherals, IRQ numbers, register bit names that students use
    dev = open(os.path.join(V, "CMSIS", "Device", "Include", "stm32f401xc.h"), encoding="utf-8", errors="replace").read()
    for m in re.finditer(r"\b(\w+_IRQn)\s*=", dev):
        add(m.group(1), "c", "", "interrupt number")
    for m in re.finditer(r"#define\s+(GPIO[A-H]|TIM\d+|USART\d|ADC1|I2C\d|SPI\d|RCC|EXTI|SYSCFG)\s+\(\(", dev):
        add(m.group(1), "c", "", "peripheral")
    # CMSIS-RTOS2
    p = os.path.join(V, "FreeRTOS", "Source", "CMSIS_RTOS_V2", "cmsis_os2.h")
    t = open(p, encoding="utf-8", errors="replace").read()
    for name, params in _funcs(t, r"os\w+"):
        add(name, "f", f"({params})", "CMSIS-RTOS2")
    for m in re.finditer(r"\b(osPriority\w+|osWaitForever|osOK|osError\w*|osFlags\w+)\b", t):
        add(m.group(1), "c")
    # FreeRTOS native API (functions + the many macros like xSemaphoreTake)
    for f in ("task.h", "queue.h", "semphr.h", "timers.h", "event_groups.h"):
        t = open(os.path.join(V, "FreeRTOS", "Source", "include", f), encoding="utf-8", errors="replace").read()
        for name, params in _funcs(t, r"(?:x|v|ul|ux|pc|pv|e)[A-Z]\w+"):
            add(name, "f", f"({params})", "FreeRTOS")
        for m in re.finditer(r"#define\s+((?:x|v|ul|ux)[A-Z]\w+)\(\s*([^)]*)\)", t):
            add(m.group(1), "f", f"({_clean(m.group(2))})", "FreeRTOS")
    for c in ("pdTRUE", "pdFALSE", "pdPASS", "pdFAIL", "portMAX_DELAY", "pdMS_TO_TICKS", "portYIELD_FROM_ISR", "tskIDLE_PRIORITY",
              "configMAX_PRIORITIES", "BaseType_t", "TaskHandle_t", "QueueHandle_t", "SemaphoreHandle_t", "TickType_t"):
        add(c, "c", "", "FreeRTOS")
    for c in ("GPIO_InitTypeDef", "TIM_HandleTypeDef", "UART_HandleTypeDef", "TIM_OC_InitTypeDef", "RCC_OscInitTypeDef",
              "RCC_ClkInitTypeDef", "HAL_StatusTypeDef", "GPIO_PinState", "uint8_t", "uint16_t", "uint32_t", "osThreadId_t",
              "osSemaphoreId_t", "osMutexId_t", "osMessageQueueId_t", "osThreadAttr_t"):
        add(c, "t")
    _cache = sorted(items.values(), key=lambda x: x["n"].lower())
    return _cache


if __name__ == "__main__":
    b = build()
    print(len(b), [x for x in b if x["n"] in ("HAL_GPIO_WritePin", "osDelay", "xSemaphoreTake", "__HAL_RCC_GPIOA_CLK_ENABLE", "GPIO_PIN_5", "TIM3_IRQn")])
