#include <WiFi.h>

#include <HTTPClient.h>

#include <WiFiClientSecure.h>

#include <ArduinoJson.h>

#include <driver/i2s.h>

#include "AudioFileSourceHTTPStream.h"

#include "AudioGeneratorMP3.h"

#include "AudioOutputI2S.h"

 

// ================= APNI DETAILS YAHAN BHAREIN =================

const char* ssid = "AAPKA_WIFI_NAME";

const char* password = "AAPKA_WIFI_PASSWORD";

   const char* geminiApiKey = "AAPKI_GEMINI_API_KEY";

const char* witAiToken = "AAPKA_WIT_AI_SERVER_TOKEN";

// ==============================================================

 

// Pin Definitions

#define RELAY_1 18

#define RELAY_2 19

#define STATUS_LED 2   // ESP32 ki built-in blue LED (sunne par jalegi)

 

// INMP441 Mic Pins

#define I2S_WS 25

#define I2S_SD 32

#define I2S_SCK 33

#define I2S_PORT I2S_NUM_0

 

// Voice & Recording Settings

#define SAMPLE_RATE 16000

#define RECORD_SECONDS 5      // 5 second tak aapka sawal sunega

#define SOUND_THRESHOLD 1500  // Awaz ki sensitivity (shor ho toh 2500 karein)

 

AudioGeneratorMP3 *mp3;

AudioFileSourceHTTPStream *file;

AudioOutputI2S *out;

 

void setup() {

  Serial.begin(115200);

 

  pinMode(RELAY_1, OUTPUT);

  pinMode(RELAY_2, OUTPUT);

  pinMode(STATUS_LED, OUTPUT);

 

  // Shuru mein dono Relay band (OFF) aur LED band

  digitalWrite(RELAY_1, HIGH);

  digitalWrite(RELAY_2, HIGH);

  digitalWrite(STATUS_LED, LOW);

 

  // Wi-Fi Connect

  WiFi.begin(ssid, password);

  Serial.print("Wi-Fi se jud raha hai");

  while (WiFi.status() != WL_CONNECTED) {

    delay(500);

    Serial.print(".");

  }

  Serial.println("\nConnected!");

 

  // Speaker Setup (GPIO 26)

  out = new AudioOutputI2S(0, 1);

  out->SetPinout(0, 0, 26);      

  out->SetGain(0.85); // Volume (0.1 se 1.0)

 

  setupMic();

 

  // Shuru hote hi bot welcome bolega

  speakText("Hello, main taiyar hu. Boliye kya madad karu?");

}

 

void loop() {

  // Jab speaker bol raha ho, tab mic ko sunne se rokein

  if (mp3 && mp3->isRunning()) {

    if (!mp3->loop()) {

      mp3->stop();

      delay(400);

      Serial.println("Sunne ke liye taiyar...");

    }

    return;

  }

 

  // Bina button ke awaz detect karein

  if (detectVoice()) {

    digitalWrite(STATUS_LED, HIGH); // Blue LED ON (Bot sun raha hai)

    Serial.println("Sun raha hu (5 sec)... Boliye!");

   

    String spokenText = recordAndSendToWit();

    digitalWrite(STATUS_LED, LOW);  // Blue LED OFF (Sunna band)

   

    if (spokenText.length() > 0) {

      processCommand(spokenText);

    } else {

      Serial.println("Awaz saaf nahi thi, dobara bolein.");

    }

  }

}

 

// Awaz detect karne ka function

bool detectVoice() {

  int16_t sampleBuffer[64];

  size_t bytesRead = 0;

  i2s_read(I2S_PORT, &sampleBuffer, sizeof(sampleBuffer), &bytesRead, 10);

 

  if (bytesRead > 0) {

    long sum = 0;

    int samples = bytesRead / 2;

    for (int i = 0; i < samples; i++) {

      sum += abs(sampleBuffer[i]);

    }

    if ((sum / samples) > SOUND_THRESHOLD) {

      return true;

    }

  }

  return false;

}

 

// Seedha Wit.ai par audio bhejna

