# Transceiver "Wolf"
DDC-DUC SDR Transceiver project https://ua3reo.ru/tag/transiver-ua3reo/

* Community telegram channel: https://t.me/TRX_Wolf
* На русском https://github.com/XGudron/UA3REO-DDC-Transceiver/blob/master/README.ru-RU.md

## Principle of operation

The RF signal is digitized by a high-speed ADC chip and fed to an FPGA processor. <br>
It performs DDC / DUC conversion (digital frequency shift down or up the spectrum) - by analogy with a direct conversion receiver. <br>
The I and Q quadrature signals from the conversions are fed to the STM32 microprocessor. <br>
It filters, (de) modulates and outputs audio to an audio codec / USB. It also handles the entire user interface. <br>
When transmitting, the process occurs in the opposite order, only at the end of the chain there is a DAC, which converts the digital signal back to analog RF. <br>

## Specifications TRX Wolf-2

* Receiving frequencies: 0 Mhz - 2700 Mhz, band filters for ham bands (23cm included)
* Transmission frequencies: 0 MHz - 2700 Mhz, amplifiers for ham bands (23cm included)
* TX power: 100W (HF), 50W+ (VHF/UHF), 15W+ (SHF)
* Two antenna inputs on HF, four for VHF/UHF/SHF/Wideband
* Automatic antenna tuner
* Modulation types (TX / RX): CW, LSB, USB, AM, FM, WFM, DIGI
* LNA, Preamplifier
* Adjustable attenuator 0-31dB
* Band pass filters
* ADC dynamic range (16 bit) ~100dB
* Supply voltage: 13.8V

## Specifications TRX Wolf-1

* Receiving frequencies: 0 MHz - 750 MHz with fading each 61.44 MHz (above 145 MHz - without input filters)
* Transmission frequencies: 0 MHz - 150 MHz with fading on 110 MHz
* TX power (QRP version): 7W+ (HF), 5W (VHF)
* TX power (QRP++ DB5AT version): 20W (HF), 7W (VHF)
* TX power (RU4PN/WF-100D version): 100W (HF), 50W+ (VHF)
* It is possible to install a VHF board from Wolf-2 to expand the VHF characteristics
* Two antenna inputs
* Modulation types (TX / RX): CW, LSB, USB, AM, FM, WFM, DIGI
* LNA, Preamplifier
* Adjustable attenuator 0-31dB
* Band pass filters
* ADC dynamic range (16 bit) ~100dB
* Supply voltage: 13.8V (overvoltage and polarity reversal protection)
* Consumption current when receiving: ~0.7A (3'2 QRP), 0.9A (7' BIG)
* Current consumption during transmission: ~2.5A+ (QRP), 15A+ (BIG)
* Support for different displays: RA8875/HX8357B/HX8357C/ST7789/ST7796S/ST7735S/ILI9341/ILI9481/ILI9486/ILI9488

## Transceiver Features

* Panorama (spectrum + waterfall) up to 384 kHz wide
* Panorama tweaks and themes
* Dual receiver (mixing A + B or A&B audio in stereo)
* Adjustable bandwidth: HPF from 0Hz to 2700Hz, LPF from 100Hz to 20kHz
* Integrated SWR/power meter
* SWR Graphs
* Spectrum analyzer
* Automatic and manual Notch filter
* Switchable AGC (AGC) with adjustable attack rate
* Range map, with the ability to automatically switch modes
* Digital Noise Reduction (DNR), Pulse Noise Reduction (NB)
* CAT virtual COM port (TS-2000 / FT-450 emulation, DTR - CW)
* USB operation (audio transmission, IQ, CAT, KEY, PTT)
* Self-control, CW gauss filter
* SSTV/RDS/CW decoder
* FT8/FT4/FT2 decoder/encoder
* RTTY/PSK31 decoder/encoder
* Sending a log of QSO and data to the log https://allqso.ru/ , https://www.wavelog.org/ and https://qso.su/
* WSPR Beacon
* VOX / USB-VOX
* Equalizer TX/RX, reverber, various DSP compressors, etc.
* SSB/FM Scanner mode, fast switching between CW signals
* Support SDHC/SDSC/SDXC memory cards up to 16Gb
* WAV files radio recording and playback, broadcast recorded message
* AGC takes into account the characteristics of human hearing (K-Weighting)
* TCXO frequency stabilization (it is possible to use an external clock source, such as GPS)
* WiFi operation: Time synchronization, external WiFi services
* Tangent support Yaesu MH-48 and MH-36
* Hardware self-testing
* CTCSS subtones, DCS codes and 1750 kHz start tone for opening repeaters
* Assistance for visually impaired operators
* Digital Pre Distortion
* CW-trainer
* Support for external PTT-sequencer control via CAT and transceiver
* Satellite trajectory and meteor shower calculation
* And other... (see menu)

### RF Parameters

Sensitivity at 10 dB SNR, LNA enabled:

* <150 MHz | -131 dBm | 63.0 nV
* 435 MHz | -121 dBm | 0.2 uV

Out-of-band emissions:

* 14 MHz -69 dBc
* 28 MHz -63 dBc
* 145 MHz -48 dBc -55 dBc

## Build

I ordered the boards in the Chinese service JLCPCB, they and their schemes are in the Scheme folder. <br>
After assembly, you need to flash FPGA and STM32 chips. <br>
If necessary, calibrate the transceiver through the appropriate menu <br>
WiFi module ESP-01 must have fresh firmware from Dropbox<br>

## Functional buttons

