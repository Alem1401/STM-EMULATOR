/* EXAMPLE: Register-level blink (no HAL) - PC13 blinks every 0.5 s, holding KEY keeps it on */
/* Blackpill (STM32F401/F411) - LED PC13 blinks; holding KEY (PA0) keeps it ON */
#include <stdint.h>
#define REG(a) (*(volatile uint32_t *)(a))
#define RCC_AHB1ENR  REG(0x40023830)
#define GPIOA_MODER  REG(0x40020000)
#define GPIOA_PUPDR  REG(0x4002000C)
#define GPIOA_IDR    REG(0x40020010)
#define GPIOC_MODER  REG(0x40020800)
#define GPIOC_ODR    REG(0x40020814)
#define SYST_CSR     REG(0xE000E010)
#define SYST_RVR     REG(0xE000E014)
#define SYST_CVR     REG(0xE000E018)

static void delay_ms(uint32_t ms) {
    SYST_RVR = 16000 - 1;         /* 1 ms at 16 MHz HSI (reset clock) */
    SYST_CVR = 0;
    SYST_CSR = 5;
    while (ms--) while (!(SYST_CSR & (1u << 16))) { }
    SYST_CSR = 0;
}

int main(void) {
    RCC_AHB1ENR |= (1u << 0) | (1u << 2);    /* clocks for GPIOA and GPIOC */
    GPIOC_MODER = (GPIOC_MODER & ~(3u << 26)) | (1u << 26); /* PC13 output */
    GPIOA_MODER &= ~(3u << 0);               /* PA0 input */
    GPIOA_PUPDR = (GPIOA_PUPDR & ~(3u << 0)) | (1u << 0);   /* pull-up */
    while (1) {
        if (!(GPIOA_IDR & 1u))  GPIOC_ODR &= ~(1u << 13);   /* button held -> LED on */
        else                    GPIOC_ODR ^=  (1u << 13);   /* otherwise blink */
        delay_ms(500);
    }
}
