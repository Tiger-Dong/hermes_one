/*
 * 语音控制舵机+步进 - Arduino 固件 V3
 * 硬件: Arduino Uno + SG90 舵机 (×2) + 28BYJ-48 步进电机 (×1~2) + 按钮
 * 功能: 接收串口指令控制舵机和步进电机，支持相对/绝对角度、连续旋转、速度控制
 * 接线:
 *   - 舵机 #0 信号线 -> D10 (PWM)
 *   - 舵机 #1 信号线 -> D11 (PWM)
 *   - 步进 #0 IN1~IN4 -> D2,D3,D4,D5
 *   - 步进 #1 IN1~IN4 -> D6,D7,D8,D9 (预留)
 *   - 所有舵机电源线(红) -> 5V (多舵机建议外部电源)
 *   - 所有舵机地线(棕/黑) -> GND (共地)
 *   - 按钮 -> D12 (一端接D12, 一端接GND, 使用内部上拉)
 *   - LED 状态灯 -> D13 (板载LED)
 */

#include <Servo.h>

// ── 引脚定义 ──
const int BUTTON_PIN = 12;    // 按钮引脚
const int LED_PIN = 13;       // 状态 LED (板载)

// ── 舵机配置 ──
#define SERVO_COUNT 2          // 舵机数量
const int SERVO_PINS[] = {10, 11};
const int SERVO_MIN = 0;
const int SERVO_MAX = 180;
const int SERVO_INIT = 90;

// ── 步进配置 ──
#define STEPPER_COUNT 2
#define STEPS_PER_REV 4096     // 28BYJ-48 半步模式每圈步数
const int STEPPER_PINS[STEPPER_COUNT][4] = {
  {2, 3, 4, 5},
  {6, 7, 8, 9}
};
const int STEP_SEQ[8][4] = {
  {1, 0, 0, 1},
  {1, 0, 0, 0},
  {1, 1, 0, 0},
  {0, 1, 0, 0},
  {0, 1, 1, 0},
  {0, 0, 1, 0},
  {0, 0, 1, 1},
  {0, 0, 0, 1}
};

// ── 串口协议 ──
const char CMD_REL_CW   = 'R';
const char CMD_REL_CCW  = 'L';
const char CMD_ABS      = 'A';
const char CMD_HOME     = 'H';
const char CMD_STATUS   = 'S';
const char CMD_BATCH    = 'D';
const char CMD_QUERY_ALL = 'Q';
const char CMD_STEPPER_ABS    = 'T';
const char CMD_STEPPER_CW     = 'U';
const char CMD_STEPPER_CCW    = 'V';
const char CMD_STEPPER_HOME   = 'W';
const char CMD_STEPPER_CONT   = 'X';
const char CMD_STEPPER_SPEED  = 'C';
const char CMD_STEPPER_STOP   = 'Z';
const char CMD_QUERY_EVERYTHING = 'E';
const char CMD_STOP_ALL_STEPPERS = 'F';

const unsigned long BAUDRATE = 115200;

// ── 全局变量 ──
Servo servos[SERVO_COUNT];
int currentAngle[SERVO_COUNT];

int stepperCurrentStep[STEPPER_COUNT];
int stepperAngle[STEPPER_COUNT];
int stepperSpeed[STEPPER_COUNT];
bool stepperRunning[STEPPER_COUNT];
int stepperDir[STEPPER_COUNT];

bool buttonPressed = false;
unsigned long lastDebounceTime = 0;
const unsigned long DEBOUNCE_DELAY = 50;
unsigned long lastStepTime[STEPPER_COUNT] = {0, 0};

// ── 辅助函数 ──

int findComma(String str, int startFrom) {
  for (int i = startFrom; i < str.length(); i++) {
    if (str.charAt(i) == ',') return i;
  }
  return -1;
}

String getServoName(int id) {
  const char* names[] = {"一号", "二号"};
  if (id >= 0 && id < SERVO_COUNT) return String(names[id]);
  return String("未知");
}

String getStepperName(int id) {
  const char* names[] = {"一号", "二号"};
  if (id >= 0 && id < STEPPER_COUNT) return String(names[id]);
  return String("未知");
}

// ── 步进控制 ──

void setStepperCoils(int id, int seqIdx) {
  for (int p = 0; p < 4; p++) {
    digitalWrite(STEPPER_PINS[id][p], STEP_SEQ[seqIdx][p]);
  }
}

void releaseStepper(int id) {
  for (int p = 0; p < 4; p++) {
    digitalWrite(STEPPER_PINS[id][p], LOW);
  }
}

void stepStepper(int id, int steps, int speedLevel) {
  int delayMs = map(speedLevel, 1, 10, 20, 2);
  for (int i = 0; i < abs(steps); i++) {
    if (Serial.available() > 0) break;
    if (steps > 0) stepperCurrentStep[id]++;
    else stepperCurrentStep[id]--;
    stepperCurrentStep[id] = ((stepperCurrentStep[id] % STEPS_PER_REV) + STEPS_PER_REV) % STEPS_PER_REV;
    setStepperCoils(id, stepperCurrentStep[id] % 8);
    delay(delayMs);
  }
  releaseStepper(id);
  stepperAngle[id] = (int)((long)stepperCurrentStep[id] * 360L / STEPS_PER_REV);
}