| Button | Short press | Long press |
|--------|-------------|------------|
| **A/B**, **XFC** | Select VFO A or B (XFC - while pressing) | Same |
| **A<>B**, **A / B** | Swap VFO A and B | Same |
| **B=A**, **A->B** | Copy active VFO to the other | Same |
| **SPLIT** | Toggle split | Same |
| **DOUBLE** | Toggle dual RX | Switch dual-RX mix: A&B stereo ↔ A+B |
| **POWER** | RF power window / menu | Toggle external PA mode |
| **CESSB** | Toggle CESSB | CESSB settings menu |
| **DPD** | Toggle digital pre-distortion | Same |
| **PRE** | Toggle LNA | Same |
| **ATT** | Toggle attenuator | Step ATT level (dB) |
| **NB** | Cycle NB: off → NB1 → NB2 → both | NB1/NB2 settings menu |
| **NOTCH** | Toggle auto notch | Manual notch |
| **DNR** | Cycle DNR type (0…3) | Same |
| **AGC** | Toggle AGC | Same |
| **FAST** | Toggle fast tuning | Same |
| **SQL** | Toggle squelch | Squelch level menu |
| **RIT** | Toggle RIT | XIT / Reset RIT |
| **XIT** | Toggle XIT | RIT / Reset XIT |
| **MONI** | Toggle self-hear | Self-hear settings for current mode |
| **VOX** | Toggle VOX | VOX settings |
| **SCAN** | Toggle scanner | Same |
| **AUTOGN** | Toggle auto RF gain | Same |
| **BANDMP** | Toggle band map | Same |
| **BAND− / BAND+** | Previous / next band | The same, but in reverse |
| **MODE− / MODE+** | Previous / next mode | The same, but in reverse |
| **FFT− / FFT+** | Narrower / wider panorama | Same |
| **HPF** | High-pass filter menu | Same |
| **BW** | RX filter bandwidth menu | Same |
| **LENS** | Toggle FFT zoom (lens) | Same |
| **FILT 1…3** | Load filter preset | Save current filters to preset |
| **BALANCE** | A/B audio balance menu | Same |
| **ANT** | Cycle TX/RX antenna | Same |
| **RXANT** | Toggle extra RX antenna (Wolf-2) | Same |
| **TUNE** | ATU enable | Tune / carrier |
| **TONE** | Zero-beat carrier TX at selected power | Same |
| **ATU RST** | Reset ATU memory for band | Same |
| **SWR** | SWR analyzer for current band | Same |
| **REPIT** | Toggle repeater mode | Repeater offset menu |
| **BREAKIN** | Toggle CW break-in (key+PTT) | CW PTT type menu |
| **SNAP < / SNAP >** | Snap frequency to grid | Auto-snap on/off |
| **M>VFO / VFO>M** | Read memory channel (MEMO mode) | Same / write channel |
| **MEMORY** | Memory channels window | Same |
| **REC** | Start/stop SD recording | Same |
| **PLAY** | Play last recording | Transmit last recording on air |
| **FILES** | SD file manager | Same |
| **SERVICE** | Services menu | Save screenshot to SD |
| **MENU** | System menu | Close all / hidden menu |
| **LOCK** | Lock front panel | Same |
| **FT8** | FT8 service | Same |
| **WPM** | CW speed menu | Same |
| **PTT OFF** | Toggle TX inhibit | Same |
| **TX** | Soft PTT | Same |
| **ACCESS** | Speak frequency and mode (TTS) | Same |
| **EQ** | TX/RX equalizer window | Same |
| **SLEEP** | LCD sleep mode | Same |
| **DXCALL** | Correspondent / QSO info window | Same (touch models) |
| **CW KEYB** | CW/RTTY/PSK message broadcast window | Same |
| **MACROS 1…8** | Run CW/SSB/RTTY/PSK macro | Edit macro; long on Macro 1 — Auto CQ toggle |
| **NONE** | Not assigned | — |

Assignments are editable in *Settings → Front buttons*.

## Settings

### Operator

* **Accessibility** - Assistance to visually impaired operators, telegraphing current transceiver parameters into the speaker when switching
* **Callsign** - Operator callsign
* **Locator** - User QTH locator
* **Operator Name** - Operator name
* **QTH xxx** - Setting the Latitude\Longitude\Altitude of your location to calculate the passage of satellites
* **Timezone** - Time zone
* **Tropo Region** - Region for tropospheric forecast https://www.dxinfocentre.com/tropo.html 
* **URSI Code** - Ionogram URSI Code https://digisonde.com/index.html#stationmap-section

### TRX Settings

* **ANT type** - Select antenna type (TX/RX or RX only)
* **Band Map** - Band Map, automatically switches mode depending on the frequency
* **Beeper** - Beep on key press
* **Channel Mode** - Channel frequency mode (for LPD/PMR and etc.)
* **Custom Transverter** - Enable external transverter on non-ham band (just offset display frequency)
* **Debug Type** - Output of debug and service information to USB / UART ports
* **Debug Console** - Display console with system debug information (copy of what is sent to debug COM port)
* **Encoder Accelerate** - Accelerate encoder on fast rates
* **ENC2 Priority enbl** - Enables the encoder priority function, which is automatically switched to after 30 seconds of inactivity
* **ENC2 Priority** - Selection of the secondary encoder priority function
* **FAN Always on** - Forced activation of the fan (for heavy operating conditions)
* **Fine RIT Tune** - Fine or coarse tuning for RIT/XIT (encoder or resistor)
* **Freq Step xxx** - Frequency step by main encoder in each mode, Hz
* **FAST Step Multiplier** - Frequency step multiplier for FAST mode
* **ENC2 Step Mult** - Frequency step multiplier for ENC2 rotation (for CW/SSB)
* **Notch Step** - Frequency step of manual notch filter
* **Full Duplex** - Full duplex RX+TX mode
* **SPLIT type** - In DX mode - the TX frequency is controlled, in the CrossBand mode synchronously for two VFOs, for Free only the RX frequency changes
* **RIT Interval** - Offset range RIT (+ -)
* **XIT Interval** - Offset range XIT (+ -)
* **Lock in IQ Mode** - Lock TRX in IQ Mode for external program
* **Transverter XXcm** - Enable external ham band transverter support
* **Wolf Interface I2C** - Connect TRX to external I2C interface device (See STUFF folder for example)

### FILTERS Settings

* **Adaptive FM Filter** - Automatic adjustment of the width of the NFM filter relative to the strength of the received signal (VHF)
* **AM/FM/CW/SSB LPF Stages** - Adjusting the slopes of the LPF filters in different modes
* **CW LPF Pass** - LPF cutoff frequency when working in CW
* **CW Gauss filter** - Use a filter with a Gaussian distribution (for CW), accepts only the peak in the center of the BW
* **CW Gauss Q** - Quality of Gauss filter
* **DC Filter RX** - Enable DC corrector filter on receive path (cuts off the constant component and part of the low frequencies)
* **DC Filter TX** - Enable DC corrector filter on transmit path (cuts off the constant component and part of the low frequencies)
* **DeEmphasis FM, us** - Setting up a filter to reduce high-frequency noise when receiving NFM/WFM
* **DIGI LPF Pass** - LPF cutoff frequency when working in DIGI
* **FM LPF Pass** - LPF cutoff frequency when working in FM
* **FM HPF Pass** - HPF cutoff frequency when working in FM
* **SSB HPF Pass** - HPF cutoff frequency when operating in SSB
* **SSB LPF Pass** - LPF cutoff frequency when operating in SSB
* **NOTCH Filter width** - Cutting width of Manual Notch filter
* **RX Filter Margin** - Filter width relative to carrier signal frequencies

