# VU3INI MorseMate Help

VU3INI MorseMate decodes, sends and logs CW (Morse) through one USB cable to an Icom IC-7300, IC-7300MK2, Yaesu FTDX10 or FT-710. Everything runs offline. Press **F1** at any time to open this window, and type in the search box to jump to matching sections.

## Quick start (Windows 10/11)

1. Connect the radio to the PC with its USB cable and switch the radio on. Windows creates one or two virtual COM ports and a **USB Audio CODEC** / **USB Audio Device** sound card.
2. If no COM port appears, install the Silicon Labs CP210x driver (the installer offers it as an option, or download it from silabs.com).
3. Start MorseMate, read the Terms of Use and click **Agree & Continue (OK)**.
4. In the rig strip choose your **Transceiver**, the **COM port** (marked [CAT] when recognised) and the radio's **USB audio** input, then click **Connect**.
5. Click **Start RX** (or press F9). Tune a CW signal so its trace sits in the waterfall, click on it (or press **Autotune**) and decoded text appears in the RX pane.
6. Type in the TX box and press **Enter** to send, or use the **F1–F12** macro buttons (Ctrl+F1…F12 from the keyboard). **ESC** stops transmission immediately.

## Transceiver menu settings

Menu names below follow the manufacturers' manuals; firmware updates can move items slightly. After changing CAT/CI-V settings restart MorseMate's connection.

### Icom IC-7300

- MENU > SET > Connectors > CI-V > **CI-V USB Baud Rate**: 115200 (or Auto). MorseMate default baud: 115200.
- MENU > SET > Connectors > CI-V > **CI-V Address**: 94h (MorseMate default 0x94).
- MENU > SET > Connectors > CI-V > **CI-V Transceive**: ON. **CI-V USB Echo Back**: OFF.
- MENU > SET > Connectors > CI-V > **CI-V USB Port**: Unlink from [REMOTE].
- MENU > SET > Connectors > **USB AF/IF Output** > Output Select: AF; AF Output Level about 50%; AF SQL: OFF (OPEN).
- For DTR/RTS keying only: MENU > SET > Connectors > **USB SEND/Keying** > USB Keying (CW): DTR (or RTS). Native CI-V text keying (recommended) needs no setting here.
- Turn **BK-IN** on (Semi or Full) - the radio only transmits keyer text with break-in enabled.

### Icom IC-7300MK2

- Same menu structure as the IC-7300; the default **CI-V Address is B6h** (MorseMate default 0xB6).
- The USB-C connection provides virtual COM port(s) and a USB audio CODEC. Use the CI-V port as the **Primary COM port**. If you key with DTR/RTS, select the second port as **Secondary COM port** and set USB Keying (CW) to match.
- Set CI-V USB Baud Rate to 115200 and CI-V USB Echo Back to OFF.

### Yaesu FTDX10

- MENU > OPERATION SETTING > GENERAL > **CAT RATE**: 38400 bps (MorseMate default). **CAT RTS**: OFF.
- The CP2105 creates two ports: **Enhanced COM Port** = CAT (choose as Primary), **Standard COM Port** = keying/PTT (choose as Secondary for DTR/RTS keying).
- The FTDX10 CAT link uses **2 stop bits**; MorseMate sets this automatically for the FTDX10 profile.
- RADIO SETTING > MODE CW > **CW OUT LEVEL**: about 50 (USB audio level in CW mode).
- RADIO SETTING > MODE CW > **PC KEYING**: DTR or RTS only when using DTR/RTS keying; leave OFF for native text keying.
- **CW BK-IN TYPE** selects SEMI or FULL break-in in the radio menu; MorseMate's BK-IN control switches break-in on or off over CAT.
- Native text keying stores the text in message memory (KM) and plays it (KY), exactly as Hamlib does.

### Yaesu FT-710

