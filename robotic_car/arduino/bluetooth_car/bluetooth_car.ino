// Bluetooth Controlled Robotic Car - Arduino Code
// Works with: "Bluetooth Terminal HC-05 (by mightyIT)" or any Bluetooth Serial Terminal app
// Components: L293D Motor Driver, HC-05 Bluetooth, Arduino Uno R3, Gear Motors

// Motor Driver Pins (L293D)
const int ENA = 5;   // Enable Motor A (PWM) - Left motor speed
const int ENB = 6;   // Enable Motor B (PWM) - Right motor speed
const int IN1 = 7;   // Motor A Input 1
const int IN2 = 8;   // Motor A Input 2
const int IN3 = 9;   // Motor B Input 3
const int IN4 = 11;  // Motor B Input 4

// Bluetooth Serial (HC-05 uses pins 0/1 on Uno - Hardware Serial)
// We'll use SoftwareSerial on pins 2/3 to avoid conflict with USB Serial
#include <SoftwareSerial.h>
SoftwareSerial BTSerial(2, 3); // RX=2, TX=3 (connect HC-05 TX->2, RX->3 via voltage divider)

char command;
int motorSpeed = 200; // 0-255 (PWM speed)
String inputBuffer = ""; // For multi-character commands

void setup() {
  // Motor pins as outputs
  pinMode(ENA, OUTPUT);
  pinMode(ENB, OUTPUT);
  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  pinMode(IN3, OUTPUT);
  pinMode(IN4, OUTPUT);
  
  // Initialize Serial for debugging
  Serial.begin(9600);
  
  // Initialize Bluetooth Serial
  BTSerial.begin(9600); // HC-05 default baud rate
  
  // Stop motors initially
  stopMotors();
  
  Serial.println("=====================================");
  Serial.println("  Bluetooth Car Ready!");
  Serial.println("  Compatible with: Bluetooth Terminal");
  Serial.println("  HC-05 (by mightyIT) or similar apps");
  Serial.println("=====================================");
  Serial.println("Commands:");
  Serial.println("  F/f = Forward");
  Serial.println("  B/b = Backward");
  Serial.println("  L/l = Left");
  Serial.println("  R/r = Right");
  Serial.println("  S/s = Stop");
  Serial.println("  0-9 = Speed (0=min, 9=max)");
  Serial.println("=====================================");
}

void loop() {
  // Check for Bluetooth commands
  while (BTSerial.available()) {
    char c = BTSerial.read();
    processBluetoothChar(c);
  }
  
  // Also check USB Serial for debugging
  while (Serial.available()) {
    char c = Serial.read();
    processBluetoothChar(c);
  }
}

void processBluetoothChar(char c) {
  // Handle line endings from terminal apps
  if (c == '\n' || c == '\r') {
    if (inputBuffer.length() > 0) {
      processCommand(inputBuffer);
      inputBuffer = "";
    }
    return;
  }
  
  // Build command buffer
  inputBuffer += c;
  
  // Also process single-character commands immediately
  // (for apps that send single chars without newline)
  if (isSingleCharCommand(c)) {
    executeCommand(c);
    inputBuffer = ""; // Clear buffer
  }
}

bool isSingleCharCommand(char c) {
  c = toupper(c);
  return (c == 'F' || c == 'B' || c == 'L' || c == 'R' || c == 'S' || 
          (c >= '0' && c <= '9'));
}

