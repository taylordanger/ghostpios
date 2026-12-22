# Starlight Navigator -> GhostPiOS, over the USB cable.
#
# CircuitPython, for the SparkFun Thing Plus RP2040 (or any board with a serial
# port). It passes on everything the GPS says, and adds one sentence of its own
# for the DHT11, so the Pi gets the map and the humidity down the same cable.
#
#   GT-U7 TX  -> the board's RX pin        GT-U7 VCC -> 3V3, GND -> GND
#   DHT11 data -> DHT_PIN below, plus 3V3 and GND
#
# Copy this to CIRCUITPY as code.py (keep your own code.py somewhere first!),
# and adafruit_dht.mpy into CIRCUITPY/lib if there's a DHT11. Then on the Pi:
# Navigator > Plug in > pick the board.
#
# To keep your own program and add this to it: call relay() often in your loop.

import time

import board
import busio
import usb_cdc

DHT_PIN = None                  # board.D5, say, or None without a DHT11
GPS_BAUD = 9600

gps = busio.UART(board.TX, board.RX, baudrate=GPS_BAUD, timeout=0, receiver_buffer_size=1024)
dht = None
if DHT_PIN is not None:
    import adafruit_dht
    dht = adafruit_dht.DHT11(DHT_PIN)
next_air = 0.0


def sentence(body):
    total = 0
    for ch in body:
        total ^= ord(ch)
    return "$%s*%02X\r\n" % (body, total)


def relay():
    global next_air
    data = gps.read(256)
    if data:
        usb_cdc.console.write(data)
    if dht is not None and time.monotonic() >= next_air and (not data or data.endswith(b"\n")):
        next_air = time.monotonic() + 15
        try:
            usb_cdc.console.write(sentence("PSTAR,T,%.1f,H,%.0f" % (dht.temperature, dht.humidity)).encode())
        except (RuntimeError, TypeError):
            pass                # a DHT11 misses a beat now and then


while True:
    relay()
    time.sleep(0.02)
