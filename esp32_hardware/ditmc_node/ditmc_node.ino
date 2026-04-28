#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <stddef.h>

#if __has_include(<esp_arduino_version.h>)
#include <esp_arduino_version.h>
#endif

namespace {

constexpr uint8_t ESPNOW_CHANNEL = 1;
constexpr uint32_t FRAME_MAGIC = 0x434D5444UL;  // "DTMC" little-endian
constexpr uint8_t FRAME_VERSION = 1;
constexpr uint8_t FRAME_TYPE_DATA = 1;
constexpr uint8_t FRAME_TYPE_STATS = 2;
constexpr uint8_t CONTROL_RUN = 0xFE;
constexpr uint8_t CONTROL_ESC = 0xFD;
constexpr size_t MAX_ORIGINAL_BYTES = 96;
constexpr size_t MAX_ENCODED_BYTES = 180;
constexpr size_t REPETITION_THRESHOLD = 4;
constexpr uint8_t BATTERY_CODE_BYTES = 2;

const uint8_t BROADCAST_MAC[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};

struct __attribute__((packed)) DitmcFrame {
  uint32_t magic;
  uint8_t version;
  uint8_t type;
  uint16_t nodeId;
  uint32_t sequence;
  uint16_t originalLen;
  uint16_t encodedLen;
  uint16_t interleavedBytes;
  uint16_t overheadBytes;
  uint16_t segments;
  uint32_t originalCrc;
  uint8_t payload[MAX_ENCODED_BYTES];
};

struct DitmcStats {
  uint16_t originalLen = 0;
  uint16_t encodedLen = 0;
  uint16_t interleavedBytes = 0;
  uint16_t overheadBytes = 0;
  uint16_t segments = 0;
};

enum class Role {
  Receiver,
  Sender,
};

Role role = Role::Receiver;
bool running = false;
uint32_t sendIntervalMs = 1000;
uint32_t lastSendMs = 0;
uint32_t sequenceNumber = 0;
uint16_t nodeId = 0;
String sampleMode = "mixed";
uint8_t peerMac[6];

uint32_t sentFrames = 0;
uint32_t sendFailures = 0;
uint32_t receivedFrames = 0;
uint32_t crcFailures = 0;
uint32_t decodeFailures = 0;
uint32_t lastSendStatus = 0;

String macToString(const uint8_t *mac) {
  char buffer[18];
  snprintf(
      buffer,
      sizeof(buffer),
      "%02X:%02X:%02X:%02X:%02X:%02X",
      mac[0],
      mac[1],
      mac[2],
      mac[3],
      mac[4],
      mac[5]);
  return String(buffer);
}

bool parseMac(const String &text, uint8_t out[6]) {
  int values[6];
  if (sscanf(text.c_str(), "%x:%x:%x:%x:%x:%x", &values[0], &values[1], &values[2], &values[3], &values[4], &values[5]) != 6) {
    return false;
  }

  for (size_t index = 0; index < 6; ++index) {
    if (values[index] < 0 || values[index] > 255) {
      return false;
    }
    out[index] = static_cast<uint8_t>(values[index]);
  }
  return true;
}

uint32_t crc32(const uint8_t *data, size_t length) {
  uint32_t crc = 0xffffffffUL;
  for (size_t i = 0; i < length; ++i) {
    crc ^= data[i];
    for (uint8_t bit = 0; bit < 8; ++bit) {
      crc = (crc >> 1) ^ (0xedb88320UL & (0UL - (crc & 1UL)));
    }
  }
  return ~crc;
}

bool isSilenceByte(uint8_t value) {
  return value == 0;
}

bool appendEncodedByte(uint8_t value, uint8_t *encoded, size_t &encodedLen) {
  if (value == CONTROL_RUN || value == CONTROL_ESC) {
    if (encodedLen + 2 > MAX_ENCODED_BYTES) {
      return false;
    }
    encoded[encodedLen++] = CONTROL_ESC;
    encoded[encodedLen++] = value ^ 0x20;
    return true;
  }

  if (encodedLen + 1 > MAX_ENCODED_BYTES) {
    return false;
  }
  encoded[encodedLen++] = value;
  return true;
}

bool encodeDitmc(const uint8_t *original, size_t originalLen, uint8_t *encoded, size_t &encodedLen, DitmcStats &stats) {
  encodedLen = 0;
  stats = DitmcStats{};
  stats.originalLen = static_cast<uint16_t>(originalLen);

  size_t index = 0;
  while (index < originalLen) {
    const uint8_t value = original[index];
    size_t runLen = 1;
    while (index + runLen < originalLen && original[index + runLen] == value) {
      ++runLen;
    }

    const bool interleavable = runLen >= REPETITION_THRESHOLD || (isSilenceByte(value) && runLen >= REPETITION_THRESHOLD);
    if (interleavable) {
      if (!appendEncodedByte(value, encoded, encodedLen)) {
        return false;
      }
      const uint16_t suppressed = static_cast<uint16_t>(runLen - 1);
      if (encodedLen + 4 > MAX_ENCODED_BYTES) {
        return false;
      }
      encoded[encodedLen++] = CONTROL_RUN;
      encoded[encodedLen++] = value;
      encoded[encodedLen++] = static_cast<uint8_t>(suppressed & 0xff);
      encoded[encodedLen++] = static_cast<uint8_t>((suppressed >> 8) & 0xff);
      stats.interleavedBytes += suppressed;
      stats.overheadBytes += 2 * BATTERY_CODE_BYTES;
      stats.segments += 1;
    } else {
      for (size_t offset = 0; offset < runLen; ++offset) {
        if (!appendEncodedByte(value, encoded, encodedLen)) {
          return false;
        }
      }
    }
    index += runLen;
  }

  stats.encodedLen = static_cast<uint16_t>(encodedLen);
  return true;
}

bool decodeDitmc(const uint8_t *encoded, size_t encodedLen, uint8_t *decoded, size_t &decodedLen, size_t maxDecodedLen) {
  decodedLen = 0;
  size_t index = 0;
  while (index < encodedLen) {
    const uint8_t token = encoded[index++];

    if (token == CONTROL_ESC) {
      if (index >= encodedLen || decodedLen >= maxDecodedLen) {
        return false;
      }
      decoded[decodedLen++] = encoded[index++] ^ 0x20;
      continue;
    }

    if (token == CONTROL_RUN) {
      if (index + 3 > encodedLen) {
        return false;
      }
      const uint8_t value = encoded[index++];
      const uint16_t suppressed = static_cast<uint16_t>(encoded[index]) | (static_cast<uint16_t>(encoded[index + 1]) << 8);
      index += 2;
      if (decodedLen + suppressed > maxDecodedLen) {
        return false;
      }
      for (uint16_t count = 0; count < suppressed; ++count) {
        decoded[decodedLen++] = value;
      }
      continue;
    }

    if (decodedLen >= maxDecodedLen) {
      return false;
    }
    decoded[decodedLen++] = token;
  }
  return true;
}

void makeSamplePayload(uint8_t *buffer, size_t &length) {
  length = MAX_ORIGINAL_BYTES;
  if (sampleMode == "silence") {
    memset(buffer, 0, length);
    return;
  }

  if (sampleMode == "voice") {
    for (size_t index = 0; index < length; ++index) {
      buffer[index] = static_cast<uint8_t>(31 + ((index * 17 + sequenceNumber) % 180));
    }
    return;
  }

  size_t index = 0;
  while (index < length) {
    const size_t block = (index / 16) % 4;
    uint8_t value = 0;
    size_t run = 0;
    if (block == 0) {
      value = 0;
      run = 16;
    } else if (block == 1) {
      value = static_cast<uint8_t>(80 + (sequenceNumber % 20));
      run = 12;
    } else if (block == 2) {
      for (size_t j = 0; j < 16 && index < length; ++j) {
        buffer[index++] = static_cast<uint8_t>(30 + ((j * 23 + sequenceNumber) % 160));
      }
      continue;
    } else {
      value = 0xFE;
      run = 8;
    }

    while (run-- > 0 && index < length) {
      buffer[index++] = value;
    }
  }
}

void printHelp() {
  Serial.println();
  Serial.println("DITMC ESP32 hardware test commands:");
  Serial.println("  mac                  show this board MAC");
  Serial.println("  role sender          send DITMC frames");
  Serial.println("  role receiver        listen and verify frames");
  Serial.println("  peer broadcast       send to all nearby ESP32 receivers");
  Serial.println("  peer AA:BB:CC:DD:EE:FF");
  Serial.println("  sample mixed|silence|voice");
  Serial.println("  interval 1000        sender interval in ms");
  Serial.println("  start                start sending or receiving");
  Serial.println("  stop                 stop sending");
  Serial.println("  stats                print counters");
  Serial.println("  help");
  Serial.println();
}

void printStats() {
  Serial.printf(
      "role=%s running=%s sent=%lu send_failures=%lu last_send_status=%lu received=%lu crc_failures=%lu decode_failures=%lu interval_ms=%lu peer=%s sample=%s\n",
      role == Role::Sender ? "sender" : "receiver",
      running ? "yes" : "no",
      sentFrames,
      sendFailures,
      lastSendStatus,
      receivedFrames,
      crcFailures,
      decodeFailures,
      sendIntervalMs,
      macToString(peerMac).c_str(),
      sampleMode.c_str());
}

void ensurePeer(const uint8_t mac[6]) {
  if (esp_now_is_peer_exist(mac)) {
    return;
  }

  esp_now_peer_info_t peerInfo = {};
  memcpy(peerInfo.peer_addr, mac, 6);
  peerInfo.channel = ESPNOW_CHANNEL;
  peerInfo.encrypt = false;
  const esp_err_t result = esp_now_add_peer(&peerInfo);
  if (result != ESP_OK) {
    Serial.printf("Failed to add peer %s: %d\n", macToString(mac).c_str(), result);
  }
}

void sendDitmcFrame() {
  uint8_t original[MAX_ORIGINAL_BYTES];
  uint8_t encoded[MAX_ENCODED_BYTES];
  size_t originalLen = 0;
  size_t encodedLen = 0;
  DitmcStats stats;

  makeSamplePayload(original, originalLen);
  if (!encodeDitmc(original, originalLen, encoded, encodedLen, stats)) {
    Serial.println("Encode failed: payload too large");
    return;
  }

  DitmcFrame frame = {};
  frame.magic = FRAME_MAGIC;
  frame.version = FRAME_VERSION;
  frame.type = FRAME_TYPE_DATA;
  frame.nodeId = nodeId;
  frame.sequence = sequenceNumber++;
  frame.originalLen = stats.originalLen;
  frame.encodedLen = stats.encodedLen;
  frame.interleavedBytes = stats.interleavedBytes;
  frame.overheadBytes = stats.overheadBytes;
  frame.segments = stats.segments;
  frame.originalCrc = crc32(original, originalLen);
  memcpy(frame.payload, encoded, encodedLen);

  const size_t frameLen = offsetof(DitmcFrame, payload) + encodedLen;
  ensurePeer(peerMac);
  const esp_err_t result = esp_now_send(peerMac, reinterpret_cast<uint8_t *>(&frame), frameLen);
  if (result == ESP_OK) {
    sentFrames++;
    Serial.printf(
        "TX seq=%lu raw=%u encoded=%u saved=%u overhead=%u segments=%u crc=%08lX\n",
        frame.sequence,
        frame.originalLen,
        frame.encodedLen,
        frame.interleavedBytes,
        frame.overheadBytes,
        frame.segments,
        frame.originalCrc);
  } else {
    sendFailures++;
    Serial.printf("TX failed: %d\n", result);
  }
}

void handleReceivedFrame(const uint8_t *mac, const uint8_t *data, int len) {
  if (!running || len < static_cast<int>(offsetof(DitmcFrame, payload))) {
    return;
  }

  DitmcFrame frame = {};
  const size_t copyLen = static_cast<size_t>(len) < sizeof(frame) ? static_cast<size_t>(len) : sizeof(frame);
  memcpy(&frame, data, copyLen);

  if (frame.magic != FRAME_MAGIC || frame.version != FRAME_VERSION || frame.encodedLen > MAX_ENCODED_BYTES) {
    return;
  }

  if (len != static_cast<int>(offsetof(DitmcFrame, payload) + frame.encodedLen)) {
    decodeFailures++;
    Serial.println("RX malformed frame length");
    return;
  }

  uint8_t decoded[MAX_ORIGINAL_BYTES];
  size_t decodedLen = 0;
  if (!decodeDitmc(frame.payload, frame.encodedLen, decoded, decodedLen, sizeof(decoded)) || decodedLen != frame.originalLen) {
    decodeFailures++;
    Serial.printf("RX decode failed from=%s seq=%lu\n", macToString(mac).c_str(), frame.sequence);
    return;
  }

  const uint32_t crc = crc32(decoded, decodedLen);
  const bool crcOk = crc == frame.originalCrc;
  receivedFrames++;
  if (!crcOk) {
    crcFailures++;
  }

  const float savedPercent = frame.originalLen == 0 ? 0.0f : (100.0f * frame.interleavedBytes / frame.originalLen);
  const float overheadPercent = frame.originalLen == 0 ? 0.0f : (100.0f * frame.overheadBytes / frame.originalLen);
  Serial.printf(
      "RX from=%s node=%u seq=%lu raw=%u encoded=%u saved=%u(%.1f%%) overhead=%u(%.1f%%) segments=%u crc=%s\n",
      macToString(mac).c_str(),
      frame.nodeId,
      frame.sequence,
      frame.originalLen,
      frame.encodedLen,
      frame.interleavedBytes,
      savedPercent,
      frame.overheadBytes,
      overheadPercent,
      frame.segments,
      crcOk ? "ok" : "FAIL");
}

void onDataSent(const uint8_t *mac, esp_now_send_status_t status) {
  lastSendStatus = static_cast<uint32_t>(status);
  if (status != ESP_NOW_SEND_SUCCESS) {
    sendFailures++;
  }
}

#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
void onDataRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  handleReceivedFrame(info->src_addr, data, len);
}
#else
void onDataRecv(const uint8_t *mac, const uint8_t *data, int len) {
  handleReceivedFrame(mac, data, len);
}
#endif

