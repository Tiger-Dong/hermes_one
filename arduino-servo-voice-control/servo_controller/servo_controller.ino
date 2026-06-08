/*
 * 语音控制步进电机 - Arduino 固件 V5
 * 硬件: Arduino Uno + 28BYJ-48 步进电机 (×2) + 按钮
 * 功能: 接收串口指令控制步进电机，支持绝对/相对角度、连续旋转、速度控制、脉冲步进
 * 接线:
 *   - 步进 #0 IN1~IN4 -> D2,D3,D4,D5
 *   - 步进 #1 IN1~IN4 -> D6,D7,D8,D9
 *   - D10, D11 已释放 (可用于其他 GPIO)
 *   - 按钮 -> D12 (一端接D12, 一端接GND, 使用内部上拉)
 *   - LED 状态灯 -> D13 (板载LED)
 */

// ── 引脚定义 ──
const int BUTTON_PIN = 12;    // 按钮引脚
const int LED_PIN = 13;       // 状态 LED (板载)

// ── 步进配置 ──
#define STEPPER_COUNT 2
#define STEPS_PER_REV 4096     // 28BYJ-48 半步模式每圈步数

// 软件配置：电机连接状态（0=未连接, 1=已连接）
#define STEPPER0_CONNECTED 1
#define STEPPER1_CONNECTED 1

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

// ── 串口协议 V5 (步进专用) ──
const char CMD_STEPPER_ABS    = 'T';
const char CMD_STEPPER_CW     = 'U';
const char CMD_STEPPER_CCW    = 'V';
const char CMD_STEPPER_HOME   = 'W';
const char CMD_STEPPER_CONT   = 'X';
const char CMD_STEPPER_SPEED  = 'C';
const char CMD_STEPPER_STOP   = 'Z';
const char CMD_STEPPER_PULSE  = 'P';  // 新增: 脉冲步进
const char CMD_BATCH_HOME     = 'D';
const char CMD_QUERY_ALL      = 'E';
const char CMD_STOP_ALL       = 'F';

const unsigned long BAUDRATE = 115200;

// ── 全局变量 ──
int stepperCurrentStep[STEPPER_COUNT];
int stepperAngle[STEPPER_COUNT];
int stepperSpeed[STEPPER_COUNT];
bool stepperRunning[STEPPER_COUNT];
int stepperDir[STEPPER_COUNT];
bool stepperConnected[STEPPER_COUNT];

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

  // D10, D11 已释放，可作为通用 GPIO 使用
  // 如需使用，取消下面注释:
  // pinMode(10, OUTPUT); pinMode(11, OUTPUT);

  // 初始化连接状态（软件配置）
  stepperConnected[0] = (STEPPER0_CONNECTED == 1);
  stepperConnected[1] = (STEPPER1_CONNECTED == 1);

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

  // LED 闪烁三次表示启动
  for (int i = 0; i < 3; i++) {
    digitalWrite(LED_PIN, HIGH);
    delay(200);
    digitalWrite(LED_PIN, LOW);
    delay(200);
  }

  // 发送 INIT 连接状态报告
  Serial.print("INIT,");
  for (int i = 0; i < STEPPER_COUNT; i++) {
    Serial.print("S"); Serial.print(i); Serial.print(":");
    Serial.print(stepperConnected[i] ? "1" : "0");
    if (i < STEPPER_COUNT - 1) Serial.print(",");
  }
  Serial.println();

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
  if ((millis() - lastDebounceTime) <= DEBOUNCE_DELAY) {
    return;
  }

  int reading = digitalRead(BUTTON_PIN);

  if (reading == LOW && !buttonPressed) {
    buttonPressed = true;
    lastDebounceTime = millis();
    Serial.println("BTN_PRESSED");
    digitalWrite(LED_PIN, HIGH);
  } else if (reading == HIGH && buttonPressed) {
    buttonPressed = false;
    lastDebounceTime = millis();
    digitalWrite(LED_PIN, LOW);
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

  // ── E: 查询所有步进状态 ──
  if (action == CMD_QUERY_ALL) {
    sendAllStepperStatus();
    return;
  }

  // ── F: 停止所有步进 ──
  if (action == CMD_STOP_ALL) {
    for (int i = 0; i < STEPPER_COUNT; i++) {
      stepperRunning[i] = false;
      stepperDir[i] = 0;
      releaseStepper(i);
    }
    Serial.println("OKS,0,0");
    return;
  }

  // ── D: 批量归零 (所有步进) ──
  if (action == CMD_BATCH_HOME) {
    int firstComma = findComma(cmd, 1);
    if (firstComma == -1) {
      Serial.println("ERR,02");
      return;
    }
    int angle = cmd.substring(firstComma + 1).toInt();
    executeBatch(angle);
    return;
  }

  // ── 解析通用四段式: action,id,value[,speed] ──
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

  // 检查设备是否连接
  if (devId >= 0 && devId < STEPPER_COUNT && !stepperConnected[devId]) {
    Serial.print("ERR,05,");
    Serial.println(devId);
    return;
  }

  // 步进命令
  if (action == CMD_STEPPER_ABS || action == CMD_STEPPER_CW ||
      action == CMD_STEPPER_CCW || action == CMD_STEPPER_HOME ||
      action == CMD_STEPPER_CONT || action == CMD_STEPPER_SPEED ||
      action == CMD_STEPPER_STOP || action == CMD_STEPPER_PULSE) {
    if (devId < 0 || devId >= STEPPER_COUNT) {
      Serial.println("ERR,03");
      return;
    }
    executeStepper(devId, action, value, speed);
    return;
  }

  Serial.println("ERR,04");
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
    case CMD_STEPPER_PULSE:// P: 脉冲步进（value 可为负，负=逆时针）
      stepStepper(id, value, speed);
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

// ── 批量操作 — 所有步进归零/归位 ──

void executeBatch(int angle) {
  for (int i = 0; i < STEPPER_COUNT; i++) {
    if (stepperConnected[i]) {
      moveStepperTo(i, angle, 5);
    }
  }
  sendAllStepperStatus();
}

// ── 发送状态 ──

void sendAllStepperStatus() {
  Serial.print("ALL,");
  for (int i = 0; i < STEPPER_COUNT; i++) {
    Serial.print("S");
    Serial.print(i);
    Serial.print(":");
    Serial.print(stepperAngle[i]);
    if (i < STEPPER_COUNT - 1) Serial.print(",");
  }
  Serial.println();
}
