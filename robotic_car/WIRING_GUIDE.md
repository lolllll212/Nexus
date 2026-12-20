# Robotic Car - Wiring Guide (Bluetooth Terminal App)

## Components Required
| Component | Quantity |
|-----------|----------|
| Arduino Uno R3 | 1 |
| L293D Motor Driver | 1 |
| HC-05 Bluetooth Module | 1 |
| Gear Motors (TT Motor) | 2 |
| Wheels + Chassis | 1 set |
| Battery (7.4V-12V LiPo or 9V) | 1 |
| Jumper Wires (Male-Female, Male-Male) | Assorted |
| 2x Resistors (1kΩ, 2kΩ) | 1 each |

---

## L293D Pinout Reference
```
       ┌─────────────┐
  1 ───│ 1        16 │─── VCC1 (5V from Arduino)
  2 ───│ 2        15 │─── OUT4 (Motor B)
  3 ───│ 3        14 │─── OUT3 (Motor B)
  4 ───│ 4        13 │─── GND
  5 ───│ 5        12 │─── GND
  6 ───│ 6        11 │─── OUT2 (Motor A)
  7 ───│ 7        10 │─── OUT1 (Motor A)
  8 ───│ 8         9 │─── VCC2 (Motor Power 6-12V)
       └─────────────┘
```

---

## Wiring Connections

### 1. Arduino ↔ L293D Motor Driver
| Arduino Pin | L293D Pin | Function |
|-------------|-----------|----------|
| 5 (PWM) | Pin 1 (EN1) | Left Motor Speed (ENA) |
| 6 (PWM) | Pin 9 (EN2) | Right Motor Speed (ENB) |
| 7 | Pin 2 (IN1) | Left Motor Direction 1 |
| 8 | Pin 7 (IN2) | Left Motor Direction 2 |
| 9 | Pin 10 (IN3) | Right Motor Direction 1 |
| 11 | Pin 15 (IN4) | Right Motor Direction 2 |
| 5V | Pin 16 (VCC1) | Logic Power |
| GND | Pin 4, 5, 12, 13 | Ground (all 4 GND pins) |

### 2. L293D ↔ Motors
| L293D Pin | Motor | Connection |
|-----------|-------|------------|
| Pin 3 (OUT1) | Left Motor | Terminal 1 |
| Pin 6 (OUT2) | Left Motor | Terminal 2 |
| Pin 11 (OUT3) | Right Motor | Terminal 1 |
| Pin 14 (OUT4) | Right Motor | Terminal 2 |
| Pin 8 (VCC2) | External Battery + | **Motor Power (6-12V)** |  

### 3. Arduino ↔ HC-05 Bluetooth Module
| Arduino Pin | HC-05 Pin | Notes |
|-------------|-----------|-------|
| Pin 2 (Software RX) | TX | Direct (3.3V output OK for Arduino input) |
| Pin 3 (Software TX) | RX | **Voltage divider REQUIRED!** |
| 5V | VCC | HC-05 typically 5V tolerant |
| GND | GND | Common ground |

> **⚠️ CRITICAL: Voltage Divider for HC-05 RX Pin**
> HC-05 works on 3.3V logic. Arduino Pin 3 (TX, 5V) → HC-05 RX needs voltage divider:
> ```
> Arduino Pin 3 ───[1kΩ Resistor]───┬───[2kΩ Resistor]─── GND
>                                   │
>                              HC-05 RX Pin
> ```
> **Without this, you may damage the HC-05 module!**

### 4. Power Connections
| Source | Connects To | Notes |
|--------|-------------|-------|
| Battery + (7.4V-12V) | L293D Pin 8 (VCC2) | Motor power |
| Battery - | L293D GND pins (4,5,12,13) + Arduino GND | Common ground |
| Arduino 5V | L293D Pin 16 (VCC1) | Logic power |
| Arduino 5V | HC-05 VCC | Module power |

---

## Wiring Diagram (Text-Based)

```
                    ┌─────────────────────────┐
                    │      BATTERY            │
                    │    (7.4V - 12V)         │
                    └───────────┬─────────────┘
                                │
                    ┌───────────┴───────────┐
                    │                       │
              ┌─────┴─────┐           ┌─────┴─────┐
              │  L293D    │           │  ARDUINO  │
              │  Pin 8    │           │   5V/GND  │
              │  (VCC2)   │           │           │
              └───────────┘           └───────────┘
                    │                       │
         ┌──────────┼──────────┐            │
         │          │          │            │
    ┌────┴────┐ ┌───┴───┐ ┌────┴────┐       │
    │ Motor A │ │ GND   │ │ Motor B │       │
    │ (Left)  │ │(4,5,  │ │ (Right) │       │
    └────┬────┘ │12,13) │ └────┬────┘       │
         │      └───────┘      │            │
         │                    │            │
    ┌────┴────┐          ┌────┴────┐       │
    │ IN1/IN2 │          │ IN3/IN4 │       │
    │ (Pins 2,│          │(Pins 10,│       │
    │  7)     │          │  15)    │       │
    └────┬────┘          └────┬────┘       │
         │                    │            │
         └────────┬───────────┘            │
                  │                        │
           ┌──────┴──────┐         ┌───────┴───────┐
           │  ARDUINO    │         │   HC-05       │
           │  Pins 7,8,  │         │               │
           │  9,11,5,6   │         │  TX ──────────┼── Arduino Pin 2
           │             │         │               │
           │  Pin 2 ←────┼─────────┤               │
           │             │         │               │
           │  Pin 3 ─────┼────[1kΩ]┤               │
           │             │         │        │      │
           │             │         │       [2kΩ]    │
           │             │         │        │      │
           └─────────────┘         │        └── GND │
                                   └────────────────┘
```

