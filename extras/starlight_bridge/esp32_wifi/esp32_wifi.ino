// Starlight Navigator -> GhostPiOS, over Wi-Fi.
//
// For an ESP32 with a GPS on a serial port: every sentence goes out as a UDP
// broadcast on port 10110, which is where Navigator listens. On the Pi:
// Navigator > Plug in > Over Wi-Fi. Both have to be on the same network, and
// anybody else on that network can hear it too.
//
// Set the four lines below. GPS TX goes to GPS_RX.

#include <WiFi.h>
#include <WiFiUdp.h>

const char *SSID = "your network";
const char *PASS = "its password";
const int GPS_RX = 18, GPS_TX = 17;
const int GPS_BAUD = 9600;

const int PORT = 10110;
WiFiUDP udp;
char line[128];
size_t n = 0;

void setup() {
  Serial.begin(115200);
  Serial1.begin(GPS_BAUD, SERIAL_8N1, GPS_RX, GPS_TX);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(SSID, PASS);
}

void loop() {
  while (Serial1.available()) {
    char c = Serial1.read();
    if (n < sizeof(line) - 1) line[n++] = c;
    if (c == '\n') {
      line[n] = 0;
      Serial.print(line);  // down the USB cable as well
      if (WiFi.status() == WL_CONNECTED && line[0] == '$') {
        udp.beginPacket(WiFi.broadcastIP(), PORT);
        udp.write((const uint8_t *)line, n);
        udp.endPacket();
      }
      n = 0;
    }
  }
  delay(2);
}