### RX Settings

* **ADC Dither** - Enable ADC dither for receiving weak signals
* **ADC Driver** - Turn on the preamplifier-ADC driver
* **ADC Preamp** - Turn on the preamplifier built into the ADC
* **ADC Randomizer** - Enables ADC digital line encryption
* **AGC Gain target, LKFS** - Maximum AGC gain (Maximum volume with AGC on)
* **AGC Threshold** - Enabling the AGC opening threshold
* **Add DIGI Gain, dB** - Additional receive path gain in digital modes (DIGI, RTTY, PSK31), -100..+100 dB
* **Att step, dB** - Attenuator tuning step
* **Attenuation, dB** - Current attenuation
* **Auto Snap** - Automatically track and snap to near signal frequency (CW mode)
* **AutoGainer** - Automatic ATT / PREAMP control depending on the signal level on the ADC
* **CODEC Gain** - Adjusting AF gain in audio codec
* **Dual RX** - Activating the dual receiver
* **Dual RX Balance** - Channels balance in dual RX modes
* **Dual RX Type** - Dual receiver signal mixing type: A+B, A&B, A Only, B Only
* **Dual RX IQ** - Specifies the source (VFO) of the IQ signal to send to the USB audio card in Dual RX mode
* **DNR xxx** - Digital squelch adjustment
* **Squelch** - Enable SSB/AM/CW/FM Squelch
* **FM Demodulator** - Algorithm of FM demodulator operation
* **FM Squelch level** - FM squelch level
* **IF Gain, dB** - IF gain
* **Noise Blanker** - Activating the Surge Suppressor
* **NB Threshold** - Threshold of Noise blanker
* **Free tune** - Allows you to move the reception frequency across the spectrum without changing the center frequency of the spectrum itself
* **Center After Idle** - Center the spectrum with Free Tune active after 20 seconds of inactivity
* **RX AUDIO Mode** - Audio lines control: Stereo\Left\Right
* **RX AGC Hold time** - Time before release of AGC gain in signal peaks, ms
* **RX AGC Hold limit** - Burst limit for AGC delay time
* **RX AGC Hold step up** - AGC Delay Time Step on Peaks
* **RX AGC Hold step down** - AGC Delay Falloff Step at Peaks
* **RX AGC Max gain** - Limit of AGC gain, dB
* **RX AGC Speed** - AGC (automatic signal level control) response speed for reception (more-faster)
* **TRX Samplerate** - Max FFT/samplerate on SSB/DIGI/etc modes
* **FM Samplerate** - Max FFT/samplerate on NFM/WFM mode
* **CW Samplerate** - Max FFT/samplerate on CW mode
* **VAD SQL Threshold** - VAD voice detector threshold (noise SQL for SSB mode and SCAN mode)
* **Volume step** - AF gain step by ENC2 (X1, Lite)
* **Volume** - AF gain
* **WFM Stereo** - select WFM stereo or mono decoder
* **WFM Stereo Modulation** - Stereo FM sub-carrier level

### TX Settings

* **ADC Shutdown** - Turn off the ADC while TX
* **AGC MaxGain** - Maximum AGC gain
* **AGC Speed** - TX compressor response speed for transmission (more-faster)
* **TX AGC Clipping** - Determines whether the AGC will sharply limit the signal gain during large amplitude spikes
* **TUNER Enabled** - Turning on the antenna tuner
* **TUNER Enbl per band** - Save tuner on/off state for each band independently
* **ATU Cap** - Tuner Capacitance Combination
* **ATU Enabled** - Turning on the automatic antenna tuner
* **ATU Ind** - Combination of tuner inductances
* **ATU T** - Tuner capacitive arm position
* **ATU Mem step, kHz** - Step of saving tuner values for frequencies into memory
* **ATU AutoRun** - Automatic ATU start at high SWR
* **CESSB** - Enable controlled-envelope single-sideband modulation
* **CESSB Compress, dB** - Signal pre-amplification level before compression in CESSB
* **CTCSS Frequency** - Transmit FM CTCSS sub-tone frequency
* **DCS Code** - Transmit FM DCS (Digital Coded Squelch) code, 000 = off
* **DRV Shutdown** - Turn off the DAC driver while RX
* **EXT PA mode** - Operating mode with external amplifier, separately installed RF Gain calibrations are used
* **EXT PTT in PA mode** - Send PTT signal to External connector only in "EXT PA mode"
* **INT ATU in PA mode** - Determines whether to enable the internal tuner in "EXT PA Mode"
* **EXT ATU in PA mode** - Determines whether to block the external PA while the external ATU is being tuned
* **Input Auto Switch** - Auto input switch (PTT - mix, CAT - USB)
* **Input Type** - Select audio input (microphone, line in, USB)
* **LINE Gain** - Line input codec gain
* **MIC Boost** - +20db hardware mic amplifier
* **MIC Gain** - Microphone gain
* **MIC DSP Type** - Type of DSP processing of the microphone path: None, Downward Expander, Upward/Downward Compressor, Limiter, Noise Gate
* **MIC DSP Threshold** - Threshold of selected microphone DSP processing
* **MIC DSP Ratio** - Level of slope for selected microphone DSP processing
* **MIC Reverber** - Microphone reverberator level
* **Power for each band** - Save power settings for each band individually
* **Power for each mode** - Save power settings for each mode individually
* **RF Power** - Transmission power, %
* **RF Power ENC3 step** - Power adjustment step by encoder (Wolf-2)
* **Pwr by main ENC** - Allow power change by main encoder in TX mode
* **Repeater Mode"** -  Operation mode via repeater
* **Repeater offset, kHz** -  Transmission frequency offset in repeater mode
* **Repeater tone** - Adds 1750Hz tone at the beginning of transmission to open the repeater (in FM mode)
* **SelfHear CW** - Self-control CW Gain
* **SelfHear on SSB** - Self-monitoring for SSB/AM modes, always active for DIGI/RTTY/LOOPBACK
* **SelfHear VOICE** - Self Hearing volume at voice modes relative to the overall transceiver volume
* **SelfHear DIGI** - Self Hearing volume at DIGI modes relative to the overall transceiver volume
* **SWR Hold Peaks** - Hold the power meter at signal power peaks
* **Tune Type** - TUNE operating mode (carrier, two signal tone, multi-tone, white noise)
* **TOT, min** - Protection of the transmitter from long-term operation, automatic shutdown after time has elapsed
* **TX Inhibit** - Prohibit switching to TX
* **Use Keyer for RTTY** - Enable use of CW key (or USB-COM line of keyer) for keying in RTTY mode
* **VOX** - TX Voice activation
* **VOX Threshold, dBFS** - VOX Threshold, dBFS
* **VOX Timeout, ms** - VOX transmission delay after silence, milliseconds
* **USB VOX** - Activating TX when transmitting sound to a USB audio card