- Uses the same CAT command set as the FTDX10. Set **CAT-1 RATE** to 38400 (or match MorseMate's baud setting; 115200 is also supported).
- Enhanced COM port = CAT (Primary), Standard COM port = keying (Secondary).
- FT-710 uses 1 stop bit. Set the CW USB audio output level and PC KEYING in the CW menu as for the FTDX10.

## How DeepCW neural decoding works

MorseMate uses the open-source **DeepCW** model by e04 (deepcw-engine). Audio is converted to a short-time Fourier transform spectrogram at 3200 Hz sample rate (256-point FFT, 48-sample hop). The spectrogram is normalised by estimating the noise floor (a Rayleigh-corrected 90th-percentile level - the *noise_q90_log1p* method) and compressed with log1p. A neural network outputs per-frame character probabilities, which a CTC decoder turns into text.

Decoding runs in overlapping windows of up to 12 seconds, stepped every second. Probabilities from overlapping windows are blended (stitched) so characters are confirmed only when they are safely inside the window. Characters still inside the last ~2 seconds are **tentative** (dimmed) and may change; **confirmed** characters are shown solid and never change.

- **Standard model** (model.onnx): sees 400–1200 Hz, tolerant of tuning errors and drift.
- **Narrow/Fast model** (model_narrow.onnx): sees only about 787–813 Hz, very fast; MorseMate shifts the marker frequency to 800 Hz, so use **Autotune** to centre the signal exactly.
- **ggmorse DSP fallback**: a Goertzel tone tracker with adaptive timing. Fastest, no neural network, best on strong clean signals.
- **Beam search** (Settings): uses CTC prefix beam search for the tentative text. Greedy decoding is used for confirmed text (as in the reference engine).

### Tuning tips for weak and fading (QSB) signals

- Click exactly on the trace, then press **Autotune** - it snaps to the spectral peak near the marker.
- Narrow the **decode bandwidth** (100–250 Hz) when other stations are close; widen it (400–800 Hz) for drifting signals.
- Keep AGC on and the RF gain moderate; avoid audio clipping (the level meter should stay below about -6 dB).
- Enable **noise reduction** (HamNoise neural CW model) for listening; send it to the decoder only if decoding improves - DeepCW already handles noise well.
- For QSB, the Standard model usually beats the Narrow model because it sees the whole passband.
- Use the radio's narrow CW filter (FIL2/FIL3) to remove strong adjacent signals before they reach the sound card.

## Rig control

- **Connect/Disconnect** opens the CAT/CI-V port. Backend **Native (pyserial)** talks to the radio directly; **Hamlib rigctld** starts the bundled Hamlib 4.7.2 rigctld.exe instead (useful if another program shares the radio).
- **VFO A/B**: the frequency display shows the active VFO; type a new frequency in kHz and press Enter to tune.
- **Mode** CW / CW-R, **Filter** FIL1/FIL2/FIL3, **WPM** (keyer speed), **BK-IN** (Off/Semi/Full on Icom; On/Off on Yaesu), **Pitch** (sidetone 400–900 Hz).
- **TX Abort (ESC)**: Icom - sends CI-V 0x17 0xFF (stop keyer); Yaesu - CAT has no keyer-stop command, so MorseMate cancels queued text and sends TX0 (text is sent in short chunks so at most a few characters follow); DTR/RTS - releases the key line instantly; Hamlib - stop_morse.

## TUNE and TEST SWR

Both buttons are in the rig strip and both **transmit**. MorseMate asks for confirmation first (this can be switched off in Settings > Radio). Put any external linear amplifier in **standby** and check that the frequency is clear. **ESC** stops either one at once.

- **TUNE** starts the radio's internal antenna tuner, exactly like the radio's own TUNE key (Icom CI-V 1C 01 02, Yaesu AC002, Hamlib TUNE). The radio chooses its own tuning power. MorseMate waits until the radio reports the tuner has finished (up to 20 s) and shows the result.
- **TEST SWR** sends a short steady carrier and reads the radio's SWR meter:
  1. saves the current mode and RF power
  2. switches to RTTY (a keyed RTTY transmitter sends a steady carrier; CW only transmits while the key is down)
  3. sets RF power to the test power (default **10 W**)
  4. transmits for the test time (default **3 s**), reading SWR about 6 times a second
  5. stops at once if SWR goes above the safety limit (default **3.0:1**)
  6. unkeys and restores your mode and RF power
- The result appears in the banner and next to the button: green below 1.5, amber below 2.5, red above.
- SWR readings come from the radio's meter (scales from Hamlib's calibration tables), so they match the radio's own display, not a precision bridge.
- Power, duration, safety limit and the confirmation prompt are in **Settings > Radio & CAT/CI-V**.

## Editing the F1-F12 macros

- Click **Edit macros...** above the macro buttons, or right-click any macro button and choose **Edit F<n> macro...**. Both open Settings on the **Macros (F1-F12)** tab.
- Select a row, then change its **button label** (up to 14 characters) and the **text sent**. Click a tag button such as {HISCALL} to insert it at the cursor. **Sends:** shows exactly what will be keyed, using the logger's current call, name and RST.
- **Reset this macro** / **Reset all 12 to defaults** restore the built-in macros. **Export...** / **Import...** save or load all 12 as a .json file, so you can keep contest and rag-chew sets.
- Click **OK** to save. The buttons update straight away.

## Macro tags

Macros are edited in Settings > Macros. Tags are replaced when the macro is sent:

