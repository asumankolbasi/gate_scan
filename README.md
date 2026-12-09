# Gate scan on measured waveforms

An interface in the browser for choosing the integration gates of pulse-shape discrimination from stored waveforms: **<https://asumankolbasi.github.io/gate_scan/>**. For a scintillator bar read out at both ends, every stored pulse is integrated with each short and each long gate of two lists, and the neutron–gamma figure of merit is fitted per slice of energy. A second tab shows single waveforms with baseline, threshold and trigger.

Everything shown is computed from the stored waveforms. The charges and gates the digitizer stored are not used. "Energy" is the charge of an event in ADC channels, named as in CoMPASS; there is no energy calibration. An event is the pair of records of the two ends that belong together.

## Use

Open <https://asumankolbasi.github.io/gate_scan/>. Nothing is installed. The analysis runs inside the browser, on the computer of the user: the files are read where they are and are not uploaded; no data leave the computer. The page loads only its own code (from GitHub Pages) and Pyodide and JSROOT (from the jsDelivr network), so opening it needs a connection.

- **Open file…** shows the file dialog of the browser. Choose the `.root` file of the collaboration's acquisition system, and with it the `_dta.config` / `_dtb.config` files if they exist (without them: polarity from the data, no charge scale).
- **Open folder…** is for a CoMPASS acquisition: choose its folder, the one with `settings.xml` and `RAW/`. The browser asks whether the page may have the files of the folder, and may call that "upload"; the files are only read in place, nothing is sent.
- **Close** returns the page to its empty state.
- Tried in Chrome only, and with files below 2 GB.

This repository holds the files of that page, as a browser loads them. They are public because the page runs them in the browser; they are not offered for installation, copying or reuse. All rights reserved.

## Data that can be opened

| Source | What is opened | The two ends |
| --- | --- | --- |
| CAEN CoMPASS (DPP-PSD), ROOT list output with waveforms | the folder of an acquisition (with `settings.xml` and `RAW/`) | two channels of the board |
| Collaboration acquisition system, ROOT file with the trees `dta` / `dtb` and waveforms | the `.root` file; one tree (one digitizer) at a time | two channels of the tree |

## Left panel

1. **Acquisition.** Open file, Open folder and Close; for a file with several trees a box offers them.
2. **The two ends of the bar.** Two channels with waveforms.
3. **Trigger and gate start.** Starting values come from the settings of the acquisition and can be changed: leading edge at a threshold, or constant fraction of the amplitude; pre-gate; number of baseline samples; for CoMPASS data the correction of single samples that are off by 4096 LSB.
4. **Gates to scan.** Lists of short and long gates in ns; the defaults are cut to what fits into the record. The longest long gate also defines the energy.
5. **Energy slices.** One editable list. Empty: slices of 500 channels up to the 99 % point of the energy (CoMPASS), or five logarithmic slices between the 30 % and 99 % points (other sources).
6. **Scan.** The number of events to read: empty reads every event; a number reads only the first events and only the start of the files, for a quick look at a very large acquisition (the Waveforms tab then steps through these events only). The scan button, the size of the cache (in memory) and a button to clear it.

Times of a first scan in Chrome on the computer the page was written on: a collaboration file of 1.6 GB (255,000 events, 9 × 6 gates, five slices) 48 s; a CoMPASS acquisition of 458,000 events (two list files of 0.2 GB, 9 × 9 gates, ten slices) 90 s. Reading and integrating the waveforms is the smaller part; the rest goes into several hundred fits that run in parallel workers of the page (their number depends on gates and slices, not on the number of events). Progress is shown while it runs. The same scan again is read from the cache, which lies in memory and is gone when the page is closed.

## Tab "Gate scan"

- **Figure of merit for every pair of gates.** One map per energy slice, rows long gate, columns short gate. Dashed frame: best gate pair of the slice; a dot: bands not separated. A click selects the cell (thick frame) and opens the detail, where band positions, widths, the band ratio and the reason for a missing figure of merit are found.
- **PSD versus energy** for the selected pair of gates (linear energy axis; colour: events per bin on a logarithmic scale, with a colour bar from 1 to the fullest bin) with the fitted bands, and the **PSD projections** of the slices with their two Gaussians. The projection of the slice that was clicked is framed; hovering over a projection shows the band widths or the reason why the bands do not count as separated.
- **Download results (JSON):** all values, fits and settings of the scan, with its counts: events read, events valid with every gate, events dropped for saturation, records with a corrected sample. The field names of the file still say `pairs` for events and `light` for the energy. The page itself shows only the maps and plots.

## Tab "Waveforms"

The two waveforms of one event over the whole record, as they are integrated (baseline removed, pulse positive), with the baseline samples, the threshold or constant-fraction level, and the trigger time found on the record. Where samples were corrected, the waveform as stored is drawn behind it and the corrected samples are marked. Events are stepped through by number, previous / next (also the arrow keys) or at random, within an optional range of energy. The table gives baseline, noise, amplitude and trigger time per end, the difference of the trigger times and the energy of the event.

