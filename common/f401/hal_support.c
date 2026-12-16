/* Default glue used when your code uses HAL but you only send main.c */
#include "stm32f4xx_hal.h"
__attribute__((weak)) void SysTick_Handler(void) { HAL_IncTick(); }