void moveStepperTo(int id, int targetAngle, int speedLevel) {
  targetAngle = ((targetAngle % 360) + 360) % 360;
  int current = stepperAngle[id];
  int diff = targetAngle - current;
  if (diff > 180) diff -= 360;
  if (diff < -180) diff += 360;
  int steps = (int)((long)diff * STEPS_PER_REV / 360L);
  stepStepper(id, steps, speedLevel);
}

// ── 初始化 ──

void setup() {
  Serial.begin(BAUDRATE);

  pinMode(BUTTON_PIN, INPUT_PULLUP);
  pinMode(LED_PIN, OUTPUT);

  for (int i = 0; i < SERVO_COUNT; i++) {
    servos[i].attach(SERVO_PINS[i]);
    servos[i].write(SERVO_INIT);
    currentAngle[i] = SERVO_INIT;
  }

  for (int i = 0; i < STEPPER_COUNT; i++) {
    for (int p = 0; p < 4; p++) {
      pinMode(STEPPER_PINS[i][p], OUTPUT);
      digitalWrite(STEPPER_PINS[i][p], LOW);
    }
    stepperCurrentStep[i] = 0;
    stepperAngle[i] = 0;
    stepperSpeed[i] = 5;
    stepperRunning[i] = false;
    stepperDir[i] = 0;
  }

  digitalWrite(LED_PIN, HIGH);
  delay(200);
  digitalWrite(LED_PIN, LOW);
  delay(200);
  digitalWrite(LED_PIN, HIGH);
  delay(200);
  digitalWrite(LED_PIN, LOW);

  Serial.println("READY");
}

// ── 主循环 ──

void loop() {
  checkButton();
  updateSteppers();

  if (Serial.available() > 0) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    processCommand(cmd);
  }
}

// ── 按钮检测 ──

void checkButton() {
  int reading = digitalRead(BUTTON_PIN);

  if (reading == LOW && !buttonPressed) {
    if ((millis() - lastDebounceTime) > DEBOUNCE_DELAY) {
      buttonPressed = true;
      lastDebounceTime = millis();
      Serial.println("BTN_PRESSED");
      digitalWrite(LED_PIN, HIGH);
    }
  } else if (reading == HIGH && buttonPressed) {
    if ((millis() - lastDebounceTime) > DEBOUNCE_DELAY) {
      buttonPressed = false;
      lastDebounceTime = millis();
      digitalWrite(LED_PIN, LOW);
    }
  }
}

// ── 连续旋转更新 (非阻塞) ──

void updateSteppers() {
  for (int i = 0; i < STEPPER_COUNT; i++) {
    if (!stepperRunning[i]) continue;
    int delayMs = map(stepperSpeed[i], 1, 10, 20, 2);
    if (millis() - lastStepTime[i] >= (unsigned long)delayMs) {
      lastStepTime[i] = millis();
      if (stepperDir[i] == 1) stepperCurrentStep[i]++;
      else stepperCurrentStep[i]--;
      stepperCurrentStep[i] = ((stepperCurrentStep[i] % STEPS_PER_REV) + STEPS_PER_REV) % STEPS_PER_REV;
      setStepperCoils(i, stepperCurrentStep[i] % 8);
    }
  }
}

// ── 命令处理 ──

void processCommand(String cmd) {
  if (cmd.length() < 1) {
    Serial.println("ERR,01");
    return;
  }

  char action = cmd.charAt(0);

  // ── Q: 查询所有舵机状态 ──
  if (action == CMD_QUERY_ALL) {
    sendAllStatus();
    return;
  }

  // ── E: 查询所有设备状态 (舵机+步进) ──
  if (action == CMD_QUERY_EVERYTHING) {
    sendEverythingStatus();
    return;
  }

  // ── F: 停止所有步进 ──
  if (action == CMD_STOP_ALL_STEPPERS) {
    for (int i = 0; i < STEPPER_COUNT; i++) {
      stepperRunning[i] = false;
      stepperDir[i] = 0;
      releaseStepper(i);
    }
    Serial.println("OKS,0,0");
    return;
  }

  // ── D: 批量操作 (全部归零/归位) — 同时归零舵机+步进 ──
  if (action == CMD_BATCH) {
    int firstComma = findComma(cmd, 1);
    if (firstComma == -1) {
      Serial.println("ERR,02");
      return;
    }
    int angle = cmd.substring(firstComma + 1).toInt();
    executeBatch(angle);
    return;
  }

  // ── 解析通用三段/四段式: action,id,value[,speed] ──
  int firstComma = findComma(cmd, 1);
  if (firstComma == -1) {
    Serial.println("ERR,02");
    return;
  }
  int secondComma = findComma(cmd, firstComma + 1);
  if (secondComma == -1) {
    Serial.println("ERR,02");
    return;
  }
  int thirdComma = findComma(cmd, secondComma + 1);

  int devId = cmd.substring(firstComma + 1, secondComma).toInt();
  int value = cmd.substring(secondComma + 1, thirdComma == -1 ? cmd.length() : thirdComma).toInt();
  int speed = (thirdComma == -1) ? 5 : cmd.substring(thirdComma + 1).toInt();

  // 步进命令
  if (action == CMD_STEPPER_ABS || action == CMD_STEPPER_CW ||
      action == CMD_STEPPER_CCW || action == CMD_STEPPER_HOME ||
      action == CMD_STEPPER_CONT || action == CMD_STEPPER_SPEED ||
      action == CMD_STEPPER_STOP) {
    if (devId < 0 || devId >= STEPPER_COUNT) {
      Serial.println("ERR,03");
      return;
    }
    executeStepper(devId, action, value, speed);
    return;
  }

  // 舵机命令
  if (devId < 0 || devId >= SERVO_COUNT) {
    Serial.println("ERR,03");
    return;
  }
  executeSingle(devId, action, value);
}

