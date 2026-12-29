# Radio tray

A base that turns the Pi, the powered USB hub and the SDR dongles into one
unit you can pick up and move, with every cable given a place. The point of
it is the hub: lying flat it is 43 mm wide and 23 mm tall, and three dongles
standing in it with whips on top make it tip at a touch. The tray puts the
Pi beside the hub across that narrow axis and holds both in low frames on
one 193 x 186 mm plate, so the stack cannot tip and the whole thing lifts as
one piece.

`lookout-tray.scad` is the model. It is parametric: every dimension is a
named value at the top, and the `part` value picks what to render.

<p align="center">
  <img src="tray-one-piece.png" width="820" alt="The one-piece tray: a plate with the hub frame, the Pi corner brackets and two cleat posts grown out of it, the LOOKOUT mark and name on the front border, radar rings engraved across it">
  <img src="tray-assembly.png" width="820" alt="The same tray with the Pi case, the hub and three dongles with whips in place">
  <img src="tray-three-part.png" width="820" alt="The three-part build: the plate with the frame and brackets screwed on through tabs">
</p>

## Layout

The hub runs parallel to the Pi's long side, which is what keeps the plate
small. The border is an even 20 mm on the left, right and front; the back
is the cable bay.

```
   back  +------------------------------------------+
         |      cable bay:  (o)   cleat   (o)       |
         |          tie slots on the back edge      |
         |  [Pi: USB + Ethernet end]  [hub cable end]
         |  [                 ]        [           ]|
         |  [    Pi case      ] trough [  hub in a ]|
         |  [  power + HDMI   ]  for   [  pocket,  ]|
         |  [  face the trough]  cords [  dongles  ]|
         |  [                 ]        [  standing ]|
  front  +------------------------------------------+
```

- **The Pi** sits on the left, USB and Ethernet end at the back, its power
  and HDMI side facing the trough. Four low corner brackets locate the case
  and a 25 mm Velcro strap through the plate holds it down for the move.
- **The trough** is 32 mm of open plate between the Pi and the hub. The Pi's
  USB-C plug and its bend fit in it, the cord runs along it to the back
  under two tie slots, and the HDMI ports stay reachable from above. With a
  right-angle USB-C plug `trough_w` can drop to 20.
- **The hub** lies in a pocket with 3 mm walls 20 mm tall, 3 mm short of its
  top, so the button and LEDs stay clear and the hub lifts out through a
  finger notch on the trough side. Both end walls are open above a 5 mm
  sill, between 4 mm corner stubs, because the host cable leaves the hub
  near one long edge and the power jack sits near the other: nothing in the
  end wall can be in their way. The sill is what stops the hub sliding out.
  The hub goes in either way round; put the cable end at the back. The
  dongles stand in their sockets as they do on a desk; the plate keeps the
  stack from tipping.
- **The cable bay** is the strip behind both boxes. The two posts in it are
  a cleat: the hub's host cable comes out of its notch, figure-eights round
  the posts to shed its slack (each turn takes about 13 cm), and enters the
  Pi's USB 3 port from behind. The lips on the posts stop the turns riding
  off. The hub's power cord comes out of the same notch. Both cords and the
  Pi's power cord leave the tray through the two tie slots on the back edge
  as one bundle, so one tie holds the lot and nothing can snag when the
  tray is carried. Set `cleat = false` to leave the posts off.

## Two ways to print it

The same file produces either build; the `part` value chooses.

**One piece** (`part = "tray"`): the hub frame and the Pi brackets grow
straight out of the plate. One print, nothing to assemble, no screws and no
holes. It is 193 x 186 x 30 mm, so it still fits a 220 mm bed, and it prints
flat with no supports: the plate first, then the walls rising from it.

**Three parts** (`part = "base"`, `"hub_cradle"`, `"pi_fence"`): the plate
on its own with countersunk holes from below, and the frame and brackets
with 4 mm screw tabs. Ten M4 screws, self-tapping into the printed tabs, or
bolts with nuts. This is the build for a plywood or acrylic plate: cut it
from the template and print only the frame and brackets.

| Part | Size | Notes |
| --- | --- | --- |
| `tray` | 193 x 186 x 30 mm | The one-piece build. |
| `base` | 193 x 186 x 6 mm, posts to 30 mm | The three-part plate: cleat posts, countersunk screw holes, strap and tie slots, recesses for stick-on feet. |
| `hub_cradle` | 53 x 138 x 20 mm with tabs | A frame with no floor; the hub sits on the plate inside it. |
| `pi_fence` | four brackets, 8 mm tall | Short legs so no port is covered. |
| `template` | 2D | The three-part plate's outline with every hole, for cutting it from 6 mm plywood or 1/4 in acrylic. The cleat posts then need to be screwed on or left off. |

