# Gate scan on measured waveforms

**<https://asumankolbasi.github.io/gate_scan/>**

For a scintillator bar read out at both ends: every stored waveform is integrated with a list of short and a list of long gates, and the neutron–gamma figure of merit is fitted for every pair of gates, per slice of energy. A second tab shows single waveforms with baseline, threshold and trigger.

The analysis runs in the browser. The files are read where they are; nothing is uploaded and nothing is installed.

## Opening data

| Source | How |
| --- | --- |
| CAEN CoMPASS (DPP-PSD), ROOT list files with waveforms | **Open folder…** and the folder of the acquisition (the one with `settings.xml` and `RAW/`). The browser may call this "upload"; nothing is sent. |
| Collaboration acquisition system, ROOT file with the trees `dta` / `dtb` | **Open file…** and the `.root` file, together with its `_dta.config` / `_dtb.config` files if they exist |
| NOVO back-end, frame files | **Open file…** and all `<name>_dma0.bin`, `<name>_dma1.bin` files of the acquisition, with `<name>_meta.json` if it exists |

Then choose the two channels of the bar, check trigger and gates, and press **Scan gates**. "Events to read" limits the scan to the first events of a large acquisition. A first scan of a few hundred thousand events takes one to two minutes.

## What is shown

- **Figure of merit** for every pair of gates, one map per energy slice. Dashed frame: best gate pair of the slice. A dot: bands not separated. A click on a cell opens its detail.
- **PSD versus energy** for the chosen gates, with the fitted bands, and the **PSD projection** of every slice with its two Gaussians.
- **Waveforms**: the two waveforms of one event, with baseline samples, threshold and trigger.
- **Download results (JSON)**: all values, fits and settings of the scan.

## Definitions

- **Event**: one record from each end of the bar that belong together in time (CoMPASS: within 20 ns; collaboration files: within 8 clock ticks). Records flagged as saturated, piled up or rejected are dropped.
- **PSD** = 1 − Q<sub>short</sub> / Q<sub>long</sub>, with the gate sums of both ends added.
- **Energy** = √(Q<sub>A</sub> · Q<sub>B</sub>) of the two ends, integrated over the longest long gate of the list, in ADC channels as in the CoMPASS energy spectrum. It is a charge; there is no calibration in keV. Where no charge scale is known (collaboration files without `.config`, back-end files) the unit is LSB·samples.
- **Figure of merit** = (μ<sub>n</sub> − μ<sub>γ</sub>) / (FWHM<sub>γ</sub> + FWHM<sub>n</sub>) of two Gaussians fitted to the PSD projection of a slice (at least 300 events).
- **Separated**: a figure of merit is given only if the histogram itself shows two peaks with a significant dip between them (at least 10 % of the lower peak and 3 standard deviations) that the fit describes. Otherwise the cell shows a dot and the projection names the reason.
- **Trigger**: found on the stored waveform, by a threshold (leading edge) or a fraction of the amplitude (constant fraction); the gates open the pre-gate before it. Charges and gates stored by the digitizer are not used.
- **Samples off by 4096 LSB**: waveforms stored by CoMPASS from a DT5730SB can contain single samples that are 4096 LSB off; they are corrected (can be switched off), and the Waveforms tab shows the stored and the corrected trace.

## Limits

- The longest gate must fit into the record after the pulse.
- Pile-up inside long gates is not removed beyond the flags of the acquisition.
- The baseline is the mean of the first samples of each record.
- The sample time of collaboration files is taken as 2 ns.
- Tried in Chrome only, with files below 2 GB.