| Tag | Replaced with |
|---|---|
| {MYCALL} | Your callsign |
| {MYNAME} | Your name |
| {MYQTH} | Your QTH |
| {MYGRID} | Your grid square |
| {HISCALL} | Callsign field of the logger |
| {RST} | RST sent field of the logger |
| {NAME} | Name field of the logger |
| {QTH} | QTH field of the logger |
| {EXCH} | Contest exchange from Settings |
| {RIG} | Your rig description |

Prosigns can be typed as <AR>, <SK>, <BT>, <KN>. Radios have no prosign command, so MorseMate sends <AR> as +, <BT> as = and the others as their letters.

## Keyboard shortcuts

| Key | Action |
|---|---|
| F1 | Help |
| Ctrl+F1 … Ctrl+F12 | Send macro 1–12 |
| ESC | Abort transmission now |
| Enter (TX box) | Send typed text |
| F9 | Start/stop receive |
| Ctrl+T | Autotune |
| Ctrl+L | Log QSO |
| Ctrl+S | Save RX transcript |
| Ctrl+F | Find in RX text |
| Ctrl+, | Settings |
| Right-click a macro button | Edit that macro |
| Ctrl+D | Toggle dark/light theme |

## Time zone for timestamps

- Settings > **Storage, Logging & Time** > **Timestamp time zone** sets the zone used for the timestamps in the **RX** and **TX** windows and for the second clock in the status bar.
- Type part of a city to search. For example, type **Kolkata** to get *Kolkata (India) - Asia/Kolkata (UTC+05:30)*. Choose **UTC** for normal amateur radio practice, or **System local time** to follow Windows.
- Daylight saving time is handled automatically for zones that use it (for example Europe/London, America/New_York).
- **Timestamp format**: 24-hour, 12-hour AM/PM, ISO-8601, or date + time. **Preview** shows the result.
- Untick **Timestamp transmitted text in the TX window too** if you don't want stamps on sent text.
- ADIF log times are always written in **UTC**, as the ADIF standard requires.

## The (i) information icons

Every control and every Settings option has a small **(i)** icon next to it. Rest the mouse on it to see what the control does; the explanation disappears as soon as the mouse moves away.

## ADIF logging

Fill **Call**, **RST sent/rcvd**, **Name** and **QTH** in the logger and press **Log QSO** (Ctrl+L). The QSO is appended to an ADIF 3.1 file (one file per day) in the ADIF folder chosen in Settings > Storage. Frequency and band come from the radio.

**Click-to-capture**: double-click a callsign in the RX pane to put it into Call; double-click an RST such as 599 or 5NN to put it into RST rcvd. Right-click for more options.

## Updating MorseMate

MorseMate updates come from the GitHub page **github.com/hamvu3ini/VU3INI-MorseMate**.

- Click **Updates** in the top bar (or Settings > Audio & Decoder > **Check for MorseMate updates now...**). The window shows your version, the latest version and what's new. Click **Download & install**.
  - **Installed with the Setup program:** the new installer is downloaded, its SHA-256 checksum is verified, and it runs silently over the old version. MorseMate closes and restarts by itself.
  - **Run from the source folder (Run_MorseMate.bat):** the new program files are copied in. Your .venv, settings, logs and macros are kept. Click **Restart MorseMate now**; Run_MorseMate.bat installs any new packages it needs.
  - **Git checkout:** the update is pulled with git.
- MorseMate checks once a day at start-up and shows **Update x.y.z** in the top bar when a new version exists. Nothing is installed without your OK. Turn this off in Settings > Audio & Decoder. The **Offline mode lock** blocks all network access.
- **Skip this version** hides the reminder until the next version comes out.
- Source copies can also double-click **Update_MorseMate.bat**.
- Settings, ADIF logs, transcripts and macros are stored in %APPDATA%\VU3INI MorseMate and Documents\VU3INI MorseMate, so updates never touch them.

## Troubleshooting COM and audio

- **No CI-V reply**: check the COM port, the baud rate and CI-V address in Settings, that CI-V USB Echo Back is OFF and that no other program has the port open.
- **No CAT reply (Yaesu)**: use the **Enhanced** COM port, match CAT RATE, and leave stop bits to the profile.
- **Port busy**: close WSJT-X, logging software or rigctld instances using the radio, or switch MorseMate to the Hamlib backend and share via rigctld.
- **Waterfall is empty**: select the radio's USB audio device as Input and check the Windows recording level (Sound > Recording > Properties > Levels).
- **Garbled decoding**: lower the audio level if the meter shows clipping, tune with Autotune, try the Standard model, reduce decode bandwidth.
- **GPU warning banner**: the NVIDIA GPU ran out of memory or the CUDA runtime failed; MorseMate already switched to CPU and keeps decoding. CW decoding is light, so CPU mode is fully adequate.
- **Settings and logs** are stored in %APPDATA%\VU3INI MorseMate and Documents\VU3INI MorseMate.