## Method

- **Events.** An event is a pair of records, one from each end. CoMPASS: records of the two channels within 20 ns of each other, mutually unique; records with a flag for saturation, pile-up or a fake event, and records whose stored energy is zero, are dropped. Collaboration files: time = `timestamp` + 2³¹ · `timestampExtended` + `time` in ticks, mutually unique within ± 8 ticks, `flags` = 0 at both ends; events with a sample at either end of the ADC range are dropped.
- **Pulse processing.** Baseline: mean of the first samples of the record. Trigger: first rising crossing of the threshold (leading edge), or last rising crossing of the chosen fraction of the amplitude before the peak (constant fraction), interpolated between samples. The gates open the pre-gate before the sample that follows the crossing. The trigger is found on the stored record; it is not the trigger time of the digitizer, and the constant fraction here is not the digital filter of the firmware.
- **PSD** = 1 − Q<sub>short</sub> / Q<sub>long</sub>, with the gate sums of both ends added.
- **Energy** = √(Q<sub>A</sub> · Q<sub>B</sub>), the long-gate sums of the two ends with the longest long gate of the list. It is a charge in ADC channels, not an energy in keV. It is the same for all scanned gates, so an energy slice holds the same events for all gates. Where input range and charge sensitivity are known from the settings, it is given in charge channels of the digitizer: gate sum in LSB·samples × charge of one LSB·sample ÷ charge per channel, where one LSB·sample is (input range / 2<sup>bits</sup>) / 50 Ω × sample time. For CoMPASS at 0.5 Vpp, 14 bit, 2 ns and 40 fC per channel the factor is 0.0305, which puts the axis on the channels of the CoMPASS energy spectrum within about 2 %. Otherwise the unit is LSB·samples.
- **Fit.** The PSD projection of a slice is fitted with two Gaussians; the lower band is called gamma, the upper neutron. FoM = (μ<sub>n</sub> − μ<sub>γ</sub>) / (FWHM<sub>γ</sub> + FWHM<sub>n</sub>). The fit uses bins of 0.004 over a window of 0.7 in PSD; the window is moved to the median PSD of the slice when that lies outside 0.2–0.5 (short gates of 20–30 ns give PSD values above 0.7). A slice needs 300 events.
- **Separation test.** Two Gaussians can always be laid under one peak: a flat-topped peak or a peak with a shoulder is then described as two overlapping bands with a figure of merit of 0.4–0.6. A figure of merit, band points and fit curves are therefore given only if all of this holds: (1) the smaller band holds more than 3 % of the area of the larger one and the centres are further apart than half of the smaller width; (2) the sum of the two fitted Gaussians has two peaks; (3) the histogram itself has a dip between the two bands: with sums over three bins, the lowest sum between the two peaks lies at least 10 % below the lower peak, (4) and that dip is significant, (peak − valley) / √(peak + valley) ≥ 3; (5) both fitted peaks agree in height with the peaks counted in the histogram within a factor of two, otherwise the fit does not describe the bands that are there. A Gaussian laid on a flat tail fails (3) or (4). A cell that fails shows a dot; its projection names the reason.
- **One pass for all gates.** The waveforms of a chunk are processed once; the sums of all gates are taken from one cumulative sum and one gate start. On the first chunk of every scan each gate is compared with a separate single-gate integration, and in every chunk the two reference sums are compared; a difference stops the scan.
- **Samples off by 4096 LSB (CoMPASS).** Waveforms stored by CoMPASS from a DT5730SB were found to contain single samples that are 4096 LSB (bit 12) too high or too low: at every eighth sample, in almost every pulse that crosses a multiple of 4096 LSB, while the charges integrated by the digitizer are not affected. The correction adds or removes 4096 where a sample stands 4096 ± 800 LSB from the mean of both neighbours; the downloaded results give the number of records concerned and the Waveforms tab shows the stored and the corrected trace. Files of the collaboration's acquisition system did not show this.

## Limits

- The longest gate is limited by the record: the record length minus the position of the pulse.
- Pile-up inside long gates is not removed beyond the flags of the acquisition.
- The baseline is taken from the start of each record, not from the running baseline of the firmware.
- The PSD bins of 0.004 are coarse for very narrow bands (widths near 0.005).
- The sample time of collaboration files is taken as 2 ns (500 MS/s); their configuration does not state it.
- A wide energy slice that mixes a region without separation with one that separates can come out as "not separated": the two Gaussians then describe a narrow peak on a wide base.
- Not tried: CoMPASS acquisitions with negative polarity or with several list files per channel.

## How it runs in the browser

The Python files in `py/` are run by [Pyodide](https://pyodide.org). ROOT does not run in a browser: JSROOT reads where the baskets of the trees lie, and `py/baskets.py` reads the baskets with numpy. The fits run in several workers of the page. The same analysis was run with ROOT on the same data for comparison: every count was equal, and the figures of merit agreed within 0.00002 (collaboration file; the CoMPASS acquisition at hand was a background measurement without separation). Fits that do not count as separated can differ between the two.
