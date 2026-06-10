/*
 * ============================================================
 * ESP32-CAM – Smart Parking Client
 * ============================================================
 * FLOW:
 *   1. Chụp ảnh từ camera (OV2640)
 *   2. POST ảnh lên FastAPI server: POST /api/scan
 *   3. Đọc JSON response từ server
 *   4. Gửi lệnh Serial cho Arduino:
 *        GATE:1\n   → mở barrier (servo)
 *        GATE:0\n   → đóng barrier
 *        LCD:<line1>|<line2>\n  → hiển thị LCD 16x2
 *        BEEP:<n>\n → còi n lần
 *
 * PHẦN CỨNG:
 *   - Board  : AI Thinker ESP32-CAM (OV2640)
 *   - Camera : OV2640 (PWDN_GPIO_NUM=32, RESET_GPIO_NUM=-1)
 *   - Serial : TX=GPIO1→Arduino RX (baud 9600)
 *              RX=GPIO3 (không dùng)
 *   - LED    : GPIO4 (flash, tắt khi chụp xong)
 *
 * THƯ VIỆN CẦN CÀI (Arduino IDE / PlatformIO):
 *   - esp32 board package (Espressif)
 *   - ArduinoJson (Benoit Blanchon) >= 6.x
 *
 * CÀI ĐẶT:
 *   - Vào Arduino IDE → File → Preferences → Board Manager URL:
 *     https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json
 *   - Board: "AI Thinker ESP32-CAM"
 *   - Partition Scheme: "Huge APP (3MB No OTA)"
 * ============================================================
 */

#include "esp_camera.h"
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <WebServer.h>          // MJPEG stream server
#include "esp_http_server.h"

// ─── CẤU HÌNH WiFi ────────────────────────────────────────────
#define WIFI_SSID     "khoinguyen"   // ← sua thanh ten WiFi cua ban
#define WIFI_PASSWORD "06092108"        // ← sua thanh mat khau WiFi

// ─── CẤU HÌNH SERVER ──────────────────────────────────────────
// IP laptop chay FastAPI (lay tu ipconfig → IPv4 Address)
#define SERVER_IP     "172.20.10.2"   // ← IP laptop của bạn trong mạng WiFi nhà
#define SERVER_PORT   8000
#define SCAN_URL      "http://" SERVER_IP ":" STR(SERVER_PORT) "/api/scan?vehicle_type=motorbike"
#define STR_HELPER(x) #x
#define STR(x)        STR_HELPER(x)

// ─── KHOẢNG THỜI GIAN CHỤP ẢNH ────────────────────────────────
#define SCAN_INTERVAL_MS   10000  // Chụp mỗi 10 giây (tăng để giảm nhiệt)
#define GATE_OPEN_DELAY_MS  5000  // Đóng barrier sau 5 giây
#define SCAN_COOLDOWN_MS   10000  // Không quét lại trong 10s sau scan thành công

// ─── SERIAL TỚI ARDUINO ───────────────────────────────────────
// ESP32-CAM dùng Serial2 (TX=GPIO12, RX=GPIO13) hoặc Serial (TX=GPIO1)
// Nếu dùng Serial mặc định (TX=GPIO1): dùng Serial
// Nếu dùng Serial2: uncomment dòng Serial2 bên dưới
#define ARD_SERIAL      Serial   // gửi lệnh đến Arduino
#define ARD_BAUD        9600

// ─── CHÂN CAMERA AI THINKER ESP32-CAM ─────────────────────────
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22
#define LED_GPIO_NUM       4   // Flash LED

// ─── BIẾN TRẠNG THÁI ─────────────────────────────────────────────
unsigned long lastScanMs      = 0;
unsigned long gateOpenedAt    = 0;
unsigned long lastSuccessMs   = 0;   // thời điểm scan thành công gần nhất
bool          gateIsOpen      = false;
bool          wifiConnected   = false;
volatile bool scanningNow     = false;  // flag: đang chụp ảnh scan, stream nhường camera

