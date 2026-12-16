/* EXAMPLE: HAL inputs + UART - hold KEY (PA0) to toggle the PC13 LED, click PB0 to copy it to PA1 */
/* STM32F401CCU6 input test: KEY (PA0, pull-up) -> EXTI0 interrupt toggles PC13 LED.
   PB0 input (pull-down) is polled: PA1 follows it. USART2 (PA2 TX) prints messages. */
#include "stm32f4xx_hal.h"
#include <stdio.h>
#include <string.h>
UART_HandleTypeDef huart2;
volatile int presses;
void Error_Handler(void) { while (1) {} }
void EXTI0_IRQHandler(void) { HAL_GPIO_EXTI_IRQHandler(GPIO_PIN_0); }
void HAL_GPIO_EXTI_Callback(uint16_t pin) {
    if (pin == GPIO_PIN_0) { HAL_GPIO_TogglePin(GPIOC, GPIO_PIN_13); presses++; }
}
static void print(const char *s) { HAL_UART_Transmit(&huart2, (uint8_t *)s, strlen(s), 100); }
int main(void) {
    GPIO_InitTypeDef g = {0};
    HAL_Init();
    __HAL_RCC_GPIOA_CLK_ENABLE(); __HAL_RCC_GPIOB_CLK_ENABLE(); __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_USART2_CLK_ENABLE();
    HAL_GPIO_WritePin(GPIOC, GPIO_PIN_13, GPIO_PIN_SET);           /* LED off */
    g.Pin = GPIO_PIN_13; g.Mode = GPIO_MODE_OUTPUT_PP; HAL_GPIO_Init(GPIOC, &g);
    g.Pin = GPIO_PIN_1;  g.Mode = GPIO_MODE_OUTPUT_PP; HAL_GPIO_Init(GPIOA, &g);
    g.Pin = GPIO_PIN_0;  g.Mode = GPIO_MODE_IT_FALLING; g.Pull = GPIO_PULLUP; HAL_GPIO_Init(GPIOA, &g);
    g.Pin = GPIO_PIN_0;  g.Mode = GPIO_MODE_INPUT; g.Pull = GPIO_PULLDOWN; HAL_GPIO_Init(GPIOB, &g);
    g.Pin = GPIO_PIN_2 | GPIO_PIN_3; g.Mode = GPIO_MODE_AF_PP; g.Pull = GPIO_NOPULL; g.Alternate = GPIO_AF7_USART2;
    HAL_GPIO_Init(GPIOA, &g);
    huart2.Instance = USART2; huart2.Init.BaudRate = 115200; huart2.Init.WordLength = UART_WORDLENGTH_8B;
    huart2.Init.StopBits = UART_STOPBITS_1; huart2.Init.Parity = UART_PARITY_NONE; huart2.Init.Mode = UART_MODE_TX_RX;
    if (HAL_UART_Init(&huart2) != HAL_OK) Error_Handler();
    HAL_NVIC_SetPriority(EXTI0_IRQn, 0, 0); HAL_NVIC_EnableIRQ(EXTI0_IRQn);
    print("Hello from the emulated Blackpill!\r\n");
    int last = -1; char buf[48];
    while (1) {
        HAL_GPIO_WritePin(GPIOA, GPIO_PIN_1, HAL_GPIO_ReadPin(GPIOB, GPIO_PIN_0));
        if (presses != last) { last = presses; sprintf(buf, "KEY presses: %d\r\n", presses); print(buf); }
        HAL_Delay(10);
    }
}
