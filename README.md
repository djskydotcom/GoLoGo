# GoLoGo

GoLoGo is a playful Windows logo and text-effects application built with Python and PySide6. It is designed for fast visual experimentation: make text, stack objects, import transparent images, transform the composition, and explore materials and effects without turning the workflow into a full graphics suite.

## Highlights

- Multi-object composition with independent text and image layers
- New, copy, delete, hide/show, and front/back ordering
- Multi-selection for grouped movement and geometric transforms
- Text controls for font, tracking, width, baseline, case, and styling
- Materials and effects including outlines, shadows, glow, echo, bevel, gloss, procedural edge effects, and extrusion
- Import PNG, WebP, JPG/JPEG, and BMP images as composition layers
- Adjustable canvas tone and optional grid/snap workflow
- Save editable `.gologo` projects
- Export finished compositions to PNG and SVG
- Undo/redo history

## Requirements

- Python 3
- PySide6

Install the runtime dependency:

```powershell
python -m pip install -r requirements.txt
```

Run GoLoGo:

```powershell
python GoLoGo.py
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

## Image Layers

Use **CREATE > IMG IMPORT IMAGE** to add an image to the composition. Transparent PNG and WebP files are useful for masked subjects, symbols, or artwork that needs to sit inside or alongside typography.

Image layers participate in the object stack and support positioning, scaling, ordering, visibility, copying, deletion, and geometric transforms.

## Projects and Export

Saving a `.gologo` project preserves the editable object composition. Imported image data is stored with the project so the composition does not depend on the original image remaining in the same location.

Export creates the finished visual result from the visible objects in the composition.

## Building for Windows

PyInstaller can be kept as a separate build dependency:

```powershell
python -m pip install -r requirements-build.txt
```

The Windows build can use `GoLoGo.ico` as the application icon. Build output belongs in `dist/` and temporary PyInstaller files in `build/`; both are ignored by Git.

## Performance

GoLoGo renders typography and effects as vector artwork in real time. Very long text, highly complex font outlines, or multiple stacked effects can reduce interactive performance. This is a warning rather than a restriction: GoLoGo will continue to let you work with the artwork.

## Project Files

```text
GoLoGo.py
GoLoGo.png
GoLoGo.ico
requirements.txt
requirements-build.txt
README.md
LICENSE
.gitignore
```

## Status

GoLoGo is an experimental personal creative tool. The emphasis is on playful discovery, quick composition, and keeping the interface approachable while still allowing unusual typography and logo effects.