// MJPEG stream server chạy trên port 81
WebServer streamServer(81);

// ═══════════════════════════════════════════════════════════════
// KHỞI TẠO CAMERA
// ═══════════════════════════════════════════════════════════════
bool initCamera() {
    camera_config_t config;
    config.ledc_channel = LEDC_CHANNEL_0;
    config.ledc_timer   = LEDC_TIMER_0;
    config.pin_d0       = Y2_GPIO_NUM;
    config.pin_d1       = Y3_GPIO_NUM;
    config.pin_d2       = Y4_GPIO_NUM;
    config.pin_d3       = Y5_GPIO_NUM;
    config.pin_d4       = Y6_GPIO_NUM;
    config.pin_d5       = Y7_GPIO_NUM;
    config.pin_d6       = Y8_GPIO_NUM;
    config.pin_d7       = Y9_GPIO_NUM;
    config.pin_xclk     = XCLK_GPIO_NUM;
    config.pin_pclk     = PCLK_GPIO_NUM;
    config.pin_vsync    = VSYNC_GPIO_NUM;
    config.pin_href     = HREF_GPIO_NUM;
    config.pin_sscb_sda = SIOD_GPIO_NUM;
    config.pin_sscb_scl = SIOC_GPIO_NUM;
    config.pin_pwdn     = PWDN_GPIO_NUM;
    config.pin_reset    = RESET_GPIO_NUM;
    config.xclk_freq_hz = 10000000;  // 10MHz thay vì 20MHz – giảm nhiệt CPU
    config.pixel_format = PIXFORMAT_JPEG;

    // Chất lượng ảnh: dùng PSRAM nếu có
    // fb_count=1 để tránh FB-OVF khi scan + stream cùng lúc
    if (psramFound()) {
        config.frame_size     = FRAMESIZE_VGA;   // 640x480 – đủ để OCR đọc biển số
        config.jpeg_quality   = 15;              // 10-15: cân bằng chất lượng/dung lượng
        config.fb_count       = 1;               // 1 buffer duy nhất, tránh FB-OVF
        config.fb_location    = CAMERA_FB_IN_PSRAM;
    } else {
        config.frame_size     = FRAMESIZE_QVGA;  // 320x240
        config.jpeg_quality   = 15;
        config.fb_count       = 1;
    }

    esp_err_t err = esp_camera_init(&config);
    if (err != ESP_OK) {
        Serial.printf("[CAM] Lỗi khởi tạo camera: 0x%x\n", err);
        return false;
    }

    // Tối ưu cảm biến cho bãi xe (ánh sáng nhân tạo)
    sensor_t *s = esp_camera_sensor_get();
    s->set_brightness(s, 1);         // Tăng độ sáng (0=bình thường, 2=max)
    s->set_contrast(s, 0);
    s->set_saturation(s, 0);
    s->set_special_effect(s, 0);   // No effect
    s->set_whitebal(s, 1);         // AWB on
    s->set_awb_gain(s, 1);
    s->set_wb_mode(s, 0);          // Auto WB
    s->set_exposure_ctrl(s, 1);    // AEC on
    s->set_aec2(s, 1);             // AEC DSP on – cải thiện sáng tối
    s->set_ae_level(s, 1);         // Tăng mức phơi sáng
    s->set_gain_ctrl(s, 1);        // AGC on
    s->set_agc_gain(s, 8);         // Tăng gain (0-30)
    s->set_gainceiling(s, (gainceiling_t)4);  // Tăng gain ceiling
    s->set_bpc(s, 0);
    s->set_wpc(s, 1);
    s->set_raw_gma(s, 1);
    s->set_lenc(s, 1);
    // ── Chiều ảnh camera ──────────────────────────────────────
    // hmirror = 1  → lật ngang: sửa số bị đọc ngược trái-phải (ký tự mirror)
    // hmirror = 0  → giữ nguyên chiều ngang
    s->set_hmirror(s, 1);

    // vflip = 1    → lật dọc: dùng khi cam lắp ngược (lộn đầu xuống)
    // vflip = 0    → giữ nguyên chiều dọc (cam lắp bình thường)
    s->set_vflip(s, 0);
    s->set_dcw(s, 1);
    s->set_colorbar(s, 0);

    Serial.println("[CAM] Camera khởi tạo thành công");
    return true;
}

