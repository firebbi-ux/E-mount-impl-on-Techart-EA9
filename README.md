# E-mount AF implementation on the Techart LM-EA9

A working, readable implementation of the Sony E-mount lens protocol — including
autofocus — running on real hardware.

> **Current development branch:** [`af-s-stock-clone`](https://github.com/firebbi-ux/E-mount-impl-on-Techart-EA9/tree/af-s-stock-clone)  
> This is the project's active research and engineering branch. The default `main` branch README mirrors this research-stage documentation for visitors to the project homepage; ongoing firmware, experiments and engineering work are advanced on `af-s-stock-clone`.

---

## Project lineage, contributors and acknowledgements

This repository is a **second-stage research and engineering project** built
on two Weiziqian projects that form the upstream foundation of this work:

- **[E-mount AF implementation on the Techart LM-EA9](https://github.com/weiziqian/E-mount-impl-on-Techart-EA9)** — the original EA9 firmware implementation and early adapter reverse engineering.
- **[Sony E-mount protocol reverse-engineering](https://github.com/weiziqian/E-mount-protocol-RE)** — the companion protocol research repository, documenting the E-mount messages and payload fields.

The current repository does not claim authorship of either upstream foundation. The inherited implementation and protocol research are the starting point from which the present hardware experiments, firmware changes, diagnostic instrumentation and engineering tools have been developed.

For clarity, this README uses the following source labels at section level:

- **UPSTREAM** — material or implementation inherited directly from the
  original project.
- **PROJECT** — research, experiments, firmware changes or tools developed in
  this repository's current research stage.
- **ADAPTED** — upstream material that has been revised, extended or re-tested
  during this project.
- **REFERENCE** — external protocol research or other sources used for
  comparison; a reference does not by itself mean that the behaviour was
  independently verified on this project's hardware.

**Project contributors**

- **司小南 (Firebbi)** — project initiator; hardware testing, experimental
  design, research direction and engineering decisions.
- **ChatGPT (OpenAI)** — AI research and engineering collaborator; assisted
  with protocol analysis, source-code investigation, reverse engineering,
  debugging and technical documentation. Hardware observations and final
  engineering decisions remain the responsibility of the project operator.

**Acknowledgements**

Special thanks to **Weiziqian** for making the original implementation and
EA9 reverse-engineering work available as open source, and to **GitHub** for
hosting the code, issues and automated build infrastructure. The earlier
contributions of **Entropy512 / Andrew Dodd** and **LexOptical** are
acknowledged above and remain part of the project's technical foundation.

This project is grateful to the researchers whose work made the current
investigation possible. New findings are documented with their evidence limits;
unresolved fields and negative experimental results are retained rather than
presented as decoded facts.


---

## 1. Introduction

*Source: ADAPTED from the upstream project; project-specific research updates are identified below.*

### 1.1 Purpose

*UPSTREAM — original project purpose text, retained.*

**The main goal is to provide a reference implementation of the Sony E-mount
protocol with working autofocus.**

Sony's E-mount lens protocol is undocumented. There is a good body of
reverse-engineering work on the *wire format* (see [Prior work](#13-prior-work)),
but very little on what a lens actually has to *do* to make a modern body focus:
which messages must be answered, in what order, which fields the body reads, and
what it does when a field is wrong. This project is that missing half — firmware
that completes the handshake, accepts focus commands, drives a real mechanism and
reports back, on a current body.

The protocol specification this code implements is maintained separately, one
document per message ID:

> **[Sony E-mount protocol reverse-engineering](https://github.com/weiziqian/E-mount-protocol-RE)**

The two repositories are meant to be read together. Every claim in the spec
carries a confidence label, and much of it was confirmed — or corrected — by
running this firmware against a camera and watching what happened.

**The secondary goal** is to improve the Techart LM-EA9 itself: better focus
accuracy, and a wider usable focus range than the stock firmware allows.

### 1.2 Test platform

*ADAPTED — original test-platform description updated to include the current A7R III research platform.*

**Techart LM-EA9**, a Leica M → Sony E autofocus adapter.

Testing documented in the current research stage has been performed on a
**Sony A7R III (A7R3)** with a Techart LM-EA9. Earlier protocol-development work
also used a Sony a9 II; body-specific behaviour and protocol interpretations
must not be assumed to transfer unchanged between generations.

### 1.3 Prior work

*ADAPTED — original acknowledgements retained; the two Weiziqian upstream repositories are now explicitly linked above.*

The protocol and implementation foundations used by this project are the two
Weiziqian repositories linked in the project-lineage section above. This README
also retains the upstream acknowledgements to the earlier researchers whose
captures and implementation work helped establish the protocol's wire format:

- **[Entropy512 / Andrew Dodd](https://github.com/Entropy512/sigrok-dumps/tree/emount/lens_mounts/sony_emount)**
  — logic-analyser captures of real E-mount traffic, plus the sigrok protocol
  decoder that makes them readable. These captures are the ground truth for the
  frame format, the checksum, and the field layout of several messages.
- **[LexOptical / E-Mount](https://github.com/LexOptical/E-Mount)** — an
  implementation of the protocol, including the naming of the header fields
  (`START_BYTE`, 16-bit length, class, sequence, type) that turned a pile of
  bytes into a structure.

Thank you both.

---

## 2. The Techart LM-EA9

*Source: UPSTREAM / ADAPTED. Original platform and hardware description retained and revised where this project has added verified findings.*

<p align="left">
  <img src="docs/lm-ea9.jpg" alt="A Sony a9 II body, the Techart LM-EA9 adapter, and a Carl Zeiss C Sonnar M-mount lens, separated to show how they stack" width="420">
</p>

### 2.1 What it is

*UPSTREAM — original hardware description, retained.*

The LM-EA9 is an adapter that lets a **Leica M mount lens** be used on a **Sony E
mount body**, with autofocus.

M lenses are entirely mechanical — there are no electrical contacts, so the
adapter cannot talk to the lens, move its focus ring, or read where it is set.
Instead the adapter moves the **whole lens**: a small motor drives a helicoid
that extends and retracts the lens by a few millimetres along the optical axis,
which shifts the plane of focus.

The adapter presents itself to the camera as an ordinary autofocus lens. The
camera's on-sensor phase detection decides where focus should go and sends a
target; the adapter's job is to get the mechanism there and report its position.
**The adapter does not autofocus — it is a focus actuator.**

### 2.2 Why the LM-EA9

*ADAPTED — inherited description with current project tooling and findings incorporated.*

Because you can run your own code on it, easily and safely:

- **The firmware is not encrypted, not compressed and not signed.** The published
  images are plain ARM Cortex-M binaries with a vector table at offset 0.
- **The bootloader is not encrypted either**, and it has been dumped. It does not
  validate the application image before jumping to it — which also means a bad
  application cannot lock you out. The bootloader always runs first, so USB
  flashing always works.
- **Flashing is plain USB HID**: three commands, no signature, no hash, no
  encryption, no CRC. `tools/ea9flash.py` in this repository implements it in
  ~400 lines of dependency-free Python.
- **There is a read command too** (`--dump`), so the device's flash can be read
  back. This project uses it to leave a diagnostic trail in spare flash pages and
  recover it after a camera session — effectively `printf` debugging on a device
  with no debug port.

Every other adapter examined during this work (Metabones, Sigma, Viltrox,
Yongnuo's newer lines) ships encrypted firmware. The LM-EA9 is the one platform
where the full loop — read the stock firmware, understand it, write your own,
flash it, read the logs back — is open end to end.

### 2.3 Hardware

*ADAPTED — inherited hardware overview, revised with current firmware and flash-layout findings.*

Everything below was recovered from the firmware image and from flash dumps of a
real unit.

**MCU — Microchip/Atmel SAM D21E17A**

| | |
|---|---|
| Core | ARM Cortex-M0+ at 48 MHz (DFLL48M, open loop, factory calibration) |
| Flash | 128 KB |
| SRAM | 16 KB |
| Firmware built with | Atmel START / ASF4 |

**Flash layout**

| Range | Contents |
|---|---|
| `0x00000` – `0x05000` | Bootloader, 20 KB. Owns USB; this is what the flashing tool talks to. |
| `0x05000` – `0x20000` | Application, 108 KB available. The stock image is ~20 KB; this rebuild is ~17 KB. |

The application is linked at `0x5000` and is flashed there. USB is implemented
**only** in the bootloader — the application never touches it, which is why the
device enumerates as `0483:575A` regardless of what the application does.

**Peripherals in use**

| Peripheral | Use |
|---|---|
| SERCOM1 | The E-mount bus. UART, 8N1, LSB first, 750 kbaud. |
| SERCOM0 (SPI) | The focus encoder, chip select on PA07. |
| TCC0 | Motor PWM, four outputs. |
| TC4 | 1 kHz control tick. |
| EIC | External interrupts. |

**The motor**

One **brushed DC motor** driving the helicoid — not a stepper, and not a linear
actuator. It is driven by **two H-bridges wired in parallel**, four TCC0 outputs
on PA08/PA09 (mux E) and PA18/PA19 (mux F). Both bridges always receive the same
signed value: **sign selects direction, magnitude is the duty cycle.**

| | |
|---|---|
| PWM period | 2560 counts, prescaler DIV1 → **18.75 kHz** carrier |
| Stock duty range | 200 (7.8 %) to 1280 (50 %) |
| Power-on homing duty | 800 (31.25 %) |
| Brake | **None.** Stopping floats the bridge outputs. |

**The encoder**

A **14-bit absolute magnetic encoder** on SERCOM0 SPI — 16384 counts per
revolution, absolute, so position survives a power cycle. Four encoder counts
make one position unit as reported over the protocol.

Because it is absolute over one revolution, it reads the *shortest path around
the circle*; any movement past half a revolution folds back and reads as motion
in the opposite direction. This is a real trap and it has caught this project
once.

**The stock control loop**, for reference (this rebuild does not yet reproduce
it — see [section 3](#3-status)): a cascaded controller running every 11 ms. An
outer stage turns position error into a target velocity through a 4-step
staircase; an inner incremental PID turns velocity error into a duty, with
Kp/Ki/Kd = 500/150/300 ÷ 200, clamped to ±1280 with a floor of 200. There is no
brake because every move is held under active control for a flat 300 ms
afterwards.

### 2.4 Known limitations of the stock firmware

*ADAPTED — inherited observations retained where applicable and revised against subsequent tests.*

**1. Poor support for older Sony bodies.** The adapter is known to work
inconsistently on earlier E-mount cameras. Capability negotiation differs
between generations — the set of message IDs a body offers grows with each
generation — and the stock firmware advertises the smallest capability set of
any device measured during this work.

**2. Autofocus is only accurate in the central third of the frame.** On an a9 II
the camera *offers* AF points across the whole frame and *reports* focus lock
everywhere, but focus is only actually correct within roughly the central 1/3 of
the frame **width** — full height, so the good region is a vertical band, not a
central square.

The cause is understood. Sony's on-sensor phase-detect pairs are split
left/right, and when a lens's exit pupil distance differs from what the sensor
expects, the two half-images are asymmetrically vignetted off-axis and the
measured phase difference is biased. Bodies correct for this using per-lens
optical data. The LM-EA9 has **no electrical contact with the M lens**, so it
cannot know what is mounted; the stock firmware sends a fixed, cloned optical
profile (a Canon EF 40 mm f/2.8 STM) to every camera, for every lens. The
correct fix is a hardcoded per-lens profile, which is what Metabones does.

Because the split is horizontal, moving horizontally off-axis destroys the
left/right symmetry while moving vertically does not — which is exactly why the
failure region is a vertical band. The shape of the failure is the evidence for
the mechanism.

**3. Focus sometimes stalls and cannot complete.** Small focus corrections can
fail to move the mechanism at all (static friction at low duty), and larger moves
can overshoot and hunt. Either way the body never sees the position it asked for
and focus does not lock.

**4. No continuous / video autofocus.** The adapter does not support the
continuous-drive focus mode a body uses for video.

---

## 3. AF-S findings and capability bitmap

*Source: PROJECT / ADAPTED. These findings combine current project hardware tests, firmware analysis and explicitly qualified protocol references.*

### 3.1 Autofocus behaviour on the Sony A7R III

*PROJECT — current-stage A7R III hardware observations.*

The current findings below are specific to the tested combination of **Sony A7R
III + Techart LM-EA9**, with protocol identity `0x07 pl[0] = 0x01` and Lens ID
`0xC563`. AF-area selection matters: Wide, Zone and Flexible Spot do not behave
as one interchangeable “full-screen” mode.

| AF area | AF-S / AF-A observation | Practical behaviour |
|---|---|---|
| **Wide** | Moving green phase-detection indicators (“green beans”) are visible in both AF-S and AF-A. | High focus accuracy in the tested scenes. When foreground and background are close in distance and the background has stronger contrast, Wide can be attracted to the background. |
| **Zone** | The same moving green phase-detection indicators are visible in AF-S and AF-A. | More stable subject direction than Wide in the tested scenes; the zone constraint helps retain the intended subject while using on-sensor phase detection. |
| **Flexible Spot** | No moving green phase-detection indicators were observed in AF-S or AF-A; these modes use the contrast-scan path in the tested setup. | Requires more care with aperture, magnification assistance and AF mode. AF-C is the strongest overall mode in this area: it can directly activate on-sensor phase tracking. |

**Flexible Spot: AF mode and magnification.**

1. **AF-C** is the best overall combination observed for Flexible Spot. It can
   directly activate on-sensor phase tracking.
2. Before the local Move tolerance optimisation, AF-A was noticeably better
   than AF-S because it could make a secondary fine correction after initial
   lock. After the ordinary-Move tolerance was locally tightened to 6 counts,
   AF-S could also make reliable small end-stage corrections after its scan
   peak-and-return sequence. The final focus difference between AF-S and AF-A
   became small; AF-A retained a slight advantage at extreme long distances and
   macro distances.
3. At **F1.4–F2.0**, unmagnified focus can retain some front/back-focus error.
   With magnified assistance at **7× or less**, both AF-S and AF-A achieved a
   high practical hit rate in the tested scenes. Fine motor movement could be
   heard during AF-S correction. Above **10×**, locking became difficult except
   on high-contrast targets. The explanation that heavy sensor-area cropping
   reduces usable contrast gradients is a working hypothesis, not a confirmed
   sensor-readout result. At **F2.8 and smaller apertures**, unmagnified
   Flexible Spot focus was already practically usable.
4. The point-focus precision observations were made near the **centre of the
   image**. Edge-point deviations may involve lens field curvature, astigmatism,
   reduced off-axis resolution or mismatch in the current lens optical profile;
   they do not by themselves establish an adapter servo error.
5. Lightweight lenses were generally easier to settle accurately than heavy,
   all-brass vintage lenses. Axial inertia and guide friction are plausible
   contributors, but have not been isolated by independent mechanical
   measurements.

For everyday use in the tested scenes, **Zone + AF-A** was the strongest
balanced combination. Flexible Spot remains useful when deliberate point
placement is more important; for it, AF-C gave the best overall result, while
AF-S and AF-A benefited from magnification assistance at wide apertures.

These are empirical findings from the tested body, lenses, apertures and
scenes—not a claim that every Sony body or every AF-area implementation behaves
the same way.

**AF-S/AF-A point-AF classification on the A7R III.** The practical results
strongly indicate that, during the initial communication and capability
negotiation, the A7R III treats point-area AF with the current EA9 firmware in
AF-S and AF-A modes as contrast-detection-only autofocus, without effective
phase-detection assistance. This creates a fundamental difference from the
Techart factory firmware, under which a native lens can use hybrid autofocus
detection during AF-S point-area focusing. With contrast-detection-only
focusing, the achievable focus accuracy is closely dependent on the strength
and clarity of the contrast peak within the selected focus area and at the
relevant focal plane. When the target and focal plane do not provide a
sufficiently distinct contrast peak, a reduction in focusing accuracy is
therefore difficult to avoid. The underlying reason why the current firmware
is classified this way by the A7R III has not yet been identified.

### 3.2 Message `0x01` capability bitmap: current interpretation

*PROJECT — current-stage source analysis and camera-behaviour findings.*

The eight-byte capability bitmap is little-endian. As documented beside
`em_body_offer` in `src/emount.h`, bitmap bit `n` means that the body
supports message ID `n + 1`. The adapter's message `0x01` response currently
carries the bitmap:

```
FF 9F 20 5D 82 60 18 5E
```

The following mappings are documented in the packet source comments and
are the current working interpretation of the advertised capabilities:

| Bitmap bit | Message ID | Meaning / role | Evidence and qualification |
|---:|---:|---|---|
| 30 | `0x1F` | Two-stage Scan | Source mapping; A7R3 AF-S behaviour is consistent with Scan being used. Clearing this bit (`0x5D → 0x1D` in `em_msg_01[9]`) caused AF-S to issue no focus command in the tested setup; it did not trigger Move fallback. |
| 33 | `0x22` | Position-to-distance query | Source comment maps this query record; advertised based on Sony-native and Yongnuo implementations. |
| 45 | `0x2E` | Distance-to-position query | Source comment maps this query record; advertised based on Sony-native and Yongnuo implementations. |
| 46 | `0x2F` | Optical-data row-index record | Source comment reports Sony-native evidence: without the bit, the A7 IV sends the shorter `0x03` request and does not request a row. |
| 52 | `0x35` | Message `0x35` | Source comment reports this capability in Yongnuo and TTArtisan implementations. |
| 57 | `0x3A` | Paged optical-file access | Source comment maps the first record of the paged optical-file pair; based on Yongnuo's declaration. |
| 58 | `0x3B` | Paged optical-file access | Source comment maps the second record of the pair; based on Yongnuo's declaration. |
| 59 | `0x3C` | Continuous Drive | Source comment maps the Drive record; based on Yongnuo's declaration. |

The bitmap also declares the common low message IDs `0x01`–`0x08`.
The implementation deliberately does not advertise IDs for which it has no
handler, including `0x17`, `0x1E`, `0x29`, `0x2A` and `0x2B`.
Message `0x34` is separately declared and handled by the implementation;
the packet-source comment describes its timed-move behaviour.

These entries describe **message-ID capability declarations**, not a
complete explanation of the camera's internal AF state machine. In
particular, advertising or suppressing `0x1F` does not by itself establish
which fallback the camera will choose.

### 3.3 Message `0x08` descriptor bytes tested

*PROJECT — current-stage descriptor experiments; interpretations are qualified by evidence.*

| Payload field | Yongnuo 50 DF template | Techart EA9 stock value | A7R3 AF-S result |
|---|---:|---:|---|
| `pl[85]` (payload index 91) | `0x80` | `0x04` | Restoring `0x04` did not restore phase-detect indicators or improve AF-S materially. The source comment notes that A7 IV firmware tests bit 7 in several AF functions; the precise meaning and cross-body effect remain unconfirmed. |
| `pl[17]` (payload index 23) | `0x00` | `0x40` | Restoring `0x40` did not restore phase-detect indicators or improve AF-S materially. The byte's protocol meaning remains unknown; only the template difference and test result are established. |

`EM_DEFOCUS_SCALE` is a movement-unit conversion parameter, not an
established PDAF enable switch. None of the observations above proves that
the motor twitching is caused by mechanical backlash alone.


### 3.4 Native-lens Scan behaviour and the Slot A experiment

*PROJECT — current-stage firmware analysis and controlled hardware experiments.*

The Flexible Spot AF-S Scan path is not, by itself, evidence of an invalid
adapter protocol. The reverse-engineering notes for the Yongnuo 50 mm F1.8 DF
show that the native lens also receives the camera's `0x1F Scan` command for
the final confirmation stage of Flexible Spot AF-S (hybrid AF). The EA9's use
of Scan in the tested `0x07 pl[0] = 0x01` configuration is therefore
consistent with a native-lens protocol flow. This comparison is a protocol
reference, not proof that every detail of the A7R III's internal AF state
machine is identical.

A non-zero Slot A experiment was performed without changing the device class
or Lens ID. The all-zero six-byte Slot A row was temporarily replaced with the
Yongnuo 50 mm F1.8 DF wide-open row:

```
B0 F5 48 3F 3C 25
```

**Result: this did not grant phase-detection AF eligibility to Flexible Spot
(point-area) AF-S or AF-A on the tested A7R III.** Supplying a populated
Yongnuo optical row therefore did not change the camera's observed
classification of this adapter/lens combination into a point-area PDAF-capable
configuration. This is the important negative result: Slot A is not a
point-area PDAF eligibility switch in the tested configuration, and changing
it is not a supported route for fixing the point-area AF-S focus-stability
problem.

The all-zero baseline also completed the tested EA9 startup/handshake and
normal operation. Taken together, these tests show that non-zero Slot A data
was not required for basic operation, while substituting the Yongnuo row did
not enable point-area PDAF. They do **not** establish that Slot A is ignored
for every camera-side function.

The experiment was then cleaned up: **Slot A has been restored to six zero
bytes** in commit
[`31df9f2`](https://github.com/firebbi-ux/E-mount-impl-on-Techart-EA9/commit/31df9f20e2e85cad4c473fc8860730efac83f476).
The experiment does not establish the physical meaning or units of Slot A.
The earlier interpretation of Slot A as a spatial sampling grid has been
withdrawn; a shading/vignetting-compensation curve remains a possibility,
not a decoded definition.

### Slot B: current baseline and unresolved physical meaning

*PROJECT — current source placement and experimental evidence; physical decoding remains open.*

The current Slot B type 0 value is:

```
24 00 00 00 00 00
```

The source places this six-byte row in three message payloads:

| Message | Payload bytes |
|---|---|
| `0x05` | `pl[38..43]` |
| `0x28` | `pl[17..22]` |
| `0x35` | `pl[20..25]` |

The `0x35` position differs because that message has three additional bytes
before the row. These are source-verified placement facts, not a decoding of
the row's physical quantities.

Earlier experiments and discussion considered possible relationships to
exit-pupil geometry, pupil size or vignetting. Those interpretations have not
been established by a controlled optical measurement or a camera-response
experiment that isolates the individual bytes. The current evidence does not
justify assigning units, a physical formula, or a confirmed PDAF effect to
Slot B type 0. The value `24 00 00 00 00 00` is documented here as the current
firmware baseline only; its physical meaning remains unresolved.

### 3.5 Motor control and fine-return accuracy

*ADAPTED / PROJECT — inherited motor-control work plus subsequent project changes and measurements.*

The ordinary Move path received a narrowly scoped tolerance change. The global
`STOCK.tolerance = 12` and `FOCUS_DEADBAND_COUNTS = 12` remain unchanged.
Instead, `focus_exec()` makes a local copy of the stock servo configuration
for ordinary Move commands and sets only that copy's tolerance to **6
encoder counts** before calling `focus_run()`. Scan Leg 2 retains its separate
tolerance of **8**; `settle_counts = 20` and
`stall_counts_as_arrival = 0` remain in force.

The reason for the local change was visible in the small-return tests: with a
12-count tolerance, requested corrections of 12–14 counts could terminate
after only 1–4 counts of actual movement, leaving 10–12 counts of residual
error. The wider move tests after the change converged much more closely:

| Test | Requested delta | Actual movement | Residual error | Result |
|---|---:|---:|---:|---|
| TEST 1 | -12 | -2 | +10 | OK |
| TEST 1 | -13 | -1 | +12 | OK |
| TEST 1 | -14 | -4 | +10 | OK |
| TEST 3, Boot 0 | +422 | +426 | +4 | OK, 463 ms |
| TEST 3, Boot 2 | -1444 | -1439 | +5 | OK, 593 ms |

The results support the practical improvement in the tested ordinary-Move
cases. They do not mean every scan cancellation or every camera-initiated
abort has a fully reconstructed return trajectory; the diagnostic records do
not expose every subsequent body command and target.

### 3.6 Shutdown standby power observation

*PROJECT — current-stage power-state instrumentation and observations.*

The shutdown path now places the adapter into a low-power standby state after
the shutdown handshake. Before standby, `powerdown_signal()` stops motor
drive, drives PA19 low, disables TCC0, SERCOM0 and the ADC, releases SPI pin
multiplexing and holds the relevant lines low to avoid back-powering, removes
power from the external magnetic encoder through PA16, and disables USART.

In the latest observation, a freshly replaced battery showed **100%** before
shutdown and still showed **100%** after approximately **10 hours** powered
off. This means there was no visible battery-level decrease at the camera's
display resolution during that interval; it does **not** prove physically zero
current consumption. Longer observations are required before drawing a
stronger conclusion.


---

## 3. Status

*Source: ADAPTED. Implementation status is maintained against the current project branch and its hardware-test record.*

What is implemented, and what is not. Everything marked done has been tested
against a real camera unless the note says otherwise.

### Protocol

*ADAPTED — inherited implementation-status structure updated for the current branch.*

| # | Feature | Done | Notes |
|---|---|:---:|---|
| 1 | Power-on handshake | ✅ | Full init sequence; the camera identifies the lens, shows its name and firmware version, and holds power indefinitely. |
| 2 | Shutdown handshake | ✅ | Park, acknowledge, bus off, wait for frame sync, then the power pin. Leaving the bus enabled through power-off makes the *next* boot stall — this is the whole sequence, in order. |
| 3 | **Aperture** | | |
| 3.1 | Report current aperture | ✅* | *The LM-EA9 has no aperture control hardware, so this is a fixed value the adapter declares (currently f/2.0). |
| 3.2 | Report maximum / minimum aperture | ✅ | Both reported, in the APEX encoding the protocol uses. |
| 3.3 | Aperture control | — | **Not applicable.** There is no aperture mechanism to control. |
| 4 | **Focus** | | |
| 4.1 | Move to an absolute position | ✅ | Message `0x04`, record `0x1D`. |
| 4.2 | Move to a distance code | ✅ | Same record, mode 3. The adapter converts the code to a position with its own distance model. |
| 4.3 | Relative move | ✅ | Same record, mode 4. |
| 4.4 | Relative move in defocus units | ✅ | Same record, mode 6. |
| 4.5 | Stop | ✅ | Record `0x1C`. Aborts the move in progress and reports idle. |
| 4.6 | Two-stage scan | ✅† | Record `0x1F`. †Implemented per the specification, but the a9 II has **never sent one**, so this path is untested against a camera. |
| 4.7 | Continuous drive | ✅ | Record `0x3C`, a signed velocity rather than a target. |
| 4.8 | Position ↔ distance queries | ✅ | Records `0x22` and `0x2E`; answers ride in the tail of the next message `0x06`. |
| 4.9 | Move / stop / scan completion events | ✅ | Reported in the variable-length tail of message `0x06`. **This was the missing piece that made autofocus lock** — without it the body waits forever and never confirms focus. |
| 4.10 | Video autofocus | ❌ | The protocol for it has not been worked out yet. |

### LM-EA9 specific

*ADAPTED — inherited implementation-status structure updated for the current branch.*

| # | Feature | Done | Notes |
|---|---|:---:|---|
| 1 | **Motor control** | | |
| 1.1 | Basic motor movement | ✅ | Closed loop on the encoder with four safety guards (runaway, wrong-way, timeout, stall), plus homing at boot and parking at shutdown. Tested against a simulated mechanism with encoder noise as well as on hardware. |
| 1.2 | Servo control logic | ✅ | **Where it differs from the stock servo.** The stock runs a cascade — remaining distance → target speed through a four-rung staircase, then velocity error → duty through an incremental PID — at 11 ms per step, with no feedforward, a duty floor that climbs when nothing moves, and a flat 300 ms hold at the end of every move. This one keeps the cascade, because measurement said the structure was right, and changes five things: the staircase becomes a **continuous profile** (speed proportional to remaining distance, no rungs to jump between); the step rate goes to **5 ms**; a **feedforward term** computes the drive that produces the wanted speed instead of making the integrator earn it, which is what fixes small moves; there is **no derivative term** (the feedforward covers what it did, without amplifying encoder noise); and a move **ends when it arrives** — in position *and* slow enough that the coast cannot carry it back out — rather than after a fixed 300 ms. Every constant is measured on the adapter: speed gain, driven and coasting time constants, friction, breakaway spread, stopping distance. The loop this replaces stalled on small corrections and overshot large ones by 334–555 counts. The current ordinary-Move path applies a local **6-count tolerance** without changing the global stock tolerance; separate Scan Leg 2 tolerance remains 8. Representative long moves in TEST 3 ended with residual errors of +4 and +5 counts. Small-return tests showed why the narrower local tolerance matters: the former 12-count window could terminate before the requested fine correction had actually been completed. |

| 2 | **Aperture** | | |
| 2.1 | Use the aperture dial to set the lens focal length | ❌ | The adapter cannot know what M lens is mounted, but the camera's aperture dial is a free input channel the user could use to tell it. Not implemented — the adapter currently reports a **fixed 50 mm** to every camera. |

---

## 4. How to use (Ubuntu)

*Source: ADAPTED / PROJECT. Build and flashing instructions inherit the upstream workflow and include subsequent project tooling and safety changes.*

### 4.1 Prerequisites

*UPSTREAM / ADAPTED — original build prerequisites retained, with current platform notes.*

```bash
sudo apt install make python3
```

**An ARM bare-metal toolchain.** Either the distribution package or an
[Arm GNU toolchain](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads)
release:

```bash
sudo apt install gcc-arm-none-eabi        # then TOOLCHAIN=arm-none-eabi-
```

**ASF4 headers for the SAM D21.** The firmware is built against Atmel's ASF4
HAL/HPL headers, the same layer the stock firmware uses. Generate a SAM D21
project at [Atmel START](https://start.atmel.com/), export it, and unpack it
somewhere — the build needs its `CMSIS/`, `hal/`, `hpl/`, `hri/` and `config/`
directories.

### 4.2 Build

*ADAPTED — original build instructions extended for the current build configurations.*

The two paths above are the only things you normally need to set:

```bash
make TOOLCHAIN=arm-none-eabi- ASF4=/path/to/asf4/samd21
```

The defaults are `$HOME/opt/arm-gcc/bin/arm-none-eabi-` and
`$HOME/opt/asf4/samd21`, so if you install there, plain `make` is enough.

The result is **`build/ea9-rebuild.bin`** — a raw image linked at `0x5000`, ready
to flash. The build prints the markers it verified and a short hash of the
sources, so you can tell two builds apart:

```
built build/ea9-rebuild.bin (18164 bytes)
  verified: full stock shutdown incl. bus off (BOFF marker)
  verified: motor drive ENABLED (DRY0 marker)
  source id: 4fa075
```

#### Debug and release

There are three configurations: debug, release, and the separate
experimental TRACE build.

| | command | image | optimisation / defines | diagnostic LOG |
| --- | --- | --- | --- | --- |
| **debug** | `make` | `build/ea9-rebuild.bin` | `-O1 -DDEBUG` | **written** |
| **release** | `make release` | `build/ea9-rebuild-release.bin` | `-O2 -DNDEBUG -DEA9_NO_LOG` | **none** |
| **TRACE (experimental)** | `make trace` | `build/ea9-rebuild-trace.bin` | `-O2 -DNDEBUG -DEA9_NO_LOG -DEA9_TRACE` | **24 rotating 1 KiB snapshots** |

The debug image is the instrumented one: it erases and programs pages at
`0x16000` as it runs, which is what `--dump` reads back and what every result
in `NOTES.md` was measured with. Use it for camera sessions.

The release image removes diagnostic LOG writes. This is a compile-time
removal, not a runtime switch: `diag.c` and `trail.c` are not compiled, their
headers replace the interfaces with inline no-ops, and the build checks that
no `diag_*`, `trail_*`, or `nvm_log_*` symbol was linked.

The persistent CFG writer is deliberately retained in both release and TRACE
images. It is confined to `0x1C000–0x1D000` and is required to save lens
configuration. The diagnostic LOG writer is confined to `0x16000–0x1C000`;
the NVM routines enforce these separate address ranges.

```
verified: no diagnostic LOG writer in release
verified: CFG persistence remains available
```

Each configuration has its own object directory (`build/obj-debug`,
`build/obj-release`, `build/obj-trace`), so switching between them cannot leave a stale object in
the image — which has cost this project camera runs before (§21, §43, §51).

The TRACE image is a separate investigation build, not a release candidate.
It keeps a 256-record RAM ring (12 bytes per record): each focus session stores
its start position and target, then position samples at an approximately 5 ms
cadence for up to one second, plus event-queued / event-sent / cancelled /
finished markers. The start and target records share a timestamp.

At camera shutdown, after the `0x16` acknowledgement has been sent and its
50 ms wire-settle delay has elapsed, but before UART shutdown and TX-low, TRACE
copies the newest retained records into one of 24 rotating 1 KiB slots in
`0x16000–0x1C000`. Each slot holds a 64-byte header and up to 80 records
(960 bytes). The four rows in a slot are erased independently; record data is
written first and a CRC-protected header last, so an interrupted save is not
mistaken for a valid snapshot. The TRACE-only NVM writer is range-checked to
LOG and cannot address the application, bootloader, or CFG region. Diagnostic
LOG writers remain compiled out; the existing CFG writer remains enabled in
`0x1C000–0x1D000`.

A maximum-size 80-record save requires four row erases and 16 page programs
(15 data pages plus the header page). At the SAM D21E17A datasheet maxima
(6 ms per row erase, 2.5 ms per page program), the erase/program operations
alone are bounded at about 64 ms; CRC/readback and software overhead add to
that. This happens only in the post-acknowledgement power-down path, not during
focus, servo, or status-frame processing. The body's documented RXD low wait
is up to 30 seconds; the save delays the subsequent TX-low transition, not the
shutdown acknowledgement itself. The timing and available power window still
require real hardware validation before treating the TRACE image as safe to
flash.

The debug, release, and TRACE images are **different binaries**, so results from one build do not automatically validate another. `make hosttest` exercises the same
sources either way, but the optimisation level is not the one the recorded
camera runs used.

**Run the tests:**

```bash
make hosttest
```

This compiles `src/emount.c` **unmodified** for the host and drives it with
scripted camera traffic, so what passes here is the code that ships. The servo
runs against a simulated mechanism with encoder noise. The suite also checks
TRACE capture semantics and the USB flasher's readback / boundary safeguards.

### 4.3 Flash

*ADAPTED — inherited flashing workflow revised for the current tools and safeguards.*

Connect the adapter to the computer by USB. **No camera, no lens** — the
bootloader runs on USB power alone. It enumerates as HID `0483:575A`.

`/dev/hidraw*` is root-only on most distributions, so either use `sudo` or
install a udev rule once:

```bash
echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="575a", MODE="0666"' \
  | sudo tee /etc/udev/rules.d/99-techart.rules
sudo udevadm control --reload-rules
```

Then replug the adapter.

**Back up the complete flash before an experimental write** — this is read-only.
On macOS, install the small HID dependency once and run:

```bash
python3 -m pip install hidapi
python3 tools/mac_updater/ea9_dump.py -o ea9-full-flash-backup.bin
shasum -a 256 ea9-full-flash-backup.bin
```

The macOS backup tool reads `0x00000–0x1FFFF` (128 KiB) using READ only;
it never sends START or DATA. On Linux, the equivalent is:

```bash
python3 tools/ea9flash.py --dump 0x0:0x20000 -o ea9-full-flash-backup.bin
sha256sum ea9-full-flash-backup.bin
```

**Check it is there first** — this is read-only and changes nothing:

```bash
python3 tools/ea9flash.py --check
```

**Flash and read back the application image:**

```bash
python3 tools/ea9flash.py build/ea9-rebuild.bin --verify
python3 tools/ea9flash.py build/ea9-rebuild-release.bin --verify
```

`--verify` reads the app back from `0x5000` over the bootloader READ command
and compares the complete byte stream, including the zero-padded transfer tail.
The macOS updater performs the same readback check after its write. This verifies
the written application range; it is not a
substitute for preserving the full-flash backup.

**Export TRACE after a camera shutdown** — use the 24 KiB LOG region and
decode its valid, CRC-checked snapshots to CSV:

```bash
python3 tools/mac_updater/ea9_dump.py --range 0x16000:0x6000 -o ea9-trace-region.bin
python3 tools/mac_updater/ea9_trace_decode.py ea9-trace-region.bin -o ea9-trace.csv
```

The decoder also accepts the full 128 KiB backup produced by
`ea9_dump.py`. Invalid or interrupted slots are skipped with a warning;
valid slots are emitted with their sequence numbers so AF-S and AF-C sessions
can be correlated across shutdowns.

**Read flash back** — used here to recover the diagnostic trail after a camera
session. A **release** image leaves no trail, so this returns erased flash (or
whatever the last debug image left behind); flash the debug image before a
session you intend to read back:

```bash
python3 tools/ea9flash.py --dump 0x16000:0x2100 -o dump.bin
python3 tools/decode_proto_diag.py dump.bin
```

### 4.4 What to change for your lens

*UPSTREAM — original guidance retained unless otherwise noted.*

Everything the adapter tells the camera about the lens in front of it is a
constant in **[`src/emount.h`](src/emount.h)**, spliced into the message
templates in [`src/emount_packets.c`](src/emount_packets.c) at compile time. The adapter has no electrical
contact with an M lens and cannot measure any of this, so these are what you
declare on its behalf. Edit, `make`, flash.

Each constant is documented where it is defined — the table below is only so
you know what to look for.

| What | Constant | Ships as |
| --- | --- | --- |
| **Focal length** | `EM_FOCAL_MM10` | `500` = 50.0 mm |
| **Aperture, maximum** | `EM_APERTURE_MAX` | `0x11C0` = f/1.8 |
| **Aperture, minimum** | `EM_APERTURE_MIN` | `0x11C0` = f/1.8 |
| **Aperture, current** | `EM_APERTURE_NOW` | `0x11C0` = f/1.8 |
| **Optical data, slot A** | `EM_SLOT_A` | `00 00 00 00 00 00` (restored baseline) |
| **Optical data, slot B type 0** | `EM_SLOT_B_TYPE0` | `24 00 00 00 00 00` |

**Focal length** is millimetres × 10, and it goes into every field that carries
one. It is the number the camera displays *and* the one written to the
photograph's EXIF.

**The three apertures** are all on the same scale, `256 × AV + 4096`, where
`AV = 2·log₂(F)`. A Leica M lens has an aperture ring the adapter cannot read
and cannot move, so all three ship at the same value: the honest report is one
fixed aperture with no range for the body to drive. Set them to your lens's
maximum aperture — and see the note below, because the optical row has to move
with them. If you would rather report a range, the maximum and minimum
are the two ends of it and the current value is what the body meters with.

**Optical-data interpretation remains partly unresolved.** Slot A is
six bytes carried in the optical-data messages; its physical meaning and units
have not been established. The earlier claim that it describes the across-frame
sampling positions of a correction grid has been withdrawn. A shading-
compensation curve is one current possibility, not a confirmed decoding. The
non-zero Slot A experiment described in [§3.4](#34-native-lens-scan-behaviour-and-the-slot-a-experiment)
did not activate PDAF in Flexible Spot AF-S or AF-A, and the shipped baseline
has been restored to six zero bytes. Do not infer that Slot A is a PDAF enable
switch from this experiment.

Slot A and Slot B are documented with their current experimental
conclusions in [§3.4](#34-native-lens-scan-behaviour-and-the-slot-a-experiment).
In particular, Slot A must not be treated as a point-area PDAF enable switch,
and Slot B's six-byte type 0 row must not be assigned physical units or a
camera-side effect without further evidence.

### 4.5 If something goes wrong

*UPSTREAM / ADAPTED — original troubleshooting guidance retained and extended where needed.*

**You cannot brick the adapter by flashing a bad application image.** The
bootloader owns `0x0000`–`0x5000`, runs first on every power-up, and does not
validate or depend on the application. If the application crashes, hangs, or is
never written at all, the bootloader still enumerates over USB and still accepts
a new image. Flash a known-good one and carry on.

Keep a copy of the stock firmware for exactly that. Techart publish every version
at predictable URLs, for example:

```
http://www.techart-logic.com/product/firmware/LM-EA9/EA9-VER-1-8-0.bin
```

---


## 5. Updater engineering: from the original Windows utility to a cross-platform toolchain

*Source: PROJECT. This updater engineering work is not part of the original upstream implementation.*

The updater has become a substantial engineering result in its own right. The work is not simply a macOS port of the original utility: it consolidates firmware installation, lens-configuration management, full-flash acquisition, bounded application recovery, and integrity checks into a cross-platform graphical workflow.

### 5.1 Original implementation and the scope of the upgrade

The original project includes a Windows graphical updater implemented in C# with Windows Forms on .NET Framework 4.8. Its GUI embeds a firmware image, lets the user select adapter hardware version and single- or multi-lens configuration, accepts focal length, lens name and exit-pupil distance, encodes the lens data into the firmware's `CfgAnchor` block, and writes the resulting image.

The original repository also contains command-line flashing and flash-reading functionality, including `tools/ea9flash.py`. Therefore, the distinction is not that the earlier project had no way to read or write flash. The significant change is that the current updater brings these operations into an integrated GUI, adds explicit firmware and configuration workflows, and provides a structured full-backup and bounded-restore path.

The current updater is implemented in Python with PySide6 and is packaged for both macOS and Windows. It reuses the project's firmware/configuration logic and HID bootloader protocol rather than maintaining separate platform-specific implementations of the core workflow.

### 5.2 Three distinct firmware and configuration write paths

The GUI deliberately separates three operations so that a configuration-only action cannot silently replace the installed firmware.

**1. Write the built-in firmware and lens configuration**

The updater loads the bundled project POWER application image, patches the lens configuration into its `CfgAnchor` block in memory, and then writes the resulting application image. The firmware and the selected lens configuration are installed together as one operation.

**2. Select and write a custom firmware image**

The user can select a standalone application `.bin` file from the local computer. The updater validates its application vector table and permitted image/transfer boundary before enabling the write operation. This path writes the selected firmware image only: it does not merge the lens configuration currently displayed in the GUI.

A custom application image is not the same thing as a 128 KiB full-flash backup file and must not be treated as one.

**3. Write lens configuration only**

The updater reads the currently installed application region from the adapter, locates the existing `CfgAnchor`, and patches only that configuration block in a copy of the application image. It checks that every application byte outside the configuration block remains unchanged before sending the updated application image.

The bootloader's available write protocol streams application data rather than exposing a separate physical configuration-block write command. Consequently, this operation transmits the application region, but the intended data change is confined to the lens configuration block. It does not intentionally replace the firmware with the bundled POWER image.

These three paths are kept distinct in the GUI and in their confirmation messages.

### 5.3 Full-flash backup and bounded application restore

The updater adds a graphical full-flash backup workflow:

- Reads the complete address range `0x00000–0x1FFFF` — 131,072 bytes (128 KiB).
- Uses the bootloader READ operation; backup does not issue START or DATA write commands.
- Saves a SHA-256 sidecar manifest and checks the saved backup file.
- Validates the expected backup length and the bootloader and application vector tables before accepting a backup for restoration.

The restore path is intentionally narrower than the backup path. It writes only the application region:

| Flash range | Region | Restore behaviour |
|---|---|---|
| `0x00000–0x04FFF` | USB bootloader | Preserved; not written |
| `0x05000–0x15FFF` | Application (`0x11000` bytes) | Restored |
| `0x16000–0x1FFFF` | TRACE/LOG reserved region | Preserved; not written |

This is therefore **full-flash backup with application-only restore**, not a byte-for-byte full-flash restoration. The restore process also reads the connected bootloader region twice and requires the two reads to agree before proceeding. During the DATA stream, every packet must receive an ACK; a missing ACK stops the transfer.

The SHA-256 manifest checks the integrity of the backup file. It does not establish that the backup originated from the currently connected adapter.

### 5.4 Validation and safety boundaries

The updater's safety layer checks, among other things:

- the exact 128 KiB length of a full-flash backup;
- plausible SAMD21 bootloader and application vector tables;
- standalone application-image validity and the permitted application/transfer boundary;
- the location and bounds of the `CfgAnchor` configuration block;
- byte-for-byte preservation of application data outside the configuration block during a configuration-only patch;
- SHA-256 consistency between a backup file and its sidecar manifest;
- ACK receipt for each DATA packet during a write or restore stream.

An ACK confirms that the bootloader acknowledged a packet; it is not, by itself, proof that the written bytes were subsequently read back and compared. The current GUI's application-write and backup-restore paths do not claim a post-write READ-back verification. This distinction is retained in the operation status messages and in the documented recovery boundary.

### 5.5 Hardware-observed compatibility behaviour

Two compatibility behaviours have been confirmed in hardware testing and are important operational limits:

- **Writing stock Techart firmware:** the current updater can write a stock Techart firmware image. However, stock Techart firmware is architecturally incompatible with the project firmware and the earlier weiziqian-derived firmware. After stock firmware is installed, the lens-configuration data becomes ineffective on the EA9. The GUI's lens-data write operation may still complete, but that data does not become operational on the adapter under the stock firmware.
- **Writing custom firmware:** after writing a custom firmware image, disconnect and reconnect the USB cable, then write the lens data again. Without this reconnect-and-rewrite sequence, the eight lens slots behave as the default 28 mm configuration.

These are recorded as observed hardware behaviour and operating requirements; no claim is made here about the specific internal EA9 mechanism responsible.

### 5.6 Cross-platform packaging and verification

The same Python/PySide6 updater source is packaged for macOS and Windows:

- macOS: a packaged application bundle and DMG.
- Windows: a standalone PyInstaller EXE.
- Both builds include the project POWER firmware and the resources required by the GUI.
- Both workflows compile-check the Python updater sources and run the updater host-test suite before packaging.
- Both workflows include a packaged-GUI startup smoke test.

Updater packaging is manually triggered to conserve GitHub Actions capacity. Firmware builds retain their independent automation; ordinary updater UI or packaging changes do not need to trigger automatic Windows and macOS updater builds.

Build success and a GUI startup smoke test do not replace testing with a physical EA9. USB enumeration, real-device communication, backup and restore behaviour, and firmware-write outcomes remain subject to hardware validation.

### 5.7 Engineering significance

The result is a cross-platform EA9 service and research utility with clearly separated firmware and lens-configuration operations, a full-flash acquisition path, a deliberately bounded application recovery path, and explicit integrity and transfer checks. Its most important architectural distinction is that the backup covers the entire flash while restoration is deliberately restricted to the application partition, preserving the USB bootloader and TRACE/LOG area.

## 6. TRACE: motion and event timeline instrumentation

*Source: PROJECT. TRACE capture, persistence, decoding and the associated research workflow were developed in this project.*

TRACE is a research build for collecting a short timeline of the EA9 focus
mechanism and the protocol events associated with a focus operation. It is not
a complete autofocus recorder and it is not an optical focus measurement
system.

### 6.1 What a TRACE session records

The firmware keeps a 256-record RAM ring buffer. A session begins with a
`BEGIN` record containing the starting encoder position and a `TARGET`
record containing the requested target; these two records share a timestamp.
While the session is active, the firmware attempts to sample the absolute
encoder position at a **5 ms target cadence**, for a maximum window of **one
second**.

The recorded event types are:

| Record | What it marks |
|---|---|
| `BEGIN` | Focus operation start and starting position |
| `TARGET` | Requested target position |
| `SAMPLE` | An encoder-position sample |
| `EVENT_QUEUED` | The focus-completion event entered the transmit queue |
| `EVENT_SENT` | The matching move-completion event was transmitted |
| `CANCELLED` | A new command cancelled the active trace session |
| `FINISHED` | The one-second capture window ended |

The 5 ms interval is a target, not a hard real-time guarantee. If the service
routine runs late, it records one sample and schedules the next sample from
the current time; it does not generate a burst of back-filled samples. The
actual timestamps in the trace must therefore be used when analysing motion.

### 6.2 Persistent snapshots and decoder

At shutdown, the TRACE-only writer saves retained records into one of 24
rotating 1 KiB slots in the LOG region (`0x16000–0x1BFFF`). Each slot has a
64-byte header and can hold up to 80 records. Event markers are retained
ahead of samples; samples use the remaining record budget. If more than 80
event markers exist, the newest 80 markers are retained.

The writer erases only the selected slot, writes the record data, reads it
back and verifies its CRC, then writes the header last as the slot's commit
marker. It subsequently reads the header back and validates it. This makes
an interrupted save distinguishable from a committed snapshot. The TRACE
writer is range-confined to the LOG region; the separate CFG region begins at
`0x1C000`.

Decode a full-flash backup or a 24 KiB LOG-region dump with:

```bash
python3 tools/mac_updater/ea9_trace_decode.py ea9-trace-region.bin -o ea9-trace.csv
```

The decoder validates the slot header and record CRCs and emits the retained
timeline as CSV. It also accepts a complete 128 KiB flash dump or an individual
1 KiB slot.

### 6.3 What TRACE can and cannot establish

TRACE can establish the recorded sequence and timing of encoder positions,
targets, cancellations, and completion-event queue/transmit markers. It is
useful for comparing the mechanism's motion timeline with a separately
documented camera test.

TRACE does **not** record the camera's AF mode, AF area, magnification level,
scene contrast, phase-detection state, or the camera's internal focus decision.
The encoder reports the adapter mechanism's position; it does not measure the
lens's true optical focal plane or confirm that the photograph is in focus.
Consequently, a TRACE trace can show whether and how the mechanism moved, but
cannot by itself explain why a photograph is front-focused or back-focused,
or prove that an AF result was optically correct.

For that reason, TRACE records should be correlated with the test notes,
camera settings, lens, aperture, target scene and the corresponding photograph.
A missing event marker or an incomplete capture must also be distinguished
from a mechanical stall: the trace format reports what the firmware observed
and recorded, not every state inside the camera.

## License

MIT — see [LICENSE](LICENSE).
