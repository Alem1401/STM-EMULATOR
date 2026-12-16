# STM32 Emulator — Blackpill (STM32F401CCU6)

Emulator za STM32 Blackpill pločicu: vježbaj programiranje mikrokontrolera **bez fizičke pločice**.
Zalijepiš `main.c` koji ti je napravio STM32CubeIDE, pritisneš **▶ Run** i vidiš kako bi se program ponašao
na pravoj pločici — pinovi, LED, dugme, timeri, prekidi, UART i FreeRTOS, sve uživo.

Program se ne "glumi": tvoj kod se kompajlira u pravi ARM mašinski kod (isti kompajler kao u CubeIDE-u)
i izvršava na emuliranom STM32F401 čipu (emulator [Renode](https://renode.io)).

---

## Šta može

| | |
|---|---|
| **GPIO** | izlazi i ulazi, LED na PC13, dugme KEY (PA0), pull-up / pull-down |
| **Prekidi** | EXTI (dugme), timer prekidi, NVIC prioriteti |
| **Timeri** | `HAL_TIM_Base_Start_IT`, PWM, output compare — periodi se računaju iz tvog takta |
| **Takt** | HSI, HSE (25 MHz), PLL, djelitelji AHB/APB — sve iz tvoje `SystemClock_Config()` |
| **UART** | `HAL_UART_Transmit`, `printf`, slanje teksta prema mikrokontroleru |
| **FreeRTOS** | taskovi, `osDelay`, semafori, mutexi, queue, notifikacije, softverski timeri |
| **Editor kola** | spajanje LED-ica, RGB LED, tastera, prekidača, otpornika, 7-segmentnog displeja, buzzera (kao Wokwi) |
| **Provjera koda** | greške i tipični propusti objašnjeni jednostavnim jezikom, s brojem linije |

Dovoljan je **samo `main.c`**. Fajlove koje CubeMX pravi pored njega (`main.h`, `stm32f4xx_it.c`,
`stm32f4xx_hal_msp.c`, `FreeRTOSConfig.h` …) emulator napravi sam.

**Ne simulira se:** ADC vrijednosti, I2C/SPI uređaji (senzori, displeji), DMA, USB.

---

## 1. Instalacija (samo prvi put)

Potrebna su tri programa. Ako ih već imaš, preskoči.

### Python 3.10 ili noviji
Pokreće prozor emulatora.
1. Skini sa **https://www.python.org/downloads/**
2. Na prvom ekranu instalacije **obavezno označi „Add python.exe to PATH“** (dole na dnu), pa *Install Now*.

> Ako ovo propustiš, emulator javlja „Python is not installed“. Rješenje: ponovo pokreni instalaciju → *Modify* → označi *Add Python to environment variables*.

### Renode
Sam emulator čipa.
1. Otvori **https://github.com/renode/renode/releases**
2. Kod najnovije verzije, pod *Assets*, skini fajl **`renode_X.Y.Z.msi`** (Windows instalacija) i instaliraj.

### STM32CubeIDE
U njemu je kompajler koji emulator koristi. Ako već radiš u CubeIDE-u — imaš ga, ništa ne treba.
Inače: **https://www.st.com/en/development-tools/stm32cubeide.html** (traži besplatnu ST registraciju).
*(Alternativa: Arm GNU Toolchain sa developer.arm.com.)*

HAL biblioteke, CMSIS i FreeRTOS su već uključeni u ovaj repozitorij — njih ne treba skidati.

---

## 2. Preuzimanje

### Opcija A — ZIP (najjednostavnije)
1. Na vrhu ove stranice: zeleno dugme **Code → Download ZIP**.
2. **Raspakuj ZIP**: desni klik na fajl → **Extract All…** (ili u WinRAR-u **Extract to „STM-EMULATOR-main\“**).

> **Zašto raspakivati?** Emulator se sastoji od više foldera (`gui`, `sim`, `vendor` …) koji moraju biti jedni pored drugih.
> Ako `START SIMULATOR.bat` pokreneš direktno iz WinRAR-a, on izvuče samo taj jedan fajl u privremeni folder i ostatak ne
> može pronaći — tada se pojavi poruka da treba raspakovati ZIP.

### Opcija B — git
```
git clone https://github.com/Alem1401/STM-EMULATOR.git
```
Kasnije, za novu verziju: `git pull` u tom folderu.

---

## 3. Pokretanje

U raspakovanom folderu dvoklik na **`START SIMULATOR.bat`**.

- Otvori se crni prozor (to je emulator u pozadini — **ostavi ga otvorenog**) i prozor emulatora.
- Kad zatvoriš crni prozor, emulator se gasi.
- Dugme **⚙ Setup** u prozoru pokazuje da li su Python, Renode i kompajler pronađeni.
- **Prvi Run traje ~20 sekundi** (jednom se kompajlira HAL biblioteka), kasnije je brzo.

---

## 4. Korištenje

1. U CubeIDE-u otvori `Core/Src/main.c` → **Ctrl+A**, **Ctrl+C**.
2. U emulatoru klikni **📋 Paste main.c** (ili klikni u editor pa Ctrl+V).
   Može i: prevući fajl u editor, ili **📂 Open → whole CubeIDE project**.
3. Pogledaj **Problems** ispod koda — greške se objašnjavaju dok pišeš; klik vodi na liniju.
4. **▶ Run** (Ctrl+Enter).
5. Gledaj pločicu desno: pinovi se boje uživo (žuto = HIGH, tamno = LOW, zeleno = ulaz, ljubičasto = timer/UART).
6. **KEY** dugme (PA0) drži mišem; ulazne pinove možeš i kliknuti da ih prebaciš HIGH/LOW.

Tabovi ispod pločice:
- **Signals** — logički analizator (vremenski dijagram pinova)
- **Timers & clocks** — takt i periodi timera, izračunati iz koda i izmjereni uživo
- **FreeRTOS** — koji task radi, koliko često
- **Console** — `printf` i UART
- **Code check** — šta tvoj kod podešava (pinovi, takt, timeri, taskovi)
- **Generated files** — fajlovi koje bi CubeMX napravio, a emulator ih je dodao

Primjeri programa su u meniju **📚 Examples** (treptanje LED-a, dugme s prekidom, timer, PWM, UART, FreeRTOS …).

### Editor kola (🔌 Circuit)
Prava Blackpill pločica sa svim pinovima. Dodaj dijelove (**＋ LED**, **＋ Push button** …), pa klikni nogu dijela i pin da
ih spojiš žicom. Sve reaguje uživo:
- **LED:** anoda **A** na pin, katoda **K** na GND → svijetli kad je pin HIGH. Kod PWM-a jačina prati duty.
- **Taster/prekidač** između pina i **GND** (u kodu `GPIO_PULLUP`) ili **3V3** (`GPIO_PULLDOWN`) mijenja ulaz.
- Izlaz koji je HIGH spojen direktno na GND označi se kao **kratak spoj**.
- **⚡ Auto-wire from code** stavi LED na svaki izlazni i taster na svaki ulazni pin iz tvog `MX_GPIO_Init`.
- Pomjeranje: prevuci dio · brisanje: označi + `Del` · rotacija: `R` · zum: točkić miša · ⤓/⤒ snimi/učitaj kolo.

---

## Upozorenja koja Windows prikaže — i zašto su bezopasna

**„Windows protected your PC“ (plavi prozor) pri pokretanju `START SIMULATOR.bat`**
Windows ovo prikazuje za svaki `.bat` fajl skinut s interneta koji nema digitalni potpis izdavača — nije znak virusa.
Klikni **More info → Run anyway**.
Da se više ne pojavljuje: prije raspakivanja desni klik na ZIP → **Properties** → označi **Unblock** → OK.
(Kod `git clone` se ovo upozorenje ne pojavljuje.)

**„Windows Defender Firewall has blocked some features“ za Python ili Renode**
Prozor emulatora komunicira s emulatorom preko lokalne adrese `127.0.0.1` — ništa ne ide na internet.
Možeš kliknuti i **Allow** i **Cancel**, radi u oba slučaja.

---

## Česti problemi

| Problem | Rješenje |
|---|---|
| „Python is not installed“ | Python nije u PATH-u — vidi korak 1 (Add python.exe to PATH). |
| „The simulator files were not found…“ | ZIP nije raspakovan — vidi korak 2. |
| ⚙ Setup: ❌ Renode | Instaliraj Renode (`.msi`), pa ponovo pokreni `START SIMULATOR.bat`. |
| ⚙ Setup: ❌ ARM compiler | Instaliraj STM32CubeIDE (ili Arm GNU Toolchain). |
| Prvi Run dugo traje | Normalno: jednom se kompajlira HAL (~20 s). |
| LED na PC13 ne svijetli | PC13 LED svijetli kad je pin **LOW** (`GPIO_PIN_RESET`). |
| Dugme ne reaguje | KEY spaja PA0 na GND — u kodu treba `GPIO_PULLUP`. Za EXTI treba i `HAL_NVIC_EnableIRQ(EXTI0_IRQn)`. |

---

## Razlike u odnosu na pravu pločicu

Ako program radi ovdje, gotovo sigurno radi i na pločici. Na umu imaj:
- **Pravo dugme „odskače“** (bounce) — jedan pritisak može okinuti prekid 2–3 puta; ovdje je pritisak uvijek čist.
- **Zaboravljen `__HAL_RCC_GPIOx_CLK_ENABLE()`**: na pločici pin ne radi, ovdje radi — ali emulator to upozori.
- **Busy-wait petlje** `for(i=0;i<100000;i++)` traju približno; `HAL_Delay`, `osDelay` i timeri su tačni.

---

## Za napredne

Pokretanje bez prozora (ispisuje vremenski dijagram pinova):
```
python -m sim.headless examples\ex01_blink_pc13.c --seconds 3 --press PA0@1.0-1.2
```

Kako radi: `sim/analyze.py` čita kod (pinovi, takt, timeri, taskovi), `sim/cubegen.py` dopunjava CubeMX fajlove,
`sim/build.py` kompajlira s arm-none-eabi-gcc, a Renode izvršava program; `gui/` je prozor emulatora.

**Licence uključenih biblioteka:** STM32 HAL (BSD-3-Clause), CMSIS (Apache-2.0), FreeRTOS (MIT).
