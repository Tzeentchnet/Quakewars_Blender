# File formats

These pages describe the Enemy Territory: QUAKE Wars files that the add-on reads, for
anyone who works on the importer or writes another tool for the game.

| Page | Formats |
| --- | --- |
| [Maps](maps.md) | `.procb` world geometry, `.entities`, `.cmb` collision models, `.clustb` scattered models |
| [Models and animations](models.md) | `.modelb` static models, `.md5b` skinned models, `.animb` animations |
| [Textures](textures.md) | `.dds` images and their hashed names, cube maps, `.mega` megatextures |
| [Decls](decls.md) | `.declb` compiled definitions, `globaltokens.cacheb`, and the decls the add-on uses |

## Where the files are

The game's data is in the `base` folder of an installation. Most of it is packed in `.pk4`
files, which are ordinary zip archives. Megatextures are loose files.

Paths ignore case and use forward slashes. When a file exists more than once, the last
archive in alphabetical order wins, and a loose file wins over every archive.

The game ships compiled versions of its source assets. Definitions still use the source
names, so a reader has to translate them:

| Referenced as | Stored as | Files in version 1.5 |
| --- | --- | --- |
| `models/foo.lwo`, `.ase` | `generated/modelb/models/foo.modelb` | 1077 |
| `models/foo.md5mesh` | `generated/md5binary/models/foo.md5b` | 151 |
| `models/foo.md5anim` | `generated/animb/models/foo.animb` | 1628 |
| An image or image program | `generated/dds/<folders>/<hash>b<length>.dds` | 3352 |
| A decl, by type and name | An entry in `generated/declb/**/*b` | 14,322 decls in 1092 files |
| Map `valley` | `maps/valley.procb`, `maps/valley.entities`, `maps/valley.cmb` | 12 maps |
| Scattered models of `valley` | `stuff/valley/stuff.clustb` | 12 |
| `valley_lit.mega` | `megatextures/valley_lit.mega` (loose) | 13 |

## How a map import uses them

1. `maps/<map>.procb` holds the terrain, the buildings and the models that the map compiler
   built from brushes.
2. `maps/<map>.entities` places props, lights and vegetation. Each entity takes default
   values from an `entityDef` decl.
3. Entity models are inline models from the `.procb`, static models, or `model` decls that
   name a skinned mesh and its animations.
4. `maps/<map>.cmb` holds the shapes of triggers and other volumes that are never drawn.
5. `stuff/<map>/stuff.clustb` adds grass and rocks. `stuffType` decls name their models.
6. Every surface names a `material` decl. Its stages name images, which are DDS files, or a
   megatexture for the terrain.
7. An `atmosphere` decl sets the sun, the fog color and the sky.

## Conventions

These apply to every binary format unless its page says otherwise.

| Notation | Meaning |
| --- | --- |
| `i16`, `i32`, `u8`, `u16`, `u32`, `f32` | Little-endian numbers |
| `bool` | One byte, 0 or 1 |
| `string` | `i32` length, then that many Latin-1 bytes, without a terminator |
| `T[n]` | `n` values in a row, without padding |
| `counted f32[n]` | `i32` with the value `n`, then `n` floats |
| `bounds` | `f32[3]` minimum, then `f32[3]` maximum |

**Axes.** Right-handed with Z up. An entity that is not rotated faces +X, and its left is
+Y.

**Units.** One unit is an inch. The game's scripts convert to metres with
`InchesToMetres( value )`, which multiplies by 0.0254. A soldier is about 82 units tall.

**Triangles** are lists of three indices, clockwise when seen from the front. Blender and
OpenGL expect the opposite order.

**Texture coordinates** start at the top left, with T growing downward.

**Quaternions** are stored as X, Y, Z, W for row vectors, as in all id Tech 4 games. For
the usual column-vector math, negate X, Y and Z.

**Unused fields.** The original tools wrote some variables without setting them, so fields
marked *garbage* can hold anything. Do not validate them.

## Where this comes from

The layouts were worked out from the credited projects, the game SDK's animation and lexer
code, and the game files. Statements such as "in every file" were checked against all files
of a retail copy of version 1.5. *Unknown* means that the add-on skips the field and that
its purpose has not been confirmed.

The parsers are in [`quakewars_blender/formats`](../quakewars_blender/formats) and run
without Blender. [`tests/test_game_data.py`](../tests/test_game_data.py) runs them on an
installed game.