void handleCommand(String command) {
  command.trim();
  if (command.length() == 0) {
    return;
  }

  const int firstSpace = command.indexOf(' ');
  const String name = firstSpace < 0 ? command : command.substring(0, firstSpace);
  String value = firstSpace < 0 ? "" : command.substring(firstSpace + 1);
  value.trim();

  if (name == "mac") {
    Serial.printf("MAC: %s\n", WiFi.macAddress().c_str());
  } else if (name == "role") {
    if (value == "sender") {
      role = Role::Sender;
      Serial.println("Role set to sender");
    } else if (value == "receiver") {
      role = Role::Receiver;
      Serial.println("Role set to receiver");
    } else {
      Serial.println("Use: role sender|receiver");
    }
  } else if (name == "peer") {
    if (value == "broadcast") {
      memcpy(peerMac, BROADCAST_MAC, 6);
      Serial.println("Peer set to broadcast");
    } else if (parseMac(value, peerMac)) {
      Serial.printf("Peer set to %s\n", macToString(peerMac).c_str());
    } else {
      Serial.println("Use: peer broadcast OR peer AA:BB:CC:DD:EE:FF");
    }
  } else if (name == "sample") {
    if (value == "mixed" || value == "silence" || value == "voice") {
      sampleMode = value;
      Serial.printf("Sample mode set to %s\n", sampleMode.c_str());
    } else {
      Serial.println("Use: sample mixed|silence|voice");
    }
  } else if (name == "interval") {
    const uint32_t parsed = value.toInt();
    if (parsed >= 100) {
      sendIntervalMs = parsed;
      Serial.printf("Interval set to %lu ms\n", sendIntervalMs);
    } else {
      Serial.println("Interval must be at least 100 ms");
    }
  } else if (name == "start") {
    running = true;
    Serial.println(role == Role::Sender ? "Sender started" : "Receiver listening");
  } else if (name == "stop") {
    running = false;
    Serial.println("Stopped");
  } else if (name == "stats") {
    printStats();
  } else if (name == "help") {
    printHelp();
  } else {
    Serial.println("Unknown command. Type: help");
  }
}

void setupEspNow() {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);

  if (esp_now_init() != ESP_OK) {
    Serial.println("ESP-NOW init failed. Restarting...");
    delay(1000);
    ESP.restart();
  }

  esp_now_register_send_cb(onDataSent);
  esp_now_register_recv_cb(onDataRecv);
  memcpy(peerMac, BROADCAST_MAC, 6);
  ensurePeer(peerMac);
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(400);
  setupEspNow();

  const uint64_t chipId = ESP.getEfuseMac();
  nodeId = static_cast<uint16_t>(chipId & 0xffff);

  Serial.println();
  Serial.println("DITMC ESP32 hardware test node ready");
  Serial.printf("MAC: %s\n", WiFi.macAddress().c_str());
  Serial.printf("Node ID: %u\n", nodeId);
  printHelp();
}

void loop() {
  while (Serial.available() > 0) {
    const String command = Serial.readStringUntil('\n');
    handleCommand(command);
  }

  if (running && role == Role::Sender) {
    const uint32_t now = millis();
    if (now - lastSendMs >= sendIntervalMs) {
      lastSendMs = now;
      sendDitmcFrame();
    }
  }
}