---

## Motor Direction Logic (L293D)

| IN1 | IN2 | Motor A (Left) | IN3 | IN4 | Motor B (Right) |
|-----|-----|----------------|-----|-----|-----------------|
| H   | L   | Forward        | H   | L   | Forward         |
| L   | H   | Backward       | L   | H   | Backward        |
| L   | L   | Stop (Brake)   | L   | L   | Stop (Brake)    |
| H   | H   | Stop (Brake)   | H   | H   | Stop (Brake)    |

---

## Testing Steps

### 1. Test Motors First (without Bluetooth)
1. Upload the Arduino code
2. Open **Serial Monitor** (9600 baud, "Both NL & CR")
3. Type these commands and press Enter:
   - `F` → Forward
   - `B` → Backward  
   - `L` → Left
   - `R` → Right
   - `S` → Stop
   - `5` → Set speed to 5 (0-9)

### 2. Pair HC-05 with Phone
1. Power on Arduino (HC-05 LED blinks fast = not paired)
2. Phone Settings → Bluetooth → Scan
3. Select "HC-05" → Pair (PIN: **1234** or **0000**)
4. HC-05 LED blinks **slowly (2 sec on/off)** = paired successfully

### 3. Use "Bluetooth Terminal HC-05 (by mightyIT)" App
1. Install from Play Store: **Bluetooth Terminal HC-05** (by mightyIT)
2. Open app → Click **Connect** (plug icon)
3. Select **HC-05** from device list
4. Once connected, send commands:

| Send This | Action |
|-----------|--------|
| `F` | Forward |
| `B` | Backward |
| `L` | Left |
| `R` | Right |
| `S` | Stop |
| `0` to `9` | Speed 0-9 |
| `FORWARD` | Forward (word command) |
| `BACKWARD` | Backward |
| `LEFT` | Left |
| `RIGHT` | Right |
| `STOP` | Stop |
| `SPEED 5` | Set speed to 5 |

> **Tip**: In the app, you can create **macro buttons** for each command for easier control!

### 4. Verify in Serial Monitor
You'll see responses like:
```
>> Moving FORWARD
OK: FORWARD
>> Turning LEFT
OK: LEFT
>> STOPPED
OK: STOP
```

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Motors don't spin | Check battery on L293D Pin 8 (VCC2), motor wiring to OUT pins |
| Car spins in circles | Swap left/right motor wires on L293D (OUT1/OUT2 vs OUT3/OUT4) |
| Bluetooth won't connect | Verify voltage divider on HC-05 RX, check baud rate 9600, re-pair |
| Jittery/weak movement | Battery voltage low - use 7.4V+ LiPo, increase motorSpeed in code |
| One motor only works | Check ENA/ENB (Pins 5,6) PWM wiring, IN1-IN4 connections |
| HC-05 LED fast blink | Not paired - pair in phone Bluetooth settings first |
| App shows "Unable to connect" | HC-05 not in pairing mode, or already connected to another device |
| Commands not working | Check Serial Monitor for "Received:" - verify wiring, try USB Serial first |

---

## App Configuration Tips (Bluetooth Terminal HC-05)

### Create Macro Buttons (Easier Control)
1. In app → **Menu** (3 dots) → **Macros**
2. Click **+** to add:
   - Name: `▲ Forward` → Value: `F`
   - Name: `▼ Backward` → Value: `B`
   - Name: `◄ Left` → Value: `L`
   - Name: `► Right` → Value: `R`
   - Name: `■ Stop` → Value: `S`
3. Buttons appear on main screen for quick tap control!

### Settings to Check
- **Baud Rate**: 9600 (default)
- **Line Ending**: LF (\n) or CR+LF (\r\n) - both work
- **Auto Connect**: Enable for faster reconnection

---

## Safety Notes

- **Always disconnect battery** when wiring
- Use **Li-ion/LiPo battery with protection circuit**
- L293D gets hot - add heatsink for continuous use
- Maximum motor current: 600mA per channel (L293D limit)
- For higher current motors, use **L298N driver** instead
- Voltage divider on HC-05 RX is **mandatory** to prevent damage