// ── 执行单个舵机命令 ──

void executeSingle(int servoId, char action, int value) {
  int targetAngle = currentAngle[servoId];

  switch (action) {
    case CMD_REL_CW:
      targetAngle = currentAngle[servoId] - value;
      break;
    case CMD_REL_CCW:
      targetAngle = currentAngle[servoId] + value;
      break;
    case CMD_ABS:
      targetAngle = value;
      break;
    case CMD_HOME:
      targetAngle = 0;
      break;
    case CMD_STATUS:
      sendSingleStatus(servoId);
      return;
    default:
      Serial.println("ERR,04");
      return;
  }

  targetAngle = constrain(targetAngle, SERVO_MIN, SERVO_MAX);
  servos[servoId].write(targetAngle);
  currentAngle[servoId] = targetAngle;

  Serial.print("OK,");
  Serial.print(servoId);
  Serial.print(",");
  Serial.println(targetAngle);
}

// ── 执行步进命令 ──

void executeStepper(int id, char action, int value, int speed) {
  switch (action) {
    case CMD_STEPPER_ABS:  // T: 绝对角度
      moveStepperTo(id, value, speed);
      break;
    case CMD_STEPPER_CW:   // U: 顺时针相对
      stepStepper(id, (int)((long)value * STEPS_PER_REV / 360L), speed);
      break;
    case CMD_STEPPER_CCW:  // V: 逆时针相对
      stepStepper(id, -(int)((long)value * STEPS_PER_REV / 360L), speed);
      break;
    case CMD_STEPPER_HOME: // W: 归零
      moveStepperTo(id, 0, speed);
      break;
    case CMD_STEPPER_CONT: // X: 连续旋转 (1=CW, 2=CCW; 0=兼容旧版停止)
      if (value == 1 || value == 2) {
        stepperRunning[id] = true;
        stepperDir[id] = value;
        stepperSpeed[id] = constrain(speed, 1, 10);
        lastStepTime[id] = millis();
      } else if (value == 0) {
        stepperRunning[id] = false;
        stepperDir[id] = 0;
        releaseStepper(id);
      } else {
        Serial.println("ERR,04");
        return;
      }
      break;
    case CMD_STEPPER_SPEED:// C: 设置速度
      stepperSpeed[id] = constrain(value, 1, 10);
      break;
    case CMD_STEPPER_STOP: // Z: 停止
      stepperRunning[id] = false;
      stepperDir[id] = 0;
      releaseStepper(id);
      break;
    default:
      Serial.println("ERR,04");
      return;
  }

  Serial.print("OKS,");
  Serial.print(id);
  Serial.print(",");
  Serial.println(stepperAngle[id]);
}

// ── 批量操作 — 舵机 + 步进归零/归位 ──

void executeBatch(int angle) {
  for (int i = 0; i < SERVO_COUNT; i++) {
    servos[i].write(angle);
    currentAngle[i] = angle;
  }
  for (int i = 0; i < STEPPER_COUNT; i++) {
    moveStepperTo(i, angle, 5);
  }
  sendEverythingStatus();
}

// ── 发送状态 — 单舵机 / 单步进 / 全部 ──

void sendSingleStatus(int servoId) {
  Serial.print("OK,");
  Serial.print(servoId);
  Serial.print(",");
  Serial.println(currentAngle[servoId]);
}

void sendAllStatus() {
  Serial.print("ALL,");
  for (int i = 0; i < SERVO_COUNT; i++) {
    Serial.print(i);
    Serial.print(":");
    Serial.print(currentAngle[i]);
    if (i < SERVO_COUNT - 1) Serial.print(",");
  }
  Serial.println();
}

void sendEverythingStatus() {
  Serial.print("ALL,");
  for (int i = 0; i < SERVO_COUNT; i++) {
    Serial.print(i);
    Serial.print(":");
    Serial.print(currentAngle[i]);
    Serial.print(",");
  }
  for (int i = 0; i < STEPPER_COUNT; i++) {
    Serial.print("S");
    Serial.print(i);
    Serial.print(":");
    Serial.print(stepperAngle[i]);
    if (i < STEPPER_COUNT - 1) Serial.print(",");
  }
  Serial.println();
}