// ═══════════════════════════════════════════════════════════════
// KẾT NỐI WiFi
// ═══════════════════════════════════════════════════════════════
void connectWiFi() {
    Serial.printf("[WiFi] Đang kết nối %s ...\n", WIFI_SSID);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    WiFi.setSleep(false);

    int retry = 0;
    while (WiFi.status() != WL_CONNECTED && retry < 30) {
        delay(500);
        Serial.print(".");
        retry++;
    }

    if (WiFi.status() == WL_CONNECTED) {
        wifiConnected = true;
        Serial.printf("\n[WiFi] Kết nối thành công! IP: %s\n",
                      WiFi.localIP().toString().c_str());
        ARD_SERIAL.println("LCD:ESP32 READY  |WiFi Connected  ");
    } else {
        Serial.println("\n[WiFi] Kết nối thất bại!");
        ARD_SERIAL.println("LCD:ESP32 READY  |No WiFi!        ");
    }
}

// ═══════════════════════════════════════════════════════════════
// GỬI LỆNH CHO ARDUINO QUA SERIAL
// ═══════════════════════════════════════════════════════════════
void sendToArduino(const char* cmd) {
    ARD_SERIAL.println(cmd);
    Serial.printf("[→Arduino] %s\n", cmd);
}

void sendGate(bool open) {
    if (open) {
        sendToArduino("GATE:1");
    } else {
        sendToArduino("GATE:0");
    }
}

void sendLCD(const String& display) {
    String cmd = "LCD:" + display;
    sendToArduino(cmd.c_str());
}

// ═══════════════════════════════════════════════════════════════
// TỰ ĐỘNG ĐÓNG BARRIER SAU THỜI GIAN QUY ĐỊNH
// ═══════════════════════════════════════════════════════════════
void checkAutoCloseGate() {
    if (gateIsOpen && (millis() - gateOpenedAt >= GATE_OPEN_DELAY_MS)) {
        Serial.println("[GATE] Tự đóng barrier sau " + String(GATE_OPEN_DELAY_MS / 1000) + "s");
        sendGate(false);
        gateIsOpen = false;
        // Reset LCD về trạng thái chờ
        sendLCD("  BAI GIU XE   |  Cho xe vao.. ");
    }
}

