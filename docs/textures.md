# Textures

[Back to the overview](README.md), which explains the notation.

## Image names

Materials refer to source images, or to *image programs* that combine them:

```text
textures/stone/wall_d.tga
addnormals( models/foo_local.tga, heightmap( models/foo_h.tga, 5))
```

The game does not include the source images. It has the result of each program as a DDS file
with a name made from a checksum. Handled by
[`images.py`](../quakewars_blender/formats/images.py).

### Finding the DDS file

1. Write the reference in its canonical form: lower case, forward slashes, no file
   extensions. Programs have a space after the opening parenthesis and after each comma, and
   none before the closing one:

   ```text
   addnormals( models/foo_local, heightmap( models/foo_h, 5))
   ```

2. Take the MD5 digest of that text and combine its four little-endian `u32` words with XOR.
3. The file name is the result in decimal, the letter `b`, the length of the text, and `.dds`.

The folder comes from the same text. Each `/`, `\` or `(` among the first 128 characters ends
a folder name, up to four folders. Leading spaces, commas and closing parentheses are
dropped.

| Canonical text | File below `generated/dds/` |
| --- | --- |
| `atmosphere/light_cloud01_bright` | `atmosphere/2263395795b31.dds` |
| `heightmap( textures/penta/swirl, 5)` | `heightmap/textures/penta/2549472487b35.dds` |

The file name alone is unique in the game, so the add-on ignores the folder. A few references
were hashed with their file extension, so it tries that too.

### Image programs

| Program | Arguments |
| --- | --- |
| `addnormals`, `add`, `mulalpha`, `mergealpha` | Two images |
| `heightmap` | Image, bump scale |
| `downsize` | Image, number |
| `scale` | Image, up to four factors |
| `smoothnormals`, `normalize`, `dilate`, `makealpha`, `makeintensity`, `invertalpha`, `invertcolor`, `premultiplyalpha` | One image |

`add` also accepts up to four numbers in place of the second image. The add-on never runs
these programs. It only needs their text to find the finished file. If that file is missing,
it uses the first image named in the program.

### Images without a file

Names that start with an underscore are made by the engine. The add-on replaces the constant
ones, such as `_white`, `_black` and `_flat`, with a color. Others, such as copies of the
screen, only exist while the game runs.

## DDS files

Standard DDS files with mipmaps. Three formats occur:

| Format | Used for |
| --- | --- |
| `DXT1` | Color without alpha |
| `DXT5` | Color with alpha. The alpha can be an unrelated mask |
| `ATI2` (BC5) | Normal maps |

Normal maps keep only two channels. As the add-on reads them, **green is X** and **red is Y,
pointing down**. For a common OpenGL-style normal map, use green as X, one minus red as Y,
and calculate Z.

Some images, such as cube maps and light shapes, are TGA files under their original names.

## Cube maps

The keyword before the name decides how a cube map is stored. For the usual `cubeMap`, there
are six files with the suffixes `_px`, `_nx`, `_py`, `_ny`, `_pz` and `_nz`, for example
`env/area22/admin_bunker_px.tga`.

## Megatextures: `.mega`

`megatextures/<map>_lit.mega` is one texture for the whole terrain, with the lighting baked
in. Read by [`mega.py`](../quakewars_blender/formats/mega.py).

The texture is stored at several resolutions, called levels. Each level has half the size of
the one before it, down to 2048. All levels are divided into tiles of 128 x 128 pixels.

| Type | Field | Notes |
| --- | --- | --- |
| `u8[4]` | magic | `MEGA` |
| `i32` | version | 9 in every file. The engine also accepts 8 |
| `i32` | resolution | 32768, or 16384 for `disobj_lit` |
| `i32` | compression | 1 in every file |
| `i32[levels]` | format of each level | See below |
| `i32[levels]` | largest tile of each level | In bytes, with the 3 quality bytes. Version 8 has a single value |
| tile entry[] | index | Level by level, largest first. Row by row from the top |

The number of levels is `log2(resolution / 2048) + 1`. A tile entry is a `u32` file offset and
a `u32` length. The length leaves out the 3 quality bytes in front of the tile.

| Format | Name | Contents |
| --- | --- | --- |
| 1 | RGB | Color tiles |
| 2 | RGBA | Color with alpha. Not used by the game |
| 3 | Luminance | Brightness detail to add to the next smaller level |

The maps `area22`, `outskirts`, `quarry`, `sewer` and `valley` use format 3 for their
8192 level. The add-on only decodes format 1, so it uses the 4096 level instead.

### Color tiles

A tile starts with three quality bytes, for brightness, color and alpha. The rest is the
entropy-coded data of a baseline JPEG, without any headers:

* 4:2:0 subsampling: 16 x 16 pixel blocks with four brightness and two color parts.
* The Huffman tables from Annex K of the JPEG standard.
* The quantization tables from Annex K, scaled by the quality bytes. The scale is
  `5000 / quality` below 50 and `200 - 2 * quality` from 50 on. Each value is
  `table * scale / 100`, **rounded down**, and at least 1.
* `FF` bytes are not followed by a `00` byte, as they would be in a JPEG file.
* The channels are Y, Co and Cg instead of Y, Cb and Cr:

  ```text
  co = Co - 128        r = Y + co - cg
  cg = Cg - 128        g = Y + cg
                       b = Y - co - cg
  ```

libjpeg rounds the quantization tables to the nearest value instead. At the common quality of
75, that would change the second brightness value from 5 to 6 and shift the colors slightly.

To decode quickly, the add-on does not read the blocks itself. It joins up to 511 tiles of one
column that have the same quality, adds the missing JPEG headers, and gives the result to a
normal JPEG decoder. Each tile becomes one restart interval. An Adobe marker keeps the decoder
from converting the colors.

### Luminance tiles

Format 3 tiles have brightness only: 8 x 8 blocks in rows, coded like the brightness part of a
color tile. To rebuild a tile, the engines take the matching quarter of the tile in the next
smaller level, enlarge it to 128 x 128, and add the decoded values to its Y channel.
