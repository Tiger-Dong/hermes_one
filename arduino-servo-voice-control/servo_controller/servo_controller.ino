/*
 * 语音控制舵机 - Arduino 固件 V2
 * 硬件: Arduino Uno + SG90 舵机 (1~4个) + 按钮
 * 功能: 接收串口指令控制舵机，支持相对/绝对角度，支持多舵机
 * 接线:
 *   - 舵机 #0 信号线 -> D9  (PWM)
 *   - 舵机 #1 信号线 -> D10 (PWM)
 *   - 舵机 #2 信号线 -> D11 (PWM)
 *   - 舵机 #3 信号线 -> D3  (PWM)
 *   - 所有舵机电源线(红) -> 5V (多舵机建议外部电源)
 *   - 所有舵机地线(棕/黑)  -> GND (共地)
 *   - 按钮 -> D2 (一端接D2, 一端接GND, 使用内部上拉)
 *   - LED 状态灯 -> D13 (板载LED)
 */

#include <Servo.h>

// ── 引脚定义 ──
const int BUTTON_PIN = 2;     // 按钮引脚
const int LED_PIN = 13;       // 状态 LED (板载)

// ── 舵机配置 ──
#define SERVO_COUNT 4          // 舵机数量 (1~4)

// 舵机 PWM 引脚映射: [ID] = 引脚号
const int SERVO_PINS[] = {9, 10, 11, 3};

// 舵机角度范围 (SG90)
const int SERVO_MIN = 0;      // 最小角度
const int SERVO_MAX = 180;    // 最大角度
const int SERVO_INIT = 90;    // 初始角度

// ── 串口协议 ──
const char CMD_REL_CW  = 'R';   // 相对顺时针
const char CMD_REL_CCW = 'L';   // 相对逆时针
const char CMD_ABS     = 'A';   // 绝对角度
const char CMD_HOME    = 'H';   // 归零 (单个)
const char CMD_STATUS  = 'S';   // 查询单个状态
const char CMD_BATCH   = 'D';   // 批量操作 (全部)
const char CMD_QUERY_ALL = 'Q'; // 查询所有状态
const char CMD_BUTTON  = 'B';   // 按钮按下通知

// 串口配置
const unsigned long BAUDRATE = 115200;

// ── 全局变量 ──
Servo servos[SERVO_COUNT];
int currentAngle[SERVO_COUNT];
bool buttonPressed = false;
unsigned long lastDebounceTime = 0;
const unsigned long DEBOUNCE_DELAY = 50;  // 消抖 50ms

// ── 辅助函数 ──

/**
 * 从字符串中提取逗号位置
 * 返回: 逗号索引, 未找到返回 -1
 */
int findComma(String str, int startFrom) {
  for (int i = startFrom; i < str.length(); i++) {
    if (str.charAt(i) == ',') return i;
  }
  return -1;
}

/**
 * 将舵机 ID 转换为中文名称
 */
String getServoName(int id) {
  const char* names[] = {"一号", "二号", "三号", "四号"};
  if (id >= 0 && id < SERVO_COUNT) return String(names[id]);
  return String("未知");
}

// ── 初始化 ──

void setup() {
  Serial.begin(BAUDRATE);

  // 初始化引脚
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  pinMode(LED_PIN, OUTPUT);

  // 初始化所有舵机
  for (int i = 0; i < SERVO_COUNT; i++) {
    servos[i].attach(SERVO_PINS[i]);
    servos[i].write(SERVO_INIT);
    currentAngle[i] = SERVO_INIT;
  }

  // 初始化完成信号 (LED 闪烁)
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

// ── 协议 V2 命令处理 ──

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

  // ── D: 批量操作 (全部归零/全部归位) ──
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

  // ── 解析命令格式 ──
  int firstComma = findComma(cmd, 1);
  if (firstComma == -1) {
    Serial.println("ERR,02");
    return;
  }

  // 判断是 V1 格式 (action,value) 还是 V2 格式 (action,id,value)
  int secondComma = findComma(cmd, firstComma + 1);

  int servoId;
  int value;

  if (secondComma != -1) {
    // V2 格式: action,id,value
    servoId = cmd.substring(firstComma + 1, secondComma).toInt();
    value = cmd.substring(secondComma + 1).toInt();
  } else {
    // V1 格式: action,value
    // S 命令特殊: value 参数实际上是舵机 ID (如 S,2 → 查询 2 号)
    if (action == CMD_STATUS) {
      servoId = cmd.substring(firstComma + 1).toInt();
      value = 0;
    } else {
      servoId = 0;
      value = cmd.substring(firstComma + 1).toInt();
    }
  }

  // 检查舵机 ID 范围
  if (servoId < 0 || servoId >= SERVO_COUNT) {
    Serial.println("ERR,03");
    return;
  }

  // 执行命令
  executeSingle(servoId, action, value);
}

/**
 * 执行单个舵机命令
 */
void executeSingle(int servoId, char action, int value) {
  int targetAngle = currentAngle[servoId];

  switch (action) {
    case CMD_REL_CW:  // R - 相对顺时针 (角度减小)
      targetAngle = currentAngle[servoId] - value;
      break;

    case CMD_REL_CCW: // L - 相对逆时针 (角度增大)
      targetAngle = currentAngle[servoId] + value;
      break;

    case CMD_ABS:     // A - 绝对角度
      targetAngle = value;
      break;

    case CMD_HOME:    // H - 归零
      targetAngle = 0;
      break;

    case CMD_STATUS:  // S - 查询状态
      sendSingleStatus(servoId);
      return;

    default:
      Serial.println("ERR,04");
      return;
  }

  // 限制角度范围
  targetAngle = constrain(targetAngle, SERVO_MIN, SERVO_MAX);

  // 执行转动
  servos[servoId].write(targetAngle);
  currentAngle[servoId] = targetAngle;

  // 返回响应 (V2 格式: OK,ID,angle)
  Serial.print("OK,");
  Serial.print(servoId);
  Serial.print(",");
  Serial.println(targetAngle);
}

/**
 * 执行批量操作
 */
void executeBatch(int angle) {
  for (int i = 0; i < SERVO_COUNT; i++) {
    servos[i].write(angle);
    currentAngle[i] = angle;
  }

  // 返回所有舵机状态
  sendAllStatus();
}

/**
 * 发送单个舵机状态
 */
void sendSingleStatus(int servoId) {
  Serial.print("OK,");
  Serial.print(servoId);
  Serial.print(",");
  Serial.println(currentAngle[servoId]);
}

/**
 * 发送所有舵机状态
 * 格式: ALL,0:angle,1:angle,2:angle,3:angle
 */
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