void processCommand(String cmd) {
  cmd.trim();
  cmd.toUpperCase();
  
  Serial.print("Received: ");
  Serial.println(cmd);
  
  // Handle single character commands
  if (cmd.length() == 1) {
    executeCommand(cmd.charAt(0));
    return;
  }
  
  // Handle word commands (from terminal apps)
  if (cmd == "FORWARD" || cmd == "FWD" || cmd == "UP") {
    moveForward();
  }
  else if (cmd == "BACKWARD" || cmd == "BACK" || cmd == "BWD" || cmd == "DOWN") {
    moveBackward();
  }
  else if (cmd == "LEFT") {
    turnLeft();
  }
  else if (cmd == "RIGHT") {
    turnRight();
  }
  else if (cmd == "STOP" || cmd == "STANDBY") {
    stopMotors();
  }
  else if (cmd.startsWith("SPEED") || cmd.startsWith("SPD")) {
    // Extract number: "SPEED 5" or "SPD 7"
    int spaceIdx = cmd.indexOf(' ');
    if (spaceIdx > 0) {
      int speed = cmd.substring(spaceIdx + 1).toInt();
      if (speed >= 0 && speed <= 9) {
        motorSpeed = map(speed, 0, 9, 0, 255);
        Serial.print("Speed set to: ");
        Serial.println(motorSpeed);
      }
    }
  }
  else {
    Serial.print("Unknown command: ");
    Serial.println(cmd);
    Serial.println("Valid: F,B,L,R,S, 0-9, FORWARD, BACKWARD, LEFT, RIGHT, STOP, SPEED X");
  }
}

void executeCommand(char cmd) {
  cmd = toupper(cmd);
  switch (cmd) {
    case 'F':
      moveForward();
      break;
    case 'B':
      moveBackward();
      break;
    case 'L':
      turnLeft();
      break;
    case 'R':
      turnRight();
      break;
    case 'S':
      stopMotors();
      break;
    case '0': case '1': case '2': case '3': case '4':
    case '5': case '6': case '7': case '8': case '9':
      motorSpeed = map(cmd - '0', 0, 9, 0, 255);
      Serial.print("Speed set to: ");
      Serial.println(motorSpeed);
      break;
    default:
      Serial.print("Unknown command: ");
      Serial.println(cmd);
  }
}

void moveForward() {
  // Left motor forward
  digitalWrite(IN1, HIGH);
  digitalWrite(IN2, LOW);
  analogWrite(ENA, motorSpeed);
  
  // Right motor forward
  digitalWrite(IN3, HIGH);
  digitalWrite(IN4, LOW);
  analogWrite(ENB, motorSpeed);
  
  Serial.println(">> Moving FORWARD");
  BTSerial.println("OK: FORWARD");
}

void moveBackward() {
  // Left motor backward
  digitalWrite(IN1, LOW);
  digitalWrite(IN2, HIGH);
  analogWrite(ENA, motorSpeed);
  
  // Right motor backward
  digitalWrite(IN3, LOW);
  digitalWrite(IN4, HIGH);
  analogWrite(ENB, motorSpeed);
  
  Serial.println(">> Moving BACKWARD");
  BTSerial.println("OK: BACKWARD");
}

void turnLeft() {
  // Left motor backward
  digitalWrite(IN1, LOW);
  digitalWrite(IN2, HIGH);
  analogWrite(ENA, motorSpeed);
  
  // Right motor forward
  digitalWrite(IN3, HIGH);
  digitalWrite(IN4, LOW);
  analogWrite(ENB, motorSpeed);
  
  Serial.println(">> Turning LEFT");
  BTSerial.println("OK: LEFT");
}

void turnRight() {
  // Left motor forward
  digitalWrite(IN1, HIGH);
  digitalWrite(IN2, LOW);
  analogWrite(ENA, motorSpeed);
  
  // Right motor backward
  digitalWrite(IN3, LOW);
  digitalWrite(IN4, HIGH);
  analogWrite(ENB, motorSpeed);
  
  Serial.println(">> Turning RIGHT");
  BTSerial.println("OK: RIGHT");
}

void stopMotors() {
  digitalWrite(IN1, LOW);
  digitalWrite(IN2, LOW);
  digitalWrite(IN3, LOW);
  digitalWrite(IN4, LOW);
  analogWrite(ENA, 0);
  analogWrite(ENB, 0);
  
  Serial.println(">> STOPPED");
  BTSerial.println("OK: STOP");
}