### CW Settings

* **Adaptive Line Ench** - Adaptive Line Enhancer - extracts a weak CW tone out of noise; works in CW mode, most effective at low SNR
* **Auto CW Mode** - Automatic switching to CW mode when pressing the key, or only manipulation during transmission
* **DotToDash Rate** - Keyer dash to dot length rate
* **Debounce Rate** - The response threshold of the CW key anti-bounce system relative to the dot length
* **Edges smooth, ms** - Smoothing signal edges
* **Fake Noise Floor** - Mixes weak band-limited noise (±400 Hz around CW pitch) after the AGC, creating an audible noise floor on narrow filters to ease weak-signal reception; 0 - off, then +3 dB/step from -50 dB
* **Iambic Keyer** - Enable Iambic mode keyer
* **Iambic Type** - Type of Iambic keyer (A/B)
* **Key Invert** - Invert dash/dot on key
* **Key timeout** - Time before stopping the transmission mode after releasing the key
* **Keyer** - Automatic Key
* **Keyer Memory** - Keyer memory for one symbol for transmit
* **Keyer WPM** - Key Speed, WPM
* **Mode** - Sideband Type CW-LSB / CW-USB
* **CW PTT Type** - RX/TX switch type for CW: by key or external PTT (tangent, etc.)
* **Pitch** - Detuning the receiver generator from the transmit frequency
* **Stereo** - Splitting the CW bandwidth into headphone channels (audio panorama)
* **Self Hear** - Self-control CW (key press is heard)

### Macros

* **AutoCQ Macros 1** - Auto-call CQ macro CW/SSB/RTTY at specified interval
* **CW Macros x** - Setting up macros for CW transmission
* **CW Macros x name** - Setting the CW-macro name to be displayed in the interface
* **SSB Macros x name** - Setting the SSB-macro name to be displayed in the interface

Allowed insertions in macros:

* {MYCALL} - Operator callsign
* {DXCALL} - Correspondent callsign
* {MYNAME} - Operator name
* {MYLOC} - Operator locator
* {CLRDX} - Clear correspondent callsign

### Equalizer Settings

* **Add 2nd harmonics** - Artificial addition of 2nd order harmonics to the receiver's low-frequency signal to simulate the nonlinearity of the analog path
* **Add 3rd harmonics** - Artificial addition of 3rd order harmonics to the receiver's low-frequency signal to simulate the nonlinearity of the analog path
* **Add Asymmetry** - Artificial addition of asymmetry to the receiver's low-frequency signal to simulate the nonlinearity of the analog path
* **Pseudo stereo** - RX path pseudo-stereophony mode
* **RX EQ xxx** - Receiver equalizer levels
* **MIC EQ xxx** - Microphone equalizer levels
* **EQ Q xxx** - The quality factor of each equalizer channel

### SCREEN Settings

* **Language** - Select interface language
* **AF Monitor** - Display of the AF (audio) signal in frequency and time domains under the waterfall. Off - disabled, TX Only - during transmission, Always - continuously on RX and TX
* **AF Monitor Time** - Time-domain window length for AF Monitor
* **Bottom navi buttons** - Show bottom menu navigation buttons (for 7 inch displays)
* **Color Theme** - Select colors theme (0 - black, 1 - white, 2 - black with colored frequency)
* **Dual FFT** - Splits the spectrum and waterfall into two windows: the top one shows VFO-A, the bottom one VFO-B (works with Dual RX enabled). Each window has its own BandMap, frequency labels and AGC indicator
* **DX Cluster Type** - Selecting a Data Source for a DX Cluster (RBN, DXSummit, Telnet)
* **FFT 3D Mode** - Enable FFT 3D mode (0 - disabled, 1 - lines, 2 - pixels)
* **FFT 3D Slides** - Number of 3D FFT slides to display spectrum history
* **FFT 3D X Offset** - Adjusting 3D FFT Perspective in X
* **FFT 3D Y Offset** - Adjusting 3D FFT Perspective in Y
* **FFT Automatic** - Automatic FFT scale
* **FFT Averaging** - FFT burst averaging level. Full - automatic selection of upper and lower boundaries, Half - auto lower and manual upper, No - manual setting of the range of spectrum levels. (Remember to select the correct FFT Scale Type so that your range will fit on the screen)
* **FFT Background** - Gradient FFT background
* **FFT BW Position** - Position of the receiving band on FFT/WTF (everywhere \ at the top \ at the top + lines \ top + bottom with time delay)
* **FFT BW Style** - FFT bandwidth style: high opacity, low opacity, lines
* **FFT Color** - FFT colors: 1(blue -> yellow -> red), 2(black -> yellow -> red), 3(black -> yellow -> green), 4(black -> red), 5(black -> green), 6(black -> blue), 7(black -> white)
* **FFT Compressor** - Enable FFT peak comressor
* **FFT dBm Grid** - FFT signal power grid
* **FFT DeNoise** - Spectrum and waterfall noise reduction
* **FFT DXCluster Azimuth** - Add azimuth data to DX-cluster
* **FFT DXCluster Timeout** - Timeout of DX-cluster spots in minutes
* **FFT DXCluster** - Show DXCluster info over FFT
* **FFT Cluster Mask** - Cluster spot filtering by callsign mask: * - any count of characters, ? - any one character, numbers-letters - full match. For example "?A3R*"
* **FFT Enabled** - Enable waterfall and FFT
* **FFT Freq Grid** - FFT and waterfall grids: 1(no grid), 2(fft grid), 3(fft+wtf grids), 4(wtf grid)
* **FFT Height** - FFT and waterfall proportional height
* **FFT Hold Peaks** - Show peaks on FFT spectrum
* **FFT Lens** - Enable FFT lens mode (magnify center of spectrum)
* **FFT Manual Bottom, dBm** - Bottom FFT threshold in manual mode
* **FFT Manual Top, dBm** - Top FFT threshold in manual mode
* **FFT Measurements** - Display various spectrum measurements on the waterfall (noise spectral density, SNR, etc.)
* **FFT Scale Type** - Y-axis style on FFT between signal amplitude and dBm to fit more dynamic range on screen (Useful when manually adjusting FFT range).
* **FFT Sensitivity** - Top threshold of FFT sensitivity in automatic mode (30 - scale to strongest signal)
* **FFT Speed** - FFT and waterfall speed
* **FFT Style** - FFT style: 1(gradient), 2(fill), 3(dots), 4(contour), 5(gradient + contour)
* **FFT Window** - Select FFT window function
* **LCD Brightness** - Set LCD brightness (not all lcd support)
* **LCD Sleep Timeout** - Idle time before the screen brightness decreases, sec (0 - disabled)
* **Layout Theme** - Select interface theme (0 - default)
* **S-Meter smooth** - Smoothing coefficient of the S-meter value
* **S-Meter style** - Selecting layout of the analog S-Meter
* **Show Sec VFO** - Show secondary VFO position on spectrum: Off (never), Auto (in SPLIT and Dual RX modes), Always
* **TELNET Cluster Host** - Telnet server address for DX cluster
* **TELNET Cluster Port** - Telnet server port for DX cluster
* **WOLF Cluster** - Display Wolf TRX users on spectrum and send self data
* **WOLF Cluster Models** - Enables display of user transceiver models in the wolf cluster
* **WTF Color** - Waterfall colors: 1(blue -> yellow -> red), 2(black -> yellow -> red), 3(black -> yellow -> green), 4(black -> red), 5(black -> green), 6(black -> blue), 7(black -> white)
* **WTF Moving** - Mowe waterfall with frequency changing

