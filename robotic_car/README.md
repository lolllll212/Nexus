# Bluetooth Controlled Robotic Car

Control a robotic car using **Arduino Uno + L293D + HC-05** with any Bluetooth Terminal app (like "Bluetooth Terminal HC-05 by mightyIT").

## 🚗 Features
- **4-direction control**: Forward, Backward, Left, Right
- **Speed control**: 10 levels (0-9)
- **Works with any Bluetooth Serial Terminal app**
- **Real-time feedback** in app and Serial Monitor

## 📦 Components Required

| Part | Qty | Est. Cost |
|------|-----|-----------|
| Arduino Uno R3 | 1 | $10-25 |
| L293D Motor Driver IC | 1 | $2-5 |
| HC-05 Bluetooth Module | 1 | $5-10 |
| TT Gear Motors + Wheels | 2 | $8-15 |
| Robot Chassis | 1 | $5-15 |
| 7.4V-12V Battery (LiPo/9V) | 1 | $5-15 |
| Jumper Wires + 1kΩ, 2kΩ resistors | 1 set | $3-8 |
| **Total** | | **~$38-93** |

## 📁 Project Structure

```
robotic_car/
├── arduino/
│   └── bluetooth_car/
│       └── bluetooth_car.ino       # Arduino sketch (works with terminal apps)
├── WIRING_GUIDE.md                 # Complete wiring diagram
└── README.md                       # This file
```

## 🚀 Quick Start

### 1. Hardware Assembly
Follow [WIRING_GUIDE.md](WIRING_GUIDE.md) for complete wiring diagram.

**Critical Connections:**
```
Arduino → L293D
Pin 5  → EN1 (ENA) - Left Speed
Pin 6  → EN2 (ENB) - Right Speed
Pin 7  → IN1
Pin 8  → IN2
Pin 9  → IN3
Pin 11 → IN4
5V     → VCC1 (Pin 16)
GND    → GND (Pins 4,5,12,13)

Arduino → HC-05
Pin 2  → HC-05 TX (direct)
Pin 3  → HC-05 RX (VIA VOLTAGE DIVIDER: 1kΩ/2kΩ!) ⚠️
5V     → VCC
GND    → GND

Battery → L293D
+ (7.4-12V) → VCC2 (Pin 8)
-           → GND (shared with Arduino)
```

### 2. Arduino Setup
1. Open `arduino/bluetooth_car/bluetooth_car.ino` in Arduino IDE
2. Select **Tools → Board → Arduino Uno**
3. Select correct **Port**
4. Click **Upload**

### 3. Pair HC-05 with Phone
1. Power on Arduino (connect battery)
2. Phone Settings → Bluetooth → Scan → **HC-05**
3. Pair (PIN: **1234** or **0000**)
4. HC-05 LED blinks **slowly** = paired

### 4. Install & Use Bluetooth Terminal App
1. Install: **Bluetooth Terminal HC-05 (by mightyIT)** from Play Store
2. Open app → Tap **Connect** (plug icon) → Select **HC-05**
3. Send commands:

| Command | Action |
|---------|--------|
| `F` | Forward |
| `B` | Backward |
| `L` | Left |
| `R` | Right |
| `S` | Stop |
| `0`-`9` | Speed (0=min, 9=max) |
| `FORWARD` | Forward (word) |
| `BACKWARD` | Backward |
| `LEFT` | Left |
| `RIGHT` | Right |
| `STOP` | Stop |
| `SPEED 5` | Set speed to 5 |

### 5. Pro Tip: Create Macro Buttons
In app: **Menu → Macros → +** → Create buttons:
- `▲ Forward` = `F`
- `▼ Backward` = `B`
- `◄ Left` = `L`
- `► Right` = `R`
- `■ Stop` = `S`

Now you have on-screen buttons!

## 🔧 Troubleshooting

| Issue | Fix |
|-------|-----|
| Motors don't spin | Check battery on L293D Pin 8, motor wiring |
| Car spins in place | Swap left/right motor wires on L293D |
| Bluetooth won't connect | Verify voltage divider on HC-05 RX, check baud 9600 |
| Jittery movement | Increase motorSpeed, use higher capacity battery (7.4V+ LiPo) |
| App can't find HC-05 | Put HC-05 in pairing mode (fast blink), pair in phone settings first |
| Commands ignored | Open Serial Monitor (9600) to debug - type commands there first |

## 📝 Customization

### Change Motor Pins
Edit `bluetooth_car.ino`:
```cpp
const int ENA = 5;   // Change as needed
const int ENB = 6;
const int IN1 = 7;
const int IN2 = 8;
const int IN3 = 9;
const int IN4 = 11;
```

### Adjust Speed Range
```cpp
int motorSpeed = 200;  // Default (0-255)
// Speed mapping: 0-9 → 0-255
motorSpeed = map(speedLevel, 0, 9, 0, 255);
```

### Add More Commands
```cpp
case 'X':  // Custom action
  // Your code here
  break;
```

## 🛡️ Safety
- Always disconnect battery when wiring
- Use LiPo battery with protection circuit
- **Voltage divider on HC-05 RX is MANDATORY** (1kΩ/2kΩ)
- L293D max 600mA/channel - add heatsink for continuous use
- For higher power motors, use L298N driver instead

## 📄 License
MIT License - Free to use and modify

---

**Control your car with any Bluetooth Terminal app!** 🚗📱