`one_piece` only decides which build the assembly preview shows.

### The collar option

`collar = true` adds a plate with one hole per port, 30 mm up the dongle
bodies, carried on two end towers (`outer_wall = true` adds a full-height
outer wall with a 40 mm fan opening, `fan_mount`). It moves a knock on a
whip into the frame instead of the USB socket and keeps the dongles
parallel. We do not use it: the sockets hold the dongles well enough, and
the collar hides the per-port LEDs and makes the cradle a 61 mm box. It is
there for dongles or whips that need it. With it on, `hub_port_pitch`,
`hub_port_first` and `hub_port_y` place the holes and must be measured, and
`part = "collar"` exports the plate.

## Engravings

The plate carries the board's own markings, all behind the `decor` switch
and each with its own value at the top of the file:

- **The logo**, raised 1 mm on the front border: the radar-scope mark from
  `board/static/brand/mark.svg`, drawn from the same circles and sweep, and
  beside it the LOOKOUT wordmark from `docs/images/banner.svg`, bold
  capitals tracked wide, in Liberation Sans Bold. OpenSCAD bundles the
  Liberation fonts, so the file renders the same on any machine.
- **Name and year** (`name_text`), engraved at the right end of the front
  border.
- **Range rings and bearing lines**, engraved 0.8 mm, centred on the hub and
  sweeping across every part of the plate that nothing sits on: the left
  border, the trough, the cable bay and the right border. They stop at the
  mounting footprints, so every part still sits on a flat surface.
- **The repository address**, engraved up the right border.
- **The frequencies** our three dongles listen to, engraved along the
  cradle's outer wall (`wall_text`; set it to your own bands or to `""`).
- **The attribution** underneath, mirrored so it reads when the tray is
  turned over: name and year on one line, the repository address on the
  other, under the cable bay where no slot or screw hole crosses the lines.

Engravings are 0.8 mm deep and the raised work 1 mm high, four or five
layers at 0.2 mm, which a 0.4 mm nozzle reproduces cleanly. The engraved
text is Liberation Mono Bold at 4 to 6 mm so no stroke is thinner than the
nozzle. Set `decor = false` for a plain tray.

**One colour is fine.** The depths are chosen so everything reads by shadow
alone. If you want two tones from a single-extruder printer, add filament
changes in the slicer: at Z = 5.2 mm switch to the second colour, so the top
four layers of the plate print in it and every engraving shows the first
colour at its floor; at Z = 6.0 mm switch back, so the raised mark, wordmark
and cleat posts come out in the first colour again. The Ender-3 V3 SE pauses
for this through Creality Print's "add filament change" at a layer.

## Measure first

The hub and the Pi case in the file are our own parts, measured to the
nearest 1/16 in (hub 1 3/4 x 4 5/16 x 15/16 in, case 2 7/16 x 3 11/16 x
1 1/4 in, width by length by height). If yours are the same models the
defaults fit; otherwise check these:

| Value | What to measure |
| --- | --- |
| `hub_len`, `hub_w`, `hub_h` | The hub lying flat, ports up. The pocket is 1 mm bigger each way. |
| `cable_end_sill` | Must clear the bottom of the power plug's body and the host cable's strain relief where they meet the hub's end face. 5 mm clears a jack centred on a 23 mm hub; lower it if yours sits low. |
| `pi_len`, `pi_w`, `pi_h` | The CanaKit case, lid on. |
| `pocket_h` | Keep it under `hub_h`. 20 against a 23 mm hub leaves the top edge proud for lifting. |

The dongle and port values only matter with the collar on. The model echoes
the plate and cradle sizes each time it renders.

## Files in `stl/`

Ready to slice, both builds, exported from the values above. Every file fits
a 220 x 220 mm bed (Creality Ender-3 V3 SE and similar):