### Decoders
* **CW Decoder** - Software CW receive decoder
* **CW Decoder Threshold** - CW receive decoder sensivity
* **CW Multi-Decoding** - Multiple signal decoding mode in the visible bandwidth
* **FTx Auto CQ** - Automatic transition to CQ mode after FT8/FT4/FT2 communication
* **FTx Auto Frequency** - When enabled (default), switches to the standard FT8/FT4/FT2 dial frequency for the current band on decoder start; when disabled, the decoder runs on the current transceiver frequency
* **FTx Freq** - Selected transmission frequency
* **FTx Correct time** - Allows you to adjust the time on the transceiver by calculating the average deviation from the FT8/FT4/FT2 decodes
* **FTx List Sort** - Allows sorting displayed stations by distance, signal strength, or decoding order in FT8/FT4/FT2
* **FTx Show CQ** - Enables/disables the display of stations making general CQ calls in FT8/FT4/FT2
* **FTx Show Other** - Enables/disables the display of stations that are neither making general CQ calls nor calling your station in FT8/FT4/FT2
* **FTx Show Calls** - Enables/disables the display of stations calling your station in FT8/FT4/FT2
* **FTx Auto Reply** - Allows configuring the priority for automatically selecting a station to reply to when multiple stations respond to your CQ call in FT8/FT4/FT2
* **PSK31 Freq** - Carrier center frequency for PSK decoder/encoder
* **RDS Decoder** - Enable RDS Decoder for WFM mode
* **RTTY Freq** - Central frequency of RTTY decoding
* **RTTY InvertBits** - RTTY invert 0 and 1 bits
* **RTTY Shift** - RTTY carrier shifts
* **RTTY Speed** - Speed of RTTY data
* **RTTY StopBits** - RTTY Stop bits
* **SSTV Decoder** - Launching SSTV decoder (PD 50/90/120/180, Scottie 1/2, Martin 1/2)

### WIFI Settings

* **WIFI Enabled** - Enable WiFi module (need restart after enable)
* **WIFI Flash Mode** - Switch WiFi module to firmware update mode (on supported hardware)
* **WIFI Network 1/2/3** - WiFi hotspot selection
* **WIFI Network 1/2/3 Pass** - Set password for WiFi hotspot
* **WIFI NTP Server** - Selecting the NTP time synchronization server address
* **WIFI Services Host** - Selecting the Wolf server address for online services
* **AllQSO.ru** - https://allqso.ru/ web-log integration submenu (Enabled, Token, LogId)
* **Wavelog.org** - https://www.wavelog.org/ web-log integration submenu (Enabled, URL, API Key, Station ID, Radio)
* **QSO.su** - https://qso.su/ web-log integration submenu (Enabled, API Key, Station ID, Operator ID, Last QSOs view)

### SD Card

* **File Manager** - Show SD Card file manager, support WAV playback and deleting files, listening and broadcasting recordings, as well as updating firmware from a memory card
* **Profile Names** - Custom profile labels (up to 3 characters) for export/import settings, calibration and personal data buttons
* **Export Settings** - Export settings (`wolf-settings*.ini`), calibration (`wolf-calibrations*.ini`) or personal data (`wolf-personal*.ini`) to SD card
* **Import Settings** - Import settings, calibration or personal data from SD card
* **Format SD card** - Format media drive
* **Use FLASH as SD** - Use SPI FLASH as a small, slow SD card. Remember to format it before use. Not intended for audio recording.
* **USB SD Card Reader** - Enable USB SD Card reader
* **SD Test** - Memory card diagnostic service: card parameters and mount status, init command probe (CMD0/CMD8/ACMD41 etc.), CSD/CID/SD_STATUS register dump and parsing, 1 MB pattern write/read verify test, CRC/SPI/command error counters

### Satellites

