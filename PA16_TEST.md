# PA16 encoder experiment

This branch is an isolated diagnostic image. It retains the normal E-mount startup and camera handshake so the body-side power conditions remain representative.

## What it does

The firmware starts the normal E-mount responder with PA16 HIGH, waits for the camera's initial handshake, then records four phases while continuing to service the E-mount bus:

1. PA16 LOW
2. PA16 HIGH
3. PA16 LOW
4. PA16 HIGH

Each phase waits 250 ms after setting the pin, then captures twelve raw 14-bit encoder readings at 20 ms intervals. The 250 ms settling interval is intentionally longer than the 150–190 ms encoder startup transient observed in earlier traces.

The motor driver is initialised and released, but the test-mode main loop never runs homing or focus execution. Incoming focus requests are not acted on, so the lens motor is never commanded. The normal E-mount UART/protocol responder remains active throughout the measurement. At the end it leaves PA16 HIGH and continues servicing the bus.

## Build

Run `make pa16test`. The dedicated object directory is `build/obj-pa16test`; it does not share objects with debug, power, release, or trace builds.

The expected output is `build/ea9-rebuild-pa16test.bin`.

## Reading the result

The test writes diagnostic slot 0, pages 0–3, at flash address `0x16000`. Each 64-byte page contains sixteen little-endian 32-bit words:

- word 0: ASCII marker `P16T`
- word 1: format in bits 24–31, phase in bits 8–15, PA16 level in bit 0
- word 2: run counter
- word 3: millisecond timestamp of the first sample
- words 4–15: twelve raw encoder readings (14-bit values)

Dump the EA9 flash read-only and decode pages 0–3. A valid encoder should produce plausible, repeatable readings; a constant rail value or unstable/floating values in LOW phases, with valid readings in HIGH phases, would support PA16 affecting encoder availability. It would not, by itself, distinguish supply switching from reset/enable control; that distinction requires an electrical measurement of the encoder supply rail.

## Safety and scope

- This test image does not implement the camera lens protocol and is not intended for normal photography.
- It does not initialise or drive the focus motor.
- It erases/writes only diagnostic slot 0 (`0x16000..0x167FF`) when the test starts. Preserve any data in that slot before using it.
- Creating this branch and building the image do not flash or modify the EA9. Flashing remains a separate, explicitly approved step.
