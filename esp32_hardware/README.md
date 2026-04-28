# ESP32 Hardware Test for DITMC

This folder contains a practical ESP32 test node for the byte-level DITMC logic used by the Python project. Flash the same sketch to every ESP32. At runtime, set one board as the receiver and one or more boards as senders through the Serial Monitor.

The firmware uses ESP-NOW, so the boards communicate directly over Wi-Fi radio. No router or hotspot is required.

## Files

```text
esp32_hardware/
|-- platformio.ini
`-- ditmc_node/
    `-- ditmc_node.ino
```

## What It Tests

- Generates small PCM-like byte payloads on the sender.
- Encodes repeated or silent byte runs with DITMC-style interleaving.
- Sends the encoded payload over ESP-NOW.
- Decodes the payload on the receiver.
- Verifies the decoded bytes with CRC32.
- Prints saved bytes, overhead bytes, segment count, and packet counters.

## Recommended 3-Board Setup

Use the ESP32 connected to the second laptop as the receiver. Use the two ESP32 boards connected to your laptop as senders.

1. Flash `esp32_hardware/ditmc_node/ditmc_node.ino` to all three ESP32 boards.
2. Open Serial Monitor at `115200` baud for every board.
3. On the receiver board, run:

```text
role receiver
start
mac
```

4. Copy the receiver MAC address.
5. On each sender board, run:

```text
role sender
peer AA:BB:CC:DD:EE:FF
sample mixed
interval 1000
start
```

Replace `AA:BB:CC:DD:EE:FF` with the receiver MAC. You can also use `peer broadcast` for a quick first test.

## Serial Commands

```text
mac
role sender
role receiver
peer broadcast
peer AA:BB:CC:DD:EE:FF
sample mixed
sample silence
sample voice
interval 1000
start
stop
stats
help
```

## Expected Output

Sender:

```text
TX seq=12 raw=96 encoded=55 saved=59 overhead=16 segments=4 crc=5A8C9E21
```

Receiver:

```text
RX from=24:6F:28:AA:BB:CC node=61523 seq=12 raw=96 encoded=55 saved=59(61.5%) overhead=16(16.7%) segments=4 crc=ok
```

`crc=ok` means the receiver reconstructed the original bytes from the DITMC encoded payload.

## Sample Modes

- `mixed`: repeated silence, repeated voice-like bytes, changing bytes, and marker-escaping bytes. This is the best default test.
- `silence`: mostly compressible payload, useful for checking maximum interleaving.
- `voice`: changing payload, useful as a baseline where little or no interleaving should occur.

## Build Options

### Arduino IDE

Open `esp32_hardware/ditmc_node/ditmc_node.ino`, choose an ESP32 board such as `ESP32 Dev Module`, select the correct COM port, and upload.

### PlatformIO

From this folder:

```bash
pio run
pio run --target upload
pio device monitor --baud 115200
```

If you have multiple ESP32 boards connected to one laptop, upload to a specific port:

```bash
pio run --target upload --upload-port COM5
pio run --target upload --upload-port COM6
```

## Hardware Notes

- Keep all boards on the same ESP-NOW channel. This firmware uses channel `1`.
- Put the boards within a few meters for the first test.
- If sends fail with a unicast peer MAC, try `peer broadcast` to confirm radio communication, then re-check the receiver MAC.
- ESP-NOW packets are short by design. This firmware keeps the encoded payload below the ESP-NOW packet limit.

