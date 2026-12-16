/* EXAMPLE: HAL timers - PA1..PA3 running light, TIM2 interrupt toggles PA4 every 250 ms, TIM3 PWM 25% on PA6 */
/* CubeMX-style test for STM32F401CCU6: HSI 16 MHz, PA1..PA4 outputs,
   TIM2 update interrupt every 250 ms toggles PA4, TIM3 CH1 PWM on PA6 (1 kHz, 25 %). */
#include "stm32f4xx_hal.h"

TIM_HandleTypeDef htim2, htim3;
void SystemClock_Config(void);
void Error_Handler(void) { __disable_irq(); while (1) {} }

void TIM2_IRQHandler(void) { HAL_TIM_IRQHandler(&htim2); }
void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim) {
    if (htim->Instance == TIM2) HAL_GPIO_TogglePin(GPIOA, GPIO_PIN_4);
}

static void MX_GPIO_Init(void) {
    GPIO_InitTypeDef g = {0};
    __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_GPIOH_CLK_ENABLE();
    __HAL_RCC_GPIOA_CLK_ENABLE();
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_1 | GPIO_PIN_2 | GPIO_PIN_3 | GPIO_PIN_4, GPIO_PIN_RESET);
    g.Pin = GPIO_PIN_1 | GPIO_PIN_2 | GPIO_PIN_3 | GPIO_PIN_4;
    g.Mode = GPIO_MODE_OUTPUT_PP; g.Pull = GPIO_NOPULL; g.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(GPIOA, &g);
}

static void MX_TIM2_Init(void) {          /* 16 MHz / 16000 = 1 kHz tick, ARR 250 -> 250 ms */
    __HAL_RCC_TIM2_CLK_ENABLE();
    htim2.Instance = TIM2; htim2.Init.Prescaler = 16000 - 1; htim2.Init.Period = 250 - 1;
    htim2.Init.CounterMode = TIM_COUNTERMODE_UP;
    if (HAL_TIM_Base_Init(&htim2) != HAL_OK) Error_Handler();
    HAL_NVIC_SetPriority(TIM2_IRQn, 0, 0); HAL_NVIC_EnableIRQ(TIM2_IRQn);
}

static void MX_TIM3_Init(void) {          /* 16 MHz / 16 = 1 MHz, ARR 1000 -> 1 kHz PWM */
    TIM_OC_InitTypeDef oc = {0}; GPIO_InitTypeDef g = {0};
    __HAL_RCC_TIM3_CLK_ENABLE();
    htim3.Instance = TIM3; htim3.Init.Prescaler = 16 - 1; htim3.Init.Period = 1000 - 1;
    if (HAL_TIM_PWM_Init(&htim3) != HAL_OK) Error_Handler();
    oc.OCMode = TIM_OCMODE_PWM1; oc.Pulse = 250; oc.OCPolarity = TIM_OCPOLARITY_HIGH;
    if (HAL_TIM_PWM_ConfigChannel(&htim3, &oc, TIM_CHANNEL_1) != HAL_OK) Error_Handler();
    g.Pin = GPIO_PIN_6; g.Mode = GPIO_MODE_AF_PP; g.Alternate = GPIO_AF2_TIM3;
    HAL_GPIO_Init(GPIOA, &g);
}

int main(void) {
    HAL_Init();
    SystemClock_Config();
    MX_GPIO_Init();
    MX_TIM2_Init();
    MX_TIM3_Init();
    HAL_TIM_Base_Start_IT(&htim2);
    HAL_TIM_PWM_Start(&htim3, TIM_CHANNEL_1);
    while (1) {                            /* running light on PA1..PA3 with HAL_Delay */
        for (int i = 1; i <= 3; i++) {
            HAL_GPIO_WritePin(GPIOA, GPIO_PIN_1 << (i - 1), GPIO_PIN_SET);
            HAL_Delay(200);
            HAL_GPIO_WritePin(GPIOA, GPIO_PIN_1 << (i - 1), GPIO_PIN_RESET);
        }
    }
}

void SystemClock_Config(void) {           /* exactly like your CubeMX: SYSCLK = HSI 16 MHz */
    RCC_OscInitTypeDef o = {0}; RCC_ClkInitTypeDef c = {0};
    __HAL_RCC_PWR_CLK_ENABLE();
    __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE2);
    o.OscillatorType = RCC_OSCILLATORTYPE_HSI; o.HSIState = RCC_HSI_ON;
    o.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT; o.PLL.PLLState = RCC_PLL_NONE;
    if (HAL_RCC_OscConfig(&o) != HAL_OK) Error_Handler();
    c.ClockType = RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_SYSCLK | RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
    c.SYSCLKSource = RCC_SYSCLKSOURCE_HSI; c.AHBCLKDivider = RCC_SYSCLK_DIV1;
    c.APB1CLKDivider = RCC_HCLK_DIV1; c.APB2CLKDivider = RCC_HCLK_DIV1;
    if (HAL_RCC_ClockConfig(&c, FLASH_LATENCY_0) != HAL_OK) Error_Handler();
}
