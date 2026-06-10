/*
 * ============================================================
 * Arduino Controller – Smart Parking
 * ============================================================
 * NHẬN LỆNH TỪ ESP32 QUA SERIAL (Baud 9600):
 *
 *   GATE:1\n    → Mở barrier (servo quay 90°)
 *   GATE:0\n    → Đóng barrier (servo quay 0°)
 *   LCD:<line1>|<line2>\n → Hiển thị LCD 16x2
 *               Ví dụ: "LCD:XE VAO       |51A-12345       "
 *   BEEP:<n>\n  → Còi buzzer n lần (n=0 không còi)
 *
 * PHẦN CỨNG:
 *   - Board    : Arduino Uno / Mega 2560
 *   - Servo    : Chân D9 (barrier gate)
 *   - LCD I2C  : SDA=A4, SCL=A5 (Uno) / SDA=20, SCL=21 (Mega)
 *                Địa chỉ I2C mặc định 0x27 (hoặc 0x3F)
 *   - Buzzer   : Chân D8 (active buzzer)
 *   - RX       : Chân D0 (nhận từ ESP32 TX)
 *
 * THƯ VIỆN CẦN CÀI (Arduino IDE):
 *   - Servo           (built-in)
 *   - LiquidCrystal_I2C  (Frank de Brabander hoặc johnrickman)
 *
 * SƠ ĐỒ KẾT NỐI ESP32-CAM → Arduino:
 *   ESP32 TX (GPIO1) → Arduino RX (D0)   [khi không debug USB]
 *   ESP32 GND        → Arduino GND
 *
 *   Lưu ý: Nếu ESP32 dùng 3.3V, nối qua voltage divider:
 *     ESP32 TX → R1(1kΩ) → Arduino RX
 *                       ↓
 *                     R2(2kΩ) → GND
 * ============================================================
 */

#include <Servo.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ─── CHÂN KẾT NỐI ─────────────────────────────────────────────
#define SERVO_PIN    9    // Servo motor barrier

// ─── CẤU HÌNH SERVO ───────────────────────────────────────────
#define SERVO_OPEN   90   // Góc mở barrier (độ)
#define SERVO_CLOSE  0    // Góc đóng barrier (độ)tại 

// ─── CẤU HÌNH LCD I2C ─────────────────────────────────────────
#define LCD_ADDR     0x27  // Thử 0x3F nếu LCD không hiển thị
#define LCD_COLS     16
#define LCD_ROWS     2

// ─── SERIAL ───────────────────────────────────────────────────
#define SERIAL_BAUD  9600

// ─── ĐỐI TƯỢNG ────────────────────────────────────────────────
Servo              servo;
LiquidCrystal_I2C  lcd(LCD_ADDR, LCD_COLS, LCD_ROWS);

// ─── BIẾN ─────────────────────────────────────────────────────
String  cmdBuffer   = "";
bool    gateIsOpen  = false;

// ═══════════════════════════════════════════════════════════════
// ĐIỀU KHIỂN SERVO (BARRIER)
// ═══════════════════════════════════════════════════════════════
void openGate() {
    servo.write(SERVO_OPEN);
    gateIsOpen = true;
    Serial.println("[GATE] MO BARRIER");
}

void closeGate() {
    servo.write(SERVO_CLOSE);
    gateIsOpen = false;
    Serial.println("[GATE] DONG BARRIER");
}

