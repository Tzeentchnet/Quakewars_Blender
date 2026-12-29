# Quake Wars Importer for Blender

A Blender 5.2 extension that imports **Enemy Territory: QUAKE Wars** maps, props,
models, animations and materials straight from the game's `.pk4` files.

![The Valley map imported into Blender](docs/images/map.jpg)

![Soldiers and vehicles imported with their skeletons](docs/images/models.jpg)

![A Strogg Goliath playing its imported walk animation](docs/images/walker.webp)

_Rendered in Blender from a user's own copy of the game. No game data is included
with this add-on._

## What it imports

* **Maps**: buildings, the megatexture terrain, water, distant scenery, props,
  trees, scattered grass and rocks, interior lights, the sky and the sun.
* **Static models**: any prop, building part or plant, with an optional skin.
* **Animated models**: vehicles, soldiers, weapons and deployables with their
  skeletons, vertex weights, winter or temperate paint and lower detail levels.
* **Animations**: as Blender actions, together with a model or added later. Footsteps,
  sounds and effects that the game triggers are pose markers on the action.
* **Attachment points**: where the game puts weapons, muzzle flashes, passengers and
  cameras, as a separate group of bones.
* **Materials**: diffuse, normal, specular, detail and glow textures as editable
  node setups for Eevee and Cycles.

A failed import leaves the scene as it was.

## Install

1. Get the zip from the
   [latest release](https://github.com/Tzeentchnet/Quakewars_Blender/releases/latest),
   or [build it](#development).
2. In Blender 5.2 or later, open **Edit > Preferences > Get Extensions**, open
   the menu in the top right corner, choose **Install from Disk** and pick the zip.
3. Open the add-on's preferences and set **Game Folder** to the installed game.
   Any folder that holds the `.pk4` files works too.

The add-on reads an installed game, not a setup disc or ISO. Either install the
game, or unpack its data without installing. For an Inno Setup installer such as
`qwsetup.exe`, open the ISO, and run
[innoextract](https://constexpr.org/innoextract/) 1.9 in the folder that holds the
installer and its `.bin` files:

```powershell
mkdir C:\Games\ETQW
innoextract -I app\base -d C:\Games\ETQW qwsetup.exe
```

This writes about 5 GB. Then use `C:\Games\ETQW\app` as the game folder.

## Use

Choose what to import from **File > Import > Enemy Territory: QUAKE Wars**, or from
the **Quake Wars** tab in the 3D Viewport's sidebar (press **N**). Type part of a
name in the dialog and pick from the list.

| To import | Example name | Good to know |
| --- | --- | --- |
| Map | `valley` | Takes a few seconds. The first import of a map also unpacks its textures |
| Static model | `models/vegetation/trees/ash/ash_01.lwo` | |
| Animated model | `vehicle_badger`, `models/players/gdf/soldier` | Choose which animations to load with it |
| Animation | | Select an imported armature first. Its own animations are listed first |
| Material | `models/vehicles/gdf_platypus/platypus` | Goes on the active object, if you want |

**Textures** are unpacked to the extension's own data folder, and materials link to
the files there. Set **Texture Folder** in the preferences to keep them somewhere
else, or turn on **Pack Textures** to store them in the `.blend` file.

**Terrain Texture** sets the resolution of the landscape: 4096 by default, up to
16384. The original is 32768 on most maps.

**Scale** is real-world size by default. One game unit is an inch, so a soldier is about
2.1 m tall. In the preferences you can choose **QuakeBlend** (1/32, about 23% larger) or
**Custom** instead, and each import dialog can use another value. An animation always
takes the scale of the armature you add it to.

### Animation events

The game runs commands at certain frames of an animation, like notifies in other engines.
Each one is a pose marker on the imported action, for example `footstep _right` or
`effect fx_spark spark_2`, where `spark_2` is a bone. To see them, open the Action Editor
and turn on **Marker > Show Pose Markers**.

The action's custom property `etqw_events` lists the original commands with their frame.
`begin` and `end` mean that the command runs when the animation starts or stops, not each
time it loops. Their markers are on the first and the last frame.

### Attachment points and screens

Bones that move no part of the mesh are in the armature's **Sockets** bone collection, in
their own color. Parent an object to such a bone to attach it, for example to `gun_muzzle`
or `gunner_position` on a vehicle, or to `weapon_attach` on a soldier.

First-person weapons and cockpits also get an outline for every screen that shows a game
display.

### Collections in an imported map

| Collection | Contents |
| --- | --- |
| World, Terrain, Water, Vista | Buildings, ground, water, and scenery outside the playable area |
| Props, Vegetation | Models placed in the map |
| Scatter | Grass, rocks and rubbish as Geometry Nodes instances |
| Lights | Interior lights and the sun |
| Buildable (hidden) | Objects that players construct during a match |
| Scatter Sources (hidden) | The models that Scatter copies. Do not delete it |
| Overlapping Vista (hidden) | Slipgate only, see below |
| Markers | Optional empties for spawn points, objectives and sounds, and outlines of triggers, ladders and other invisible volumes |

## Differences from the game

* Distance fog, particle effects, sounds and moving textures are not imported.
* Light strengths are matched by eye. The game's per-room ambient light is not
  imported, so some interiors look darker.
* Leaves cast shadows in Blender but not in the game, so trees look darker.
* Water and glass use simplified materials.
* First-person weapons only have the faces that the player can see.
* Slipgate places two worlds side by side. Distant scenery from one that covers the
  other goes into the hidden **Overlapping Vista** collection. The scene uses the
  desert's sky. The other skies stay in the file as unused worlds.

## Development

```powershell
pwsh ./scripts/build_extension.ps1 -BlenderExe "C:\path\to\blender.exe"
```

writes `dist/quakewars_blender-<version>.zip`.

`quakewars_blender/formats` reads the game's files with Python and NumPy and never
imports Blender. `quakewars_blender/blender` turns the results into Blender data.
[docs](docs/README.md) describes the file formats.

```powershell
pip install pytest numpy
pytest
```

Tests that need the real game or Blender are skipped unless these are set:

```powershell
$env:ETQW_DIR = "C:\Games\ETQW\app"
$env:BLENDER_EXE = "C:\path\to\blender.exe"
```

## Credits and license

Copyright (C) 2026 Quakewars_Blender Contributors

This program is free software: you can redistribute it and/or modify it under the terms
of the [GNU General Public License](LICENSE) as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
PARTICULAR PURPOSE. See the GNU General Public License for more details.

SPDX-License-Identifier: GPL-3.0-or-later

The add-on builds on the work of others:

* [glKarin/etqw](https://github.com/glKarin/etqw) (GPL), a reimplementation of the
  engine, documents the file formats. It includes Justin Marshall's megatexture
  work from DarklightNG.
* [openETQW-game](https://github.com/jm2/openETQW-game), a copy of the game SDK, shows
  how the game uses its data. No SDK code is included here.
* The add-on's structure follows QuakeBlend.

Enemy Territory: QUAKE Wars is a trademark of id Software. This project is not
affiliated with id Software or Splash Damage.