| File | Build | Size on the bed | Print as |
| --- | --- | --- | --- |
| `lookout-tray-one-piece.stl` | one piece | 193 x 186 x 30 mm | Flat, as exported. No supports: the countersinks are gone, the cleat posts' lips are a 2 mm 45 degree flare, the walls rise straight up. |
| `lookout-tray-base.stl` | three parts | 193 x 186 x 30 mm | Flat, as exported. The countersinks are on the underside and their 45 degree cones print without support. |
| `lookout-tray-hub-cradle.stl` | three parts | 53 x 138 x 20 mm | As exported. No overhangs. |
| `lookout-tray-pi-brackets.stl` | three parts | four brackets in one file | As exported. |
| `lookout-tray-preview.stl`, `lookout-tray-preview.3mf` | | the one-piece tray with stand-ins for the Pi case, hub, dongles and whips | Not for printing. Open either in your slicer (Creality Print, Cura, PrusaSlicer, Bambu Studio all open STL and 3MF) to turn the design round and look at it. |
| `lookout-tray-plate-template.dxf` | three parts | the plate outline with every hole | For cutting the plate from plywood or acrylic. |

If you change a value in the `.scad`, re-export (below); the STL files do
not update themselves.

### Slicer settings

PLA is the right material: nothing on the tray gets warm, and PLA holds the
lettering better than PETG. For an Ender-3 V3 SE (PEI bed, Sprite direct
drive) in Creality Print or Cura:

| Setting | Value | Why |
| --- | --- | --- |
| Nozzle | 205 C, first layer 210 C | Creality Hyper PLA likes 215 to 220 C. |
| Bed | 60 C | PLA holds on the PEI sheet at 60 C with no glue; wipe it with isopropyl first. |
| Layer height | 0.2 mm, first layer too | The engravings are 0.8 mm and the relief 1.0 mm, sized as whole layers. |
| Top and bottom solid layers | 5 or more each | The rings and text are cut 0.8 mm into both faces; fewer layers and their floors land on infill. |
| Walls | 4 | A stiff plate, solid cradle walls and cleat posts. |
| Infill | 25 to 30 %, gyroid or grid | |
| Speed | 120 mm/s outer walls, 60 mm/s first layer | Slower than the printer can go; the lettering comes out cleaner. |
| Cooling | 100 % from layer 3 | Helps the post lips and the countersink cones. |
| Retraction | 0.8 mm at 40 mm/s | Direct drive; stops strings between the raised letters. |
| Elephant's foot compensation | 0.15 mm | Keeps the underside text and the countersinks sharp. |
| Supports | none | Nothing overhangs past 45 degrees. |
| Adhesion | skirt | |
| Z seam | rear | Off the front border where the mark and wordmark are. |

Ironing on the top surface is optional and worth the twenty minutes: the
plate between the engravings comes out smooth and the raised letters stand
out more.

## Render and export

OpenSCAD, from the command line (the app's File menu does the same). Use a
development snapshot from https://openscad.org/downloads.html; the 2021
release predates the Manifold engine and takes minutes on the plate.

```bash
OS=/path/to/OpenSCAD.app/Contents/MacOS/OpenSCAD   # Linux: openscad
$OS -o tray-assembly.png -D 'part="assembly"' --autocenter --viewall lookout-tray.scad
$OS --export-format binstl -o stl/lookout-tray-one-piece.stl  -D 'part="tray"'       lookout-tray.scad
$OS --export-format binstl -o stl/lookout-tray-base.stl       -D 'part="base"'       lookout-tray.scad
$OS --export-format binstl -o stl/lookout-tray-hub-cradle.stl -D 'part="hub_cradle"' lookout-tray.scad
$OS --export-format binstl -o stl/lookout-tray-pi-brackets.stl -D 'part="pi_fence"'  lookout-tray.scad
$OS -o stl/lookout-tray-plate-template.dxf -D 'part="template"' lookout-tray.scad   # for a plywood plate
```

## Heat

NESDR SMArt bodies at 116 to 117 F (47 C) under the two wide-band decoders
and 99 F under the EOT decoder are within what these dongles do: the
aluminium shell is the heat sink, and a wide-band decoder works the
RTL2832U harder than a narrow one. Two of them touching, though, was the
lead suspect in the Mac hangs of December 2026, so keep air between them:

- **Three dongles in four ports.** Put the two VHF receivers, the hot pair,
  in ports 1 and 4, the UHF in port 2, and leave port 3 empty. The hot pair
  then sit three ports apart and the cooler UHF dongle is the only neighbour
  either one has. Neighbours stand about 5 mm apart.
- **Nothing encloses the dongles.** The pocket stops 3 mm below the hub's
  top; above that the dongles stand in open air on all sides.
- Real separation, for heat and for antenna coupling, means taking a dongle
  off the hub face on a short USB 3 extension lead into its own saddle. That
  is not modelled here.