// ═══════════════════════════════════════════════════════════════
// HIỂN THỊ LCD 16x2
// ═══════════════════════════════════════════════════════════════
void displayLCD(const String& text) {
    /*
     * text format: "<line1>|<line2>"
     * Mỗi dòng tối đa 16 ký tự, tự động padding khoảng trắng.
     */
    int sepIdx = text.indexOf('|');

    String line1 = (sepIdx >= 0) ? text.substring(0, sepIdx) : text;
    String line2 = (sepIdx >= 0) ? text.substring(sepIdx + 1) : "";

    // Padding về đúng 16 ký tự
    while (line1.length() < LCD_COLS) line1 += ' ';
    while (line2.length() < LCD_COLS) line2 += ' ';
    line1 = line1.substring(0, LCD_COLS);
    line2 = line2.substring(0, LCD_COLS);

    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print(line1);
    lcd.setCursor(0, 1);
    lcd.print(line2);

    Serial.print("[LCD] Line1: "); Serial.println(line1);
    Serial.print("[LCD] Line2: "); Serial.println(line2);
}


// ═══════════════════════════════════════════════════════════════
// XỬ LÝ LỆNH SERIAL
// ═══════════════════════════════════════════════════════════════
void processCommand(const String& cmd) {
    Serial.print("[CMD] "); Serial.println(cmd);

    // ── GATE:0 / GATE:1 ───────────────────────────────────────
    if (cmd.startsWith("GATE:")) {
        String val = cmd.substring(5);
        val.trim();
        if (val == "1") {
            openGate();
        } else if (val == "0") {
            closeGate();
        }
    }

    // ── LCD:<line1>|<line2> ────────────────────────────────────
    else if (cmd.startsWith("LCD:")) {
        String text = cmd.substring(4);
        displayLCD(text);
    }

    // ── DATA:<plate>,<car>,<bike>  (từ server manual) ─────────
    // Backward compatible với lệnh manual từ web dashboard (qua server)
    else if (cmd.startsWith("DATA:")) {
        // Format: DATA:51A-12345,1,3
        String data = cmd.substring(5);
        int c1 = data.indexOf(',');
        int c2 = data.lastIndexOf(',');
        if (c1 > 0 && c2 > c1) {
            String plate = data.substring(0, c1);
            String cars  = data.substring(c1 + 1, c2);
            String bikes = data.substring(c2 + 1);
            String line1 = "Xe: " + plate;
            String line2 = "O:" + cars + " M:" + bikes;
            displayLCD(line1 + "|" + line2);
        }
    }

    // ── '1' / '0' (từ server manual gate) ─────────────────────
    else if (cmd == "1") {
        openGate();
    } else if (cmd == "0") {
        closeGate();
    }

    else {
        Serial.print("[CMD] Lenh khong ro: "); Serial.println(cmd);
    }
}

// ═══════════════════════════════════════════════════════════════
// SETUP
// ═══════════════════════════════════════════════════════════════
void setup() {
    // Serial debug + nhận lệnh từ ESP32
    Serial.begin(SERIAL_BAUD);
    Serial.println("=== Arduino Parking Controller ===");

    // Servo
    servo.attach(SERVO_PIN);
    closeGate();
    Serial.println("[SERVO] Khoi tao – dong barrier");

    // LCD I2C
    lcd.init();
    lcd.backlight();
    lcd.clear();

    // Màn hình khởi động
    lcd.setCursor(0, 0);
    lcd.print(" SMART PARKING  ");
    lcd.setCursor(0, 1);
    lcd.print("  Khoi dong...  ");
    Serial.println("[LCD] Khoi tao thanh cong");

    displayLCD("  BAI GIU XE   |  Cho xe vao...");
    Serial.println("[READY] San sang nhan lenh tu ESP32\n");
}

// ═══════════════════════════════════════════════════════════════
// LOOP
// ═══════════════════════════════════════════════════════════════
void loop() {
    // Đọc lệnh từ Serial (ESP32 hoặc server manual)
    while (Serial.available()) {
        char c = (char)Serial.read();
        if (c == '\n' || c == '\r') {
            cmdBuffer.trim();
            if (cmdBuffer.length() > 0) {
                processCommand(cmdBuffer);
                cmdBuffer = "";
            }
        } else {
            cmdBuffer += c;
            // Bảo vệ buffer tràn
            if (cmdBuffer.length() > 64) {
                cmdBuffer = "";
            }
        }
    }
}
