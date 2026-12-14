# DB DeStrobe

A gizmo for Foundry Nuke designed to smooth out jerky object or camera motion via optical flow retiming, driven by a smoothed tracking curve.

---

## Core Features

* **Speed-Only Smoothing:** <br>Eliminates stutters, jitter, and uneven movement via optical flow retiming. The tracked path is preserved exactly — only the timing changes, so the object follows the same positions but with a smoother velocity profile.
* **Partial or Full Length Smoothing:** <br>Smoothly eases in and out at the start and end of your track, making it effortless to fix a specific problematic section without visible speed jumps.
* **Reversal-Aware Strength Limit:** <br>Detects sustained direction changes and reports a safe Strength ceiling in the Info panel. Direction changes shorter than 5 frames are treated as jitter and do not limit the strength.
* **Handles Complex Motion:** <br>Reliably smooths erratic, back-and-forth, or oscillating movements without unwanted frame freezes or backwards jumps.
* **Flexible Retime Choice:** <br>Switch between **OFlow** (standard Nuke) and **Kronos** (NukeX) in a single click.
* **Curve Editor Inspection:** <br>Compare original and smoothed curves directly in the Curve Editor for clear visual feedback.

---

## Installation

1. Download the latest version from the **[Releases page](https://github.com/baramov/DB_DeStrobe/releases)**.
2. Copy the `DB_DeStrobe.gizmo` file into your `.nuke` directory or any custom plugin path defined in `init.py`.
3. Add the following command to your `menu.py` file:

```python
import nuke

toolbar = nuke.toolbar('Nodes')
dbtoolset = toolbar.addMenu('DB Toolset')
dbtoolset.addCommand("DB_DeStrobe", "nuke.createNode('DB_DeStrobe')")
```

---

## Usage

1. Connect your jerky plate to the **`image`** input.
2. Track the jerky motion using a **Tracker** node (keyframed `translate`) and connect it to the **`tracker`** input.
3. Adjust **Strength** and **Transition Ratio** to fit the motion profile. Keep Strength at or below the Suggested Strength shown in the Info panel.
4. Click **CALCULATE** to smooth the motion and apply the retime.
5. Inspect `original_curve` / `smoothed_curve` in the Curve Editor to verify the smoothing.
6. Select your preferred **Engine** (**OFlow** or **Kronos**) and fine-tune the vector and filtering parameters.

---

## Controls

### Smoothing
* **Strength** (`1–50`, default `5`) — Base radius (in frames) of the Gaussian smoothing window applied to the distance travelled over time. The full window is twice this value. Keep at or below the Suggested Strength shown in Info: a wider window spans a whole direction change, erases the natural slowdown at the turning point and makes reversals look jerky. Direction changes shorter than 5 frames count as jitter, not as reversals.
* **Transition Ratio** (`0.01–0.50`, default `0.1`) — Fraction of the track length used as an edge blend zone. Smoothing fades out over this portion at the start and end of the track so the retimed section joins the untouched footage without a visible seam. Clamped to a minimum of 2 frames.
* **CALCULATE** — Validates inputs, computes the smoothed trajectory via arc-length smoothing and monotonic lookup curve, and updates the **Info** panel.

### Retime
* **Engine** — Switches between **OFlow** and **Kronos**.
* **Vector Detail** — Controls the density of the calculated motion vector field.
* **Smoothness / Strength** — Adjusts vector field regularization (maps to *Smoothness* in OFlow and *Strength* in Kronos).
* **Filter** — Sets the pixel resampling filter (*Bilinear*, *Lanczos*, etc.).

### Info
* **Info** — Displays the detected **Input Range**, active **Smooth Range**, **Sustained Reversals**, **Motion Half-Period**, **Suggested Strength**, **Max Retime**, and **Warnings** (e.g., short tracks, unkeyed/expression-driven tracks, or mismatched track axis ranges).
* **View Curves** — Collapsible group containing keyframes for **Original Curve** and **Smoothed Curve** for direct inspection in the Curve Editor.

---

## Limitations

- Quality is bounded by optical flow. Processing a violent jump makes the retimer synthesize in-between frames; on very fast motion vectors degrade and ghosting appears. Tune the linked `Vector Detail` / `Smoothness` knobs.
- `Strength` is motion-dependent. Fast oscillation needs a low value; the Suggested Strength line in Info is the ceiling. Direction changes shorter than 5 frames are treated as jitter and do not limit it.
- Tracker `translate` must be keyframed. Expression- or link-driven tracks will trigger a warning message, and no retime curve will be generated.
- Retiming is applied strictly within the tracker's animated frame range. Frames outside this range are passed through at `1.0x` speed (`1:1`) by design.

---

## Compatibility
- Supported Versions: **Nuke 15.0 or later** *(Kronos engine requires a **NukeX** license)*.
- OS Compatibility: Windows, Linux, macOS.