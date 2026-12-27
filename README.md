# GoLoGo 0.0.8

<img width="1474" height="932" alt="image" src="https://github.com/user-attachments/assets/982f6e8b-dc95-4a70-a905-0084284d3b57" />


GoLoGo is a playful Windows logo and text-effects application built with Python and PySide6. It is designed for fast visual experimentation: make text, stack objects, import transparent images, transform the composition, and explore materials and effects without turning the workflow into a full graphics suite.

## What's New in 0.0.8

- Faster multi-layer rendering through cached effect geometry, plus deduplicated image data in history and project files.
- Keyboard shortcuts, an expandable shortcut guide, object renaming, recent projects, and automatic recovery checkpoints.
- Canvas navigation, font refresh and temporary font loading, export preview/crop, JPEG export, and cancellable background encoding.
- Layered Photoshop import and export, with warnings for unsupported import features.
- Fire, electricity, smoke, glass, and balloon effects, plus starter and custom effect presets.
- Regression tests for project, image, history, export, and import workflows.

## Highlights

- Multi-object composition with independent text and image layers
- New, copy, delete, hide/show, and front/back ordering
- Multi-selection for grouped movement and geometric transforms
- Text controls for font, tracking, width, baseline, case, and styling
- Materials and effects including outlines, shadows, glow, echo, bevel, gloss, fire, electricity, smoke, glass, balloon, procedural edge effects, and extrusion
- Import PNG, WebP, JPG/JPEG, BMP, and layered PSD/PSB artwork
- Apply starter effect presets and save custom effect combinations
- Adjustable canvas tone and optional grid/snap workflow
- Save editable `.gologo` projects
- Export PNG, JPEG, flattened SVG, and layered Photoshop PSD
- Canvas navigator, export preview/crop, and expandable shortcut guide
- Undo/redo history

## Requirements

- Python 3 and PySide6
- Python 3.11 or newer and psd-tools 1.29 or newer for Photoshop import and export

Install the runtime dependencies:

```powershell
python -m pip install -r requirements.txt
```

Run GoLoGo:

```powershell
python gologo.py
```

## Controls

- **Mouse wheel**: zoom the canvas view
- **Ctrl + mouse wheel**: scale the active object
- **Left drag**: move the active object or selected group
- **Shift + left drag**: constrain movement to an axis
- **Right drag**: rotate
- **Ctrl + right drag**: skew
- **Alt + left drag**: 3D Plane Turn (rotate the selected artwork as a rigid plane in 3D)
- **Alt + right drag**: Quad Warp (flexible four-corner deformation)
- **Ctrl + Alt + right drag**: extrusion on the active text object
- **Ctrl + Alt + Shift + right drag**: extrusion taper on the active text object
- **Middle click**: reset the active object's geometric transform

The **OBJECTS** stack is the authority for selection. Ctrl-select additional objects there to build a temporary multi-selection. The primary active object remains the object controlled by the right-side inspector.

When the canvas or object stack has focus, **Ctrl+C** and **Ctrl+V** copy and paste the selected objects, **Delete** deletes the active object, and **Ctrl+Z** / **Ctrl+Y** undo and redo. Text fields retain their normal editing shortcuts. Use **RENAME** in the object stack to give a layer a custom name.

**Ctrl+S** saves, **Ctrl+Shift+S** saves as, and **Ctrl+O** opens a project. The project panel also lists the ten most recently opened or saved projects.

Double-click the bottom shortcut hint, or click **SHORTCUTS**, to open the scrollable guide to the application's keyboard and mouse controls. Expand **NAVIGATOR** and click or drag on its overview to pan the canvas. The font explorer's **CANCEL** button restores the original font.

Use **REFRESH FONTS** in the TYPE inspector, Font Explorer, or Glyph Lab to reload the fonts currently known to Qt. If a newly installed font is still missing, use **ADD FONT FILE** to load its TTF, OTF, TTC, or OTC file without restarting. Added files are available only for the current GoLoGo session; install the font in Windows for use after restarting.

## Image Layers

Use **CREATE > IMG IMPORT IMAGE** to add an image to the composition. Transparent PNG and WebP files are useful for masked subjects, symbols, or artwork that needs to sit inside or alongside typography.

Image layers participate in the object stack and support positioning, scaling, ordering, visibility, copying, deletion, and geometric transforms.

Use **CREATE > PSD IMPORT LAYERS** to add Photoshop layers to the current project. Layers are imported as raster images, retaining their stacking order, positions, names, visibility, and layer opacity; the Photoshop canvas is centered on the GoLoGo canvas. Groups become named individual layers. Unsupported masks, clipping, adjustment layers, Photoshop layer effects, and blend modes may change the result, and an import warning identifies detected limitations. Group opacity is approximated per layer. CMYK and higher-bit-depth files may lose transparency or precision. PSD import runs in the background and can be cancelled between layers.

## Effect Presets

Open **FUN > EFFECT PRESETS** to apply a starter look or save and delete your own. A preset replaces the selected text object's material and effect settings while keeping its text, font, and geometry. Applying a preset is undoable. Custom presets are stored in the user's local GoLoGo settings, not inside individual projects.

## Projects and Export

Saving a `.gologo` project preserves the editable object composition. Imported image data is stored with the project so the composition does not depend on the original image remaining in the same location.

Repeated image layers share one embedded image asset in saved projects. Older projects can still be opened; projects saved in the newer asset format may not open in older GoLoGo builds.

Unsaved artwork is checkpointed every five minutes in the user's local GoLoGo application-data directory. After an unexpected exit, the next launch offers to recover a checkpoint. Declining leaves it on disk for a later launch; saving or deliberately closing a recovered project removes its active checkpoint.

Use **PREVIEW / CROP** to drag a crop rectangle or enter canvas-pixel coordinates; **FULL CANVAS** resets it. The crop applies to all export formats, and **TRIM EDGES** can further trim transparent margins. For PSD, trimming includes hidden layers so their artwork is not lost.

PNG preserves transparency. JPEG uses a background color selected at export time, initially white. SVG is flattened artwork containing an embedded PNG, not editable vector paths. PSD contains a separate rasterized layer for each object, including hidden objects as hidden layers; text and effects are not independently editable. PSD export has been checked with psd-tools and Pillow, not Photoshop itself.

Scene rendering runs on the UI thread and cannot be cancelled; trimming and encoding run in the background and can be cancelled before the destination is replaced. Cancellation during encoding takes effect after encoding finishes. Large PSD exports may need a smaller crop or export scale.

## Building for Windows

PyInstaller can be kept as a separate build dependency:

```powershell
python -m pip install pyinstaller
python -m PyInstaller GoLoGo.spec
```

The build produces `dist\GoLoGo-0.0.8.exe` and uses `GoLoGo.ico` as its icon. Build output and temporary PyInstaller files are ignored by Git.

## Performance

GoLoGo renders typography and effects as vector artwork in real time. Very long text, highly complex font outlines, or multiple stacked effects can reduce interactive performance. This is a warning rather than a restriction: GoLoGo will continue to let you work with the artwork.

## Tests

Run the headless regression tests with:

```powershell
python -m unittest -v test_gologo
```

## Project Files

```text
gologo.py
gologo.png
GoLoGo.ico
Requirements.txt
test_gologo.py
GoLoGo.spec
README.md
.gitignore
```

## Status

GoLoGo is an experimental personal creative tool. The emphasis is on playful discovery, quick composition, and keeping the interface approachable while still allowing unusual typography and logo effects.