// ═══════════════════════════════════════════════════════════════
// CHỤP ẢNH VÀ GỬI LÊN SERVER
// ═══════════════════════════════════════════════════════════════
void captureAndScan() {
    // Bật flash ngắn khi chụp (60ms – đủ sáng, ít nóng hơn 100ms)
    digitalWrite(LED_GPIO_NUM, HIGH);
    delay(60);

    // Chụp ảnh
    camera_fb_t* fb = esp_camera_fb_get();
    digitalWrite(LED_GPIO_NUM, LOW);

    if (!fb) {
        Serial.println("[CAM] Lỗi chụp ảnh!");
        return;
    }

    Serial.printf("[CAM] Chụp ảnh OK: %zu bytes\n", fb->len);

    // Kiểm tra WiFi
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[WiFi] Mất kết nối, đang kết nối lại...");
        connectWiFi();
        esp_camera_fb_return(fb);
        return;
    }

    // ─── POST ảnh lên server ──────────────────────────────────
    HTTPClient http;
    http.begin(SCAN_URL);
    http.setTimeout(15000);   // 15s timeout (AI xử lý có thể lâu)

    // Tạo multipart/form-data body thủ công
    String boundary = "----ESP32Boundary";
    String header   = "--" + boundary + "\r\n"
                      "Content-Disposition: form-data; name=\"file\"; filename=\"plate.jpg\"\r\n"
                      "Content-Type: image/jpeg\r\n\r\n";
    String footer   = "\r\n--" + boundary + "--\r\n";

    // Tính kích thước body
    int bodyLen = header.length() + fb->len + footer.length();

    // Header HTTP
    http.addHeader("Content-Type", "multipart/form-data; boundary=" + boundary);
    http.addHeader("Content-Length", String(bodyLen));

    // Gộp body (header + jpeg + footer) vào buffer
    uint8_t* body = (uint8_t*)malloc(bodyLen);
    if (!body) {
        Serial.println("[HTTP] Không đủ RAM!");
        esp_camera_fb_return(fb);
        http.end();
        return;
    }

    int pos = 0;
    memcpy(body + pos, header.c_str(), header.length()); pos += header.length();
    memcpy(body + pos, fb->buf, fb->len);                pos += fb->len;
    memcpy(body + pos, footer.c_str(), footer.length()); pos += footer.length();

    esp_camera_fb_return(fb);   // Trả frame buffer sớm nhất có thể

    Serial.println("[HTTP] Đang gửi ảnh lên server...");
    int httpCode = http.POST(body, bodyLen);
    free(body);

    // ─── Xử lý response ───────────────────────────────────────
    if (httpCode == 200) {
        String payload = http.getString();
        Serial.printf("[HTTP] Response (%d): %s\n", httpCode, payload.c_str());

        // Parse JSON
        StaticJsonDocument<512> doc;
        DeserializationError err = deserializeJson(doc, payload);

        if (err) {
            Serial.printf("[JSON] Parse lỗi: %s\n", err.c_str());
        } else {
            // Đọc các fields từ server
            bool        success = doc["success"] | false;
            const char* action  = doc["action"]  | "not_found";
            const char* plate   = doc["plate"]   | "";
            const char* display = doc["display"] | "KHONG NHAN DIEN|               ";
            const char* gateCmd = doc["gate"]    | "closed";

            Serial.printf("[RESULT] success=%d action=%s plate=%s gate=%s\n",
                          success, action, plate, gateCmd);

            // ── Gửi lệnh cho Arduino ──────────────────────────
            // 1. Hiển thị LCD
            sendLCD(String(display));

            // 2. Điều khiển barrier
            bool openGate = (strcmp(gateCmd, "open") == 0);
            sendGate(openGate);

            if (openGate) {
                gateIsOpen    = true;
                gateOpenedAt  = millis();
                lastSuccessMs = millis();   // bắt đầu cooldown
            } else if (success) {
                // scan thành công nhưng không mở cổng (full / not_found)
                lastSuccessMs = millis();
            }
        }
    } else {
        Serial.printf("[HTTP] Lỗi: %d\n", httpCode);
        // Thông báo lỗi kết nối lên LCD
        sendLCD("LOI KET NOI     |Server error    ");
    }

    http.end();
}

// ═══════════════════════════════════════════════════════════════
// MJPEG STREAM SERVER (port 81)
// ═══════════════════════════════════════════════════════════════
void handleStream() {
    WiFiClient client = streamServer.client();
    String response = "HTTP/1.1 200 OK\r\n";
    response += "Content-Type: multipart/x-mixed-replace; boundary=frame\r\n\r\n";
    streamServer.sendContent(response);

    while (client.connected()) {
        // Nhường camera khi đang scan – tránh tranh chấp
        if (scanningNow) { delay(100); continue; }

        camera_fb_t* fb = esp_camera_fb_get();
        if (!fb) { delay(50); continue; }

        String header = "--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ";
        header += String(fb->len);
        header += "\r\n\r\n";
        streamServer.sendContent(header);
        client.write(fb->buf, fb->len);
        streamServer.sendContent("\r\n");
        esp_camera_fb_return(fb);
        delay(200);   // ~5 fps
    }
}