String recordAndSendToWit() {

  WiFiClientSecure client;

  // TODO: pin Wit.ai root CA certificate with client.setCACert(...) instead of setInsecure().
  client.setInsecure();

 

  if (!client.connect("api.wit.ai", 443)) {

    Serial.println("Server connection fail!");

    return "";

  }

 

  int totalAudioBytes = SAMPLE_RATE * 2 * RECORD_SECONDS;

 

  client.println("POST /speech?v=20230215 HTTP/1.1");

  client.println("Host: api.wit.ai");

  client.println("Authorization: Bearer " + String(witAiToken));

  client.println("Content-Type: audio/raw;encoding=signed-integer;bits=16;rate=16000;endian=little");

  client.println("Content-Length: " + String(totalAudioBytes));

  client.println();

 

  const int chunkSize = 1024;

  int16_t sampleBuffer[chunkSize / 2];

  size_t bytesRead = 0;

  int bytesSent = 0;

 

  while (bytesSent < totalAudioBytes) {

    i2s_read(I2S_PORT, &sampleBuffer, chunkSize, &bytesRead, portMAX_DELAY);

    if (bytesRead > 0) {

      client.write((uint8_t*)sampleBuffer, bytesRead);

      bytesSent += bytesRead;

    }

  }

 

  String response = "";

  while (client.connected()) {

    String line = client.readStringUntil('\n');

    if (line == "\r") break;

  }

  while (client.available()) {

    response += client.readString();

  }

  client.stop();

 

  DynamicJsonDocument doc(2048);

  deserializeJson(doc, response);

  String text = doc["text"].as<String>();

 

  if (text == "null") return "";

  return text;

}

 

// Dimag: Light Control + Gemini AI

void processCommand(String command) {

  command.toLowerCase();

  Serial.println("Aapne kaha: " + command);

 

  // Relay 1 (Light)

  if (command.indexOf("light on") >= 0 || command.indexOf("turn on") >= 0 || command.indexOf("jalao") >= 0 || command.indexOf("chalu") >= 0) {

    digitalWrite(RELAY_1, LOW);

    speakText("Light on kar di gayi hai");

  }

  else if (command.indexOf("light off") >= 0 || command.indexOf("turn off") >= 0 || command.indexOf("band") >= 0) {

    digitalWrite(RELAY_1, HIGH);

    speakText("Light band kar di gayi hai");

  }

  // Relay 2 (Fan / Dusri Light)

  else if (command.indexOf("fan on") >= 0 || (command.indexOf("pankha") >= 0 && command.indexOf("on") >= 0)) {

    digitalWrite(RELAY_2, LOW);

    speakText("Pankha chalu kar diya hai");

  }

  else if (command.indexOf("fan off") >= 0 || (command.indexOf("pankha") >= 0 && command.indexOf("off") >= 0)) {

    digitalWrite(RELAY_2, HIGH);

    speakText("Pankha band kar diya hai");

  }

  // Baaki sabhi sawal Gemini AI ke paas jayenge

  else {

    String aiReply = askGemini(command);

    Serial.println("Bot: " + aiReply);

    speakText(aiReply);

  }

}

 

// Gemini AI se jawab lana

String askGemini(String question) {

  HTTPClient http;

  String url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key=" + String(geminiApiKey);

 

  http.begin(url);

  http.addHeader("Content-Type", "application/json");

 

  // Bot ko smart aur friendly banane ka instruction

  String payload = "{\"contents\":[{\"parts\":[{\"text\":\"You are a helpful smart home AI assistant. Answer in 1 to 2 short, clear sentences in Hinglish: " + question + "\"}]}]}";

 

  int httpResponseCode = http.POST(payload);

  String answer = "Maaf kijiye, internet slow hai.";

 

  if (httpResponseCode > 0) {

    String response = http.getString();

    DynamicJsonDocument doc(4096);

    deserializeJson(doc, response);

    answer = doc["candidates"][0]["content"]["parts"][0]["text"].as<String>();

    answer.replace("\n", " ");

    answer.replace("*", "");

    answer.replace("\"", "");

  }

  http.end();

  return answer;

}

 

// Google TTS se awaz nikalna

void speakText(String text) {

  text.replace(" ", "%20");

  String ttsUrl = "http://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl=hi&q=" + text;

 

  file = new AudioFileSourceHTTPStream(ttsUrl.c_str());

  mp3 = new AudioGeneratorMP3();

  mp3->begin(file, out);

}

 

// INMP441 Mic Setup

void setupMic() {

  const i2s_config_t i2s_config = {

    .mode = i2s_mode_t(I2S_MODE_MASTER | I2S_MODE_RX),

    .sample_rate = SAMPLE_RATE,

    .bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT,

    .channel_format = I2S_CHANNEL_FMT_ONLY_LEFT,

    .communication_format = i2s_comm_format_t(I2S_COMM_FORMAT_I2S | I2S_COMM_FORMAT_I2S_MSB),

    .intr_alloc_flags = 0,

    .dma_buf_count = 8,

    .dma_buf_len = 64,

    .use_apll = false

  };

  i2s_driver_install(I2S_PORT, &i2s_config, 0, NULL);

 

  const i2s_pin_config_t pin_config = {

    .bck_io_num = I2S_SCK,

    .ws_io_num = I2S_WS,

    .data_out_num = -1,

    .data_in_num = I2S_SD

  };

  i2s_set_pin(I2S_PORT, &pin_config);

}

