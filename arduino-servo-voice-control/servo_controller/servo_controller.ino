/*
 * 语音控制舵机 - Arduino 固件
 * 硬件: Arduino Uno + SG90 舵机 + 按钮
 * 功能: 接收串口指令控制舵机，支持相对/绝对角度
 * 接线:
 *   - 舵机信号线 -> D9 (PWM)
 *   - 舵机电源线(红) -> 5V
 *   - 舵机地线(棕/黑) -> GND
 *   - 按钮 -> D2 (一端接D2, 一端接GND, 使用内部上拉)
 *   - LED 状态灯 -> D13 (板载LED)
 */

#include <Servo.h>

// 引脚定义
const int SERVO_PIN = 9;      // 舵机 PWM 引脚
const int BUTTON_PIN = 2;     // 按钮引脚
const int LED_PIN = 13;       // 状态 LED (板载)

// 舵机参数
const int SERVO_MIN = 0;      // 最小角度
const int SERVO_MAX = 180;    // 最大角度 (SG90)
const int SERVO_INIT = 90;    // 初始角度

// 串口协议
const char CMD_REL_CW = 'R';   // 相对顺时针
const char CMD_REL_CCW = 'L';  // 相对逆时针
const char CMD_ABS = 'A';      // 绝对角度
const char CMD_HOME = 'H';     // 归零
const char CMD_STATUS = 'S';   // 查询状态
const char CMD_BUTTON = 'B';   // 按钮按下通知

// 串口配置
const int BAUDRATE = 115200;

Servo servo;
int currentAngle = SERVO_INIT;
bool buttonPressed = false;
unsigned long lastDebounceTime = 0;
const unsigned long DEBOUNCE_DELAY = 50;  // 消抖 50ms

void setup() {
  Serial.begin(BAUDRATE);
  
  // 初始化引脚
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  pinMode(LED_PIN, OUTPUT);
  
  // 初始化舵机
  servo.attach(SERVO_PIN);
  servo.write(SERVO_INIT);
  currentAngle = SERVO_INIT;
  
  // 初始化完成信号
  digitalWrite(LED_PIN, HIGH);
  delay(200);
  digitalWrite(LED_PIN, LOW);
  delay(200);
  digitalWrite(LED_PIN, HIGH);
  delay(200);
  digitalWrite(LED_PIN, LOW);
  
  Serial.println("READY");
}

void loop() {
  // 检查按钮状态
  checkButton();
  
  // 处理串口指令
  if (Serial.available() > 0) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    processCommand(cmd);
  }
}

void checkButton() {
  int reading = digitalRead(BUTTON_PIN);
  
  // 按钮按下 (INPUT_PULLUP, 按下为 LOW)
  if (reading == LOW && !buttonPressed) {
    if ((millis() - lastDebounceTime) > DEBOUNCE_DELAY) {
      buttonPressed = true;
      lastDebounceTime = millis();
      
      // 发送按钮按下信号给 macOS
      Serial.println("BTN_PRESSED");
      
      // LED 亮起表示正在监听
      digitalWrite(LED_PIN, HIGH);
    }
  }
  // 按钮释放
  else if (reading == HIGH && buttonPressed) {
    if ((millis() - lastDebounceTime) > DEBOUNCE_DELAY) {
      buttonPressed = false;
      lastDebounceTime = millis();
      
      // LED 熄灭
      digitalWrite(LED_PIN, LOW);
    }
  }
}

void processCommand(String cmd) {
  if (cmd.length() < 3) {
    Serial.println("ERR,01");
    return;
  }
  
  // 解析格式: <action>,<servoId>,<angle>
  // 例如: "R,0,30" 或 "A,0,90"
  int firstComma = cmd.indexOf(',');
  if (firstComma == -1) {
    Serial.println("ERR,01");
    return;
  }
  
  int secondComma = cmd.indexOf(',', firstComma + 1);
  if (secondComma == -1) {
    Serial.println("ERR,01");
    return;
  }
  
  char action = cmd.charAt(0);
  int servoId = cmd.substring(firstComma + 1, secondComma).toInt();
  int angle = cmd.substring(secondComma + 1).toInt();
  
  int targetAngle = currentAngle;
  
  switch (action) {
    case CMD_REL_CW:  // R - 相对顺时针
      targetAngle = currentAngle + angle;
      break;
      
    case CMD_REL_CCW: // L - 相对逆时针
      targetAngle = currentAngle - angle;
      break;
      
    case CMD_ABS:     // A - 绝对角度
      targetAngle = angle;
      break;
      
    case CMD_HOME:    // H - 归零
      targetAngle = 0;
      break;
      
    case CMD_STATUS:  // S - 查询状态
      Serial.print("OK,");
      Serial.println(currentAngle);
      return;
      
    default:
      Serial.println("ERR,04");
      return;
  }
  
  // 限制角度范围
  targetAngle = constrain(targetAngle, SERVO_MIN, SERVO_MAX);
  
  // 执行转动
  servo.write(targetAngle);
  currentAngle = targetAngle;
  
  // 返回当前角度
  Serial.print("OK,");
  Serial.println(currentAngle);
}