// ═══════════════════════════════════════════════════════════════
// FREERTOS TASK – TỰ ĐỘNG SCAN ĐỘC LẬP VỚI STREAM
// Chạy trên Core 0 – loop() (stream) chạy trên Core 1
// ═══════════════════════════════════════════════════════════════
void taskAutoScan(void* param) {
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(500));  // Kiểm tra mỗi 500ms

        if (!wifiConnected) continue;

        unsigned long now            = millis();
        unsigned long sinceLastScan  = now - lastScanMs;
        unsigned long sinceSuccess   = now - lastSuccessMs;
        bool inCooldown = (lastSuccessMs > 0) && (sinceSuccess < SCAN_COOLDOWN_MS);

        if (!inCooldown && sinceLastScan >= SCAN_INTERVAL_MS) {
            lastScanMs    = now;
            scanningNow   = true;   // Báo stream nhường camera
            vTaskDelay(pdMS_TO_TICKS(150));  // Đợi stream trả frame hiện tại
            captureAndScan();
            scanningNow   = false;  // Trả camera cho stream
        }

        checkAutoCloseGate();
    }
}


// ═══════════════════════════════════════════════════════════════
// ĐĂNG KÝ IP VỚI SERVER
// ═══════════════════════════════════════════════════════════════
void registerWithServer() {
    String myIP = WiFi.localIP().toString();
    String url  = "http://" + String(SERVER_IP) + ":" + String(SERVER_PORT) + "/api/esp32/register";
    String body = "{\"ip\":\"" + myIP + "\"}";

    HTTPClient http;
    http.begin(url);
    http.addHeader("Content-Type", "application/json");
    int code = http.POST(body);
    Serial.printf("[ESP32] Register IP %s → server: HTTP %d\n", myIP.c_str(), code);
    http.end();
}

// ═══════════════════════════════════════════════════════════════
// SETUP
// ═══════════════════════════════════════════════════════════════
void setup() {
    Serial.begin(115200);
    Serial.println("\n\n=== Smart Parking ESP32-CAM ===");

    pinMode(LED_GPIO_NUM, OUTPUT);
    digitalWrite(LED_GPIO_NUM, LOW);

    if (!initCamera()) {
        Serial.println("[ERROR] Không thể khởi tạo camera! Dừng.");
        while (true) { delay(1000); }
    }

    connectWiFi();

    if (wifiConnected) {
        registerWithServer();

        streamServer.on("/stream", HTTP_GET, handleStream);
        streamServer.begin();
        Serial.printf("[STREAM] MJPEG stream tại http://%s:81/stream\n",
                      WiFi.localIP().toString().c_str());

        // Khởi động task scan tự động trên Core 0 (stream/loop chạy Core 1)
        xTaskCreatePinnedToCore(
            taskAutoScan,   // hàm task
            "AutoScan",     // tên
            8192,           // stack size (bytes)
            NULL,           // tham số
            1,              // ưu tiên (1=bình thường)
            NULL,           // handle
            0               // Core 0
        );
        Serial.println("[TASK] Auto-scan task được khởi động trên Core 0");
    }

    sendLCD("  SMART PARKING |   Dang cho...  ");
    Serial.println("[READY] Hệ thống sẵn sàng!\n");
}

// ═══════════════════════════════════════════════════════════════
// LOOP – chỉ xử lý stream server (scan đã tách riêng task)
// ═══════════════════════════════════════════════════════════════
void loop() {
    // Chỉ xử lý request tới MJPEG stream server
    // Scan được chạy ở taskAutoScan (Core 0) – song song hoàn toàn
    streamServer.handleClient();
    delay(5);
}