* **SAT Mode** - Enable satellite mode
* **Auto Doppler** - Automatically shifts the transceiver frequency based on the calculated Doppler effect
* **Calc Pass** - Calculate future satellite passes over QTH (Local time)
* **Download TLE** - Download current satellite data
* **EME Info** - Moon position and EME path parameters for your QTH (see [EME Info](#eme-info))
* **Select SAT** - Select a satellite from the downloaded TLE file
* **Meteor Scatter** - Sky map of meteor shower radiants for meteor scatter operation (see [Meteor Scatter](#meteor-scatter))

### EME Info

Information screen for Earth-Moon-Earth (EME) operation, similar to the Astronomical Data window in WSJT-X (but slightly simplified mathematically). Calculations use the current QTH coordinates (Operator settings) and the active VFO frequency; they do not depend on the satellite selected in **Select SAT**.

* **MoonAz** - Horizontal direction to the Moon at your location, in degrees
* **MoonEl** - Vertical angle of the Moon above the horizon at your location, in degrees
* **SelfDop (Self-Doppler Shift)** - Two-way Doppler shift of your own EME echo (TX → Moon → RX)
* **Width (Doppler Spread / Libration Fading)** - The spectral broadening (fuzziness) of your returned signal caused by lunar libration
* **Delay (Round-Trip Time)** - The exact time it took for your radio wave to travel from your antenna to the moon and back
* **Dec** - Topocentric declination of the moon, in degrees
* **SunAz** - Azimuth of the Sun at your location, in degrees
* **SunEl** - Elevation of the Sun above the horizon at your location, in degrees
* **Tsky** - Estimated sky background temperature in the direction of the moon, scaled to the operating frequency (shown from 5 MHz and above)
* **Dpol** - Spatial polarization offset, in degrees; difference between your station and the DX station when **DX Call** is set and recognized
* **Dist** - Topocentric distance from your station to the moon, in km
* **Dgrd** - Estimated signal degradation in dB relative to the best possible path (moon at perigee, cold sky)

The following fields are shown **only when DX Call is set** (correspondent callsign from the **DXCALL**):

* **DX Call** - Correspondent callsign used for DX path calculations
* **DX Loc** - Maidenhead locator derived from the DX station coordinates
* **DxAz** - Azimuth to the Moon at the DX station, in degrees
* **DxEl** - Elevation of the Moon at the DX station, in degrees
* **DxDop** - One-way Doppler shift at the DX station, in Hz
* **DxWid** - Limb-to-limb Doppler spread at the DX station, in Hz
* **MNR** - Maximum non-reciprocity of the EME path in dB due to spatial polarization

### Meteor Scatter

Sky map of meteor shower radiants for Meteor Scatter operation (MSK144 and similar). The polar plot shows the sky over your QTH: zenith at the center, horizon at the rim, 30°/60° elevation rings and cardinal points. Calculations use the QTH coordinates from the Satellites settings, or the Maidenhead locator when they are empty. Shower data (activity windows, radiants, ZHR, velocity, daily radiant drift) are from the IMO working list, including the daytime radio showers that can only be observed by forward scatter.

* **Numbered markers** - Active meteor showers: green when the radiant is above the horizon and the shower is within ±3 days of its peak, dim otherwise
* **S marker** - Position of the Sun (daytime showers cluster near it)
* **A marker** - Antihelion sporadic source (~15° past the antisolar point along the ecliptic), active year-round
* **H marker** - Helion sporadic source (~30° ahead of the Sun on the ecliptic, evening sky), active year-round
* **Text list** - Name, ZHR, velocity, Az/El and peak date for each source whose radiant is above the horizon (list colors match the markers), plus the next upcoming shower

**ENC** shifts the preview time in ±1 hour steps, **ENC2** in ±1 day steps (up to ±90 days), **ENC2 click** returns to the current time. The header shows the selected date/time in local time.

### Calibration [appears by long pressing the MENU button in the settings menu]

### Calibration Bands
* **ENABLE 2200m/60m/6m/4m/FM/2m/AIR/Marine Band/70cm** - Enable hidden bands
* **NOTX xxx** - Disable TX on selected bands

### Calibration Control
* **CAT Type** - Type of CAT subsystem (FT-450 / TS-2000)
* **CAT Transverters IF** - When using a transverter, send to CAT the IF frequency or the VFO frequency
* **COM CAT DTR/RTS** - Configuring the functions of the DTR/RTS control lines of the CAT port
* **Second COM Mode** - Select the operating mode of the secondary COM port (debugging, CAT, CW/RTTY DATA, ESP module brigde)
* **SEC COM DTR/RTS** - Configuring the functions of the DTR/RTS control lines of the Debug port
* **FAN Full start** - Temperature of the PA for starting the fan at full speed
* **FAN Medium start** - Temperature of the PA for starting the fan at medium speed
* **FAN Medium stop** - Temperature of the PA for stopping the fan
* **FAN MB ---** - STM32 Temperature fan enable settings
* **FAN Medium PWM** - Adjusting the duty cycle of a PWM fan in Medium mode
* **FAN Motherboard** - Starting the fan not only by the sensor, but also by the temperature of the STM32 processor
* **IF Gain MIN/MAX** - IF Gain adjusting limits
* **Inhibit VOX Button** - Disable the hardware VOX button
* **Min Voltage protect** - Minimum supply voltage threshold, below which the protection will be triggered and the transceiver will be switched off (INA226)
* **OTA Update** - Enable OTA firmware update over WiFi

### Calibration Hardware
* **RF-Unit Type** - RF-Unit Type (QRP / BIG)
* **ADC Driver Gain** - Setting the ADC driver gain (depending on the one installed on the board), dB
* **ADC Offset** - Additional virtual offset to ADC signal
* **ALC Port Enabled** - Activation of transceiver power control by an external amplifier via the ALC line: up to 1 volt - ALC is disabled and the power set in the transceiver is used. from 1.0v to 3.0v - power adjustment from 0 to 100%
* **ALC Inverted** - Invert ALC logic (3.0v - 0%, 1.0v - 100%)
* **BPF x** - Bandpass filter parameters
* **HPF START** - HPF filter parameters
* **LPF END** - LPF filter parameters
* **DAC Dither** - Adds TPDF dither noise (~±1 LSB) before the DAC quantizer, decorrelating quantization spurs into broadband noise
* **DAC Driver Mode** - DAC Driver OPA2673 bias mode (2 = 100% bias, 1 = 75% bias, 0 = 50% bias)
* **DAC Interpolation** - Using interpolation in the first DAC frequency zone (HF)
* **DAC Rounding** - Convergent (round-half-to-even) rounding of the DAC quantizer instead of truncation
* **DS3231 RTC** - Use an external DS3231 RTC module on the I2C bus as a time source: time is loaded into the internal clock at power-on and every 2 minutes; SNTP sync and manual time setting are written back to the module
* **EXT xxx** - External port control by band (EXT3, EXT2, EXT1, EXT0) - open drain
* **External ATT** - Connecting control for an external attenuator 3-6-12 dB (Wolf-2)
* **Encoder acceleration** - The encoder acceleration on faster rotation speeds
* **Encoder debounce** - Time of debouncing contacts of the main encoder
* **Encoder invert** - Invert the rotation of the main encoder
* **Encoder on falling** - The encoder is triggered only when level A falls
* **Encoder slow rate** - Deceleration rate of the main encoder
* **Encoder2 debounce** - Time of debouncing contacts of the additional encoder
* **Encoder2 invert** - Invert the rotation of the additional encoder
* **Encoder2 on fall** - Mode of operation of the secondary encoder (some encoders skip a step or make an extra one)
* **Flash GT911** - Starting the touchpad update procedure according to LCD screen resolution
* **INA226** - Activation and calibration of the INA226 voltage/current sensor on the I2C bus
* **Invert LCD PWM** - Inverting the PWM backlight of the RA8875 screen
* **KTY81 Calibration** - Calibration of the KTY81 sensor (setting the resistance of the divider arm)
* **LCD Freq Shift** - Shift of the RA8875 screen clock PLL (pixel clock and its harmonics) to tune out LCD interference, ~9% step, range from -4 to +4
* **LCD PCLK Divider** - RA8875 screen pixel clock divider (lowers the frame rate) to tune out LCD interference
* **LCD Rotate** - Rotate screen at 180 degrees
* **LPF Timeout** - Disable TX LPF after 3 minutes of switching to RX
* **MAX ChargePump, kHz** - Maximum PWM frequency for ChargePump circuit
* **Mute AF AMP on TX** - Turn off the transceiver's low frequency amplifier during transmission (if there is no self-monitoring)
* **RTC COARSE CALIBR** - Very coarse clock crystal calibration
* **RTC FINE CALIBR** - Clock crystal calibration, one division is 0.954 ppm
* **Sequencer support** - External sequencer support (output through line EXT_TUNE)
* **Swap AF & IF** - Swap AF Gain & IF Gain resistors
* **TCXO Frequency, kHz** - Frequency adjustment of the reference oscillator
* **VCXO Correction** - Correction for main generator frequency offset
* **Touchpad flip** - Flip the touchpad operation horizontally/vertically
* **Touchpad timeout** - Minimum time between taps (protection against false trigger), ms
* **Touchpad click threshold** - Minimum time for triggering a short click, ms
* **Touchpad click timeout** - Maximum time for triggering a short click, ms
* **Touchpad hold timeout** - Time before a long press is triggered, ms
* **Touchpad swipe threshold** - Minimum distance to trigger a swipe, px
* **Touchpad Offset X/Y** - Allows you to set an offset for the touchpad's click point (when working at an angle to the screen or due to hardware issues)
* **Tangent Type** - Select tangent type
* **Transverter Offset, MHz** - Offset frequency shown on the display (for custom transverters)
* **Transverter xxx IF, MHz** - Setting the IF frequency of the transverter
* **Transverter xxx RF, MHz** - Setting the RF frequency of the transceiver to match the IF
* **Transv only TX** - Use transverter only for TX
* **VBAT Rechargable** - Enable battery charging if installed instead of the non-rechargable battery
* **VHF Mixer Board** - Enable VHF board with RF mixer support
* **VHF Mixer IF, MHz** - Select IF frequency for VHF board mixer
* **VHF Mixer Current** - Selecting the mixer current level
* **VHF TCXO, kHz** - Select TCXO frequency for VHF board
* **VHF TCXO Correction** - Correction for VHF board TCXO generator frequency offset
* **VHF Path for HF Trsv"** - Enabling the VHF path on the motherboard when using transverters with HF IF (Wolf-2)

### Calibration RF Power
* **DAC Max Boost M1/2*** - Allows the DAC to reach maximum output power in two operating modes. Mode 2 is used in the 46-65 MHz range, Mode 1 in all other ranges. Use with caution and avoid overloading the W2 VHF board / HF drivers. Do not switch when in active TX
* **Power Control** - Specifies how the DAC signal level changes when adjusting the RF Power %: changing the power or changing the signal amplitude
* **Sigmoid coeff** - Slope of the power control curve in Power Control mode = Sigmoid
* **Use Power table** - Use the correction table to accurately set the % of the maximum amplifier power, taking into account its nonlinearity (table calibration is performed in the service menu "Auto calibration" -> "Calibrate PWR %")
* **MAX Power in TUNE** - Maximum RF power in Tune mode
* **SD TX Macros Level** - Signal gain coefficient when transmitting SSB macros (percent, 1 = 100%)
* **SD TX Record Level** - Signal gain coefficient when transmitting live recordings (percent, 1 = 100%)
* **SD Input Record Level** - The recording level of your own signal on the memory card during transmission / macros SSB recording (percent, 1 = 100%)
* **SSB Power addition** - Addition of RF power in SSB power, %
* **RF GAIN xxx** - Calibration of the maximum TX output power for each range (DAC Amplitude)
* **PA RF GAIN xxx** - Analogue of RF GAIN, but for operation with an external amplifier (EXT PA Mode)

### Calibration RX
* **ATT Compensation** - Compensates the S-meter value when the ATT is turned on
* **LNA Compensation** - Compensates the S-meter value when the LNA is turned on, dBm
* **CICCOMP Shift** - Bit shift after CIC compensator
* **S METER** - S-meter calibration  (LHF 160/80, MHF 40/30/20/17, HHF 15/12/10, 6M, VHF, SHF)
* **Swap USB IQ** - Swap USB IQ output
* **Dual USB IQ** - Outputs raw IQ of both VFOs over USB instead of IQ + demodulated audio: "IQ WOLF Transceiver" device - VFO-A, "AUDIO WOLF Transceiver" device - VFO-B (with Dual RX off, both devices carry the current VFO's IQ). IQ output works only in 2x24 bit mode, it does not work in 1x16 bit mode

### Calibration TX
* **AM Modulation Index** - Set TX AM Modulation Scale
* **ATU Averaging** - The number of steps of averaging SWR values during measurements in the operation of an automatic tuner
* **FM Deviation Scale** - Set TX FM Deviation Scale
* **MAX PWR Meter** - Maximum RF power (for indication)
* **MAX RF Temp** - Maximum temperature of the PA before the protection operation
* **MAX SWR** - Maximum VSWR before protection operation
* **Max Current, Amp** - Current protection, turns off transmission when the threshold is reached
* **SWR FWD/BWD RATE** - Adjustment of the transformation ratio of the SWR meter (forward / return)
* **SWR ISO RATE** - Adjusting the compensation factor for poor isolation of a SWR meter when the forward wave leaks into the reverse
* **SWR Protector** - SWR protection mode selection: Off, low power, transmission off
* **TSignal Balance** - Sets the power balance between signals in Two signal tune mode
* **TX Start Delay** - Delay before the RF signal is applied (ms), so that the relay has time to trigger
* **TX End Delay** - Delay when switching from TX to RX (stopping the signal until the relay turns off)

### Decoder
* **FT8 Costas Treshol** -   Value from 8 to 12. Controls decoder sensitivity: the lower the value, the more sensitive the decoder
* **FT8 Sub-bin Corr** - Enables/disables fractional frequency correction for received stations
* **FT8 Noise EQ** - Enables/disables adaptive background noise equalization
* **FT8 Local Refine** - Enables/disables local time and frequency refinement of FT8 signals after an unsuccessful decoding attempt

### Calibration Reset
* **Settings reset** - Reset all settings to defaults
* **Calibrate reset** - Reset all calibrations to defaults
* **Personal reset** - Reset all personal and WiFi setitngs to defaults

### Memory Channels

* Changing names for transceiver memory channels

### Set Clock Time

* Clock setting

### DFU Mode

* Launch STM32 USB firmware update over DFU mode

### System info

* Show info about TRX

## Services

### Spectrum Analyzer

* **Spectrum START** - Start the spectrum analyzer
* **Begin, kHz** - Starting frequency of the analyzer with a step of 1 kHz
* **End, kHz** - End frequency of the analyzer in 1 kHz steps
* **Top, dBm** - Upper threshold of the graph
* **Bottom, dBm** - Lower threshold of the graph

### WSPR Beacon

* **WSPR Beacon START** - Start WSPR beacon
* **Freq offset** - Offset from center of WSPR band
* **WSPR Power, W** - Sets the target power
* **WSPR Skip Cycles** - Skipping cycles after each transmission session
* **WSPR Band xxx** - Select bands to WSPR beacon

### Efficiency

* **Cable Type** - Selecting the cable used in the antenna-feeder device
* **Cable Length** - Cable length from transceiver to antenna
* **Calc Efficiency** - Starting the efficiency calculation. To calculate, you need to turn off the tuner (to know the SWR of the antenna-feeder device) and apply the RF carrier

### DX Cluster 

* Show DX Cluster info by current band (from internet)

### WOLF Cluster 

Displays information about radio amateurs currently in the current band using "Wolf" transceivers (internet connection required)

### Propagation 

* **foF2** - Displaying the foF2 frequency map (from internet)
* **Propagation Data** - Show propagation statistics (from internet)
* **Tropo** - Show tropospheric forecast (from internet)
* **Ionogram** - * Displaying the ionogram for the selected URSI Code (from internet)
* **VOACAP Map** - HF propagation map for the current band and QTH (requires internet connection)

### DayNight Map 

* Displaying the day/night terminator on the map (from internet)

### SWR Analyzer

* Run SWR analyzer (Band SWR - on current band, HF SWR - on all HF bands, Custom SWR - in selected range)

### RDA Statistics 

* Print statistics from RDA award (from internet)

### FT2

* FT2 Receiver / transmitter (accelerated FT4, 3.75 s T/R)

### FT4

* FT4 Receiver / transmitter

### FT8

* FT8 Receiver / transmitter

### Locator Info

* Calculate distance and azimuth from QTH-locator

### Callsign Info

* Show callsign data

### Time Beacons

* List of beacons of the exact time (for adjusting the frequency of reception by carrier)

### Touchpad Test

* Touchpad test: Draws a canvas where you can test one- and two-finger taps

### Self Test

* Run hardware self diagnostic

### CW Trainer

* **Check sending skill** - Should transmission skills be checked after receiving each line?
* **CW Trainer Letters** - Letter reception training
* **CW Trainer Numbers** - Training in receiving numbers
* **CW Trainer Mixed** - Letter + number receiving training

### Auto calibration

* **Calibrate Iq mA** - Assistant for adjusting the quiescent currents of the PA driver and final stages (available when the INA226 current/voltage sensor is enabled). The transceiver goes to TX with zero output power, and the screen shows the current delta for each stage (PA Drive L/R, PA Final L/R) relative to the previous step; INA226 voltage offset and shunt can also be adjusted
* **Calibrate SWR** - Assistant in measuring SWR and power meter
* **Calibrate RF GAIN** - Assistant in adjusting RF Power output
* **Calibrate PWR %** - Assistant for setting up the correction table, for precise setting of the % output power taking into account the nonlinearity of the gain (for the Use Power table function/calibration)
* **ATU Runner** - Assistant for setting up an automatic tuner, runs through all enabled bands / sections and performs tuning
* **Pre-Distortion** - Digital pre-distortion settings

#### Pre-Distortion

* **DPD Enabled** - Activation of the digital pre-distortion system
* **DPD Calibration** - Starts DPD calibration for the current bend
* **DPD Reset** - Resets calibration coefficients for the current bend
* **Draw chart** - Display a graph of applied distortion in amplitude and phase

* The function is experimental, be sure to check your signal on the control receiver after calibration
* DPD is designed to create an artificially distorted signal that, after passing through the PA, compensates for its non-linearities. In this regard, the IMD3 and IMD5 of the final signal decrease.
* Calibration takes approximately 30 seconds
* Calibration can produce excellent results between attempts, it is always worth monitoring the result and repeating if the required parameters have not been achieved
* After resetting the coefficients, DPD has no effect, it is useful if you need to disable DPD for part of the bands, but not disable the entire system
* Do not allow high SWR and overload of the ADC during calibration. If necessary, use an attenuator and a feedback circuit from the PA output to the RX input
* If you change the PA settings (quiescent current, swing power), you must perform the calibration again
* Weak growth of IMD7 and higher orders is possible due to compensation of IMD3/5
* The result depends on the types of PA nonlinearity, on a high level of RF Gain calibrations, and on the quality of feedback (a 50db+ attenuator between the PA output and the RX input is preferable to capacitive coupling inside the transceiver)

### Web Skimmers 

* **Pskreporter** - View skimmers that have received your DIGI signal (requires internet connection)
* **ReverseBeacon** - View skimmers that have received your CW signal (requires internet connection)
* **WSPRnet** - View skimmers that have received your WSPR signal (requires internet connection)
