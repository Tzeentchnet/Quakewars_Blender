# Maps

[Back to the overview](README.md), which explains the notation.

## World geometry: `.procb`

The compiled map, `maps/<map>.procb`. Read by
[`procb.py`](../quakewars_blender/formats/procb.py).

| Type | Field | Notes |
| --- | --- | --- |
| `string` | id | `mapProcFile010` |
| `string` | keyword | `materials` |
| `i32` | material count | |
| `string[]` | materials | Surfaces refer to these by number |
| chunk[] | chunks | Up to the end of the file |

A chunk is a `string` type, an `i32` size in bytes, and that much data. The size makes it
easy to skip chunks:

| Chunk | Contents | Add-on |
| --- | --- | --- |
| `model` | Visible geometry | Read |
| `megaTextureInfo` | Extent of the megatexture | Read |
| `interAreaPortals` | Openings between areas | Skipped |
| `shadowModel` | Precomputed shadow volumes | Skipped |
| `nodes` | BSP tree | Skipped |
| `atmosLightProjection` | Sky light mask of an area | Skipped |
| `mapEnvBounds` | Where an environment cube map applies | Skipped |

### `model`

| Type | Field | Notes |
| --- | --- | --- |
| `string` | name | See below |
| `i32` | surface count | |
| `i32` | area count | |
| `i32[]` | areas | The areas that a `_lodentity_` model touches |
| surface[] | surfaces | |

| Model name | Meaning |
| --- | --- |
| `_area<n>` | World geometry of one area |
| `_lodentity_<n>` | Static models that the compiler merged into the world |
| Other | The brushes of one entity, which names the model in its `model` key. Many have no surfaces and no such entity |

Each surface:

| Type | Field | Notes |
| --- | --- | --- |
| `i32` | material | Number in the material list |
| `bool` | has colors | 1 in every file |
| `bounds` | bounds | |
| `i32` | vertex count | |
| `i32` | index count | |
| `i32` | tree node count | 0 for most surfaces |
| vertex[] | vertices | |
| `i32[]` | indices | 32-bit here, unlike in models |
| node[] | tree | Skipped by the add-on |

Each vertex writes its own element counts, so it is not the same as the
[model vertex](models.md#vertex):

| Type | Field |
| --- | --- |
| `counted f32[12]` | Position (3), texture coordinates (2), normal (3), tangent (3), bitangent sign |
| `counted u8[4]` | RGBA color, only if the surface *has colors* |

The tree speeds up culling of large surfaces. Node 0 is the root. A node is `bounds`, `i32`
first index, `i32` end index (not included) and `i32[2]` child nodes. The two children split
the parent's index range in order. A leaf has -1 for both children.

### `megaTextureInfo`

| Type | Field | Notes |
| --- | --- | --- |
| `counted f32[3]` | minimum | World space, about -16384 |
| `counted f32[3]` | maximum | World space, about 16384 |
| `i32` | width | 129 on most maps |
| `i32` | height | 129 |
| `counted f32[2][]` | grid | Texture coordinates at `width * height` points. Skipped |

The terrain surfaces have texture coordinates of their own that cover the whole
[megatexture](textures.md#megatextures-mega), so the grid is not needed to draw them.

### Skipped chunks

For other tools, these layouts account for every byte of the chunks:

* `interAreaPortals`: `i32` area count and `i32` portal count. Each portal has an `i32` point
  count, `i32[2]` areas, `i32` portal flags, `i32` unknown (possibly a distance),
  `counted f32[3]` unknown (possibly a color) and one `counted f32[3]` per point.
* `shadowModel`: `string` name, `i32` vertex count, `i32` indices without caps, `i32` indices
  without front caps, `i32` index count, `i32` cap plane bits, one `counted f32[n]` per
  vertex, then `i32` indices.
* `nodes`: `i32` count. Each node is a `counted f32[4]` plane and `i32[2]` children.
* `atmosLightProjection`: `i32` unknown, `i32` size (256), `f32[9]` matrix,
  `counted f32[6]` bounds, then `size * size` bytes.
* `mapEnvBounds`: `string` cube map name, `counted f32[3]` minimum and maximum, `i32` volume
  count. Each volume has a `counted f32[3]` minimum and maximum, `i32` plane count, and
  `counted f32[4]` planes.

## Collision models: `.cmb`

`maps/<map>.cmb` has the collision shape of the world and of every entity made from
brushes. The add-on uses it to outline triggers, ladders and play zones, whose `.procb`
models have no surfaces. Read by [`cmb.py`](../quakewars_blender/formats/cmb.py).

| Type | Field | Notes |
| --- | --- | --- |
| `string` | id | `CM` |
| `string` | version | `2.70` |
| `u32` | checksum | |
| model[] | models | Up to the end of the file |

Each model:

| Type | Field | Notes |
| --- | --- | --- |
| `string` | name | An entity names it in its `cm_model` key. Some are called `inline model`, which is not unique |
| `i32` | unknown | |
| `i32` | vertex count | |
| `f32[3][]` | vertices | Relative to the entity's origin |
| `i32` | edge count | |
| `u16[4][]` | edges | Two vertices, *internal*, and the number of polygons that use the edge. Edge 0 is a placeholder. Internal edges lie inside a flat face |
| node | tree | `i32` plane type and `f32` distance. If the type is not -1, the two child nodes follow, the first with all its children |
| `i32` | material count | |
| `string[]` | materials | |
| `i32[2]` | polygon count, edge total | |
| polygon[] | polygons | `u16` edge count, `i16` per edge (negative if reversed), `f32[4]` plane, `i16[6]` bounds, `i32` material, 28 bytes that the add-on skips |
| `i16` | end mark | -1 |
| `i32[2]` | brush count, plane total | |
| brush[] | brushes | `i32` plane count, `f32[4]` per plane, `i16[6]` bounds, `string` contents |
| `i32` | end mark | -1 |

Models under `generated/cm` use the same format for the collision shapes of props.

## Entities: `.entities`

`maps/<map>.entities` is plain text. After comments and a `Version 1` line, each entity is a
block of quoted keys and values:

```text
{
    "classname" "light"
    "name"      "light_12"
    "origin"    "1024 -512 256"
}
```

The first entity is `worldspawn`. Read by
[`entities.py`](../quakewars_blender/formats/entities.py).

`classname` names an [`entityDef` decl](decls.md#entitydef). An entity's own values win over
those of its `entityDef`. Keys ignore case.

| Key | Meaning |
| --- | --- |
| `origin` | Position |
| `rotation` | Nine numbers: the forward, left and up axes |
| `angles` | Pitch, yaw and roll in degrees. Used if there is no `rotation` |
| `angle` | Yaw. Used if there is no `angles` |
| `model` | An inline `.procb` model, a static model file, or a `model` decl |
| `cm_model` | The [collision model](#collision-models-cmb) |
| `skin`, `climate_skin_key` | [Material replacements](decls.md#skins-and-climates) |
| `anim`, `frame` | The pose of a skinned model that does not move |
| `hide` | Starts invisible |
| `atmosphereDecl` | An [`atmosphere` decl](decls.md#atmosphere-and-ambientcubemap), on entities of the class `atmosphere`. A map can have several, and the add-on shows the first |

Two kinds of entity need special care:

* If the `spawnclass` is `sdModelStatic`, the model is already part of a `_lodentity_`
  model. Placing it again would double it.
* `misc_instance_spawner` places `model_instance` many times. The keys `0 origin`,
  `0 rotation`, `1 origin`, and so on hold the places. Most trees are stored this way.

### Lights

| Key | Meaning |
| --- | --- |
| `light_origin`, `light_rotation` | Used instead of `origin` and `rotation` |
| `light_radius` | Half the size of the light's box: three numbers or one. 300 by default |
| `light_center` | Offset of the light's center inside its box |
| `light_target`, `light_right`, `light_up` | Make the light a spotlight |
| `parallel` | Directional light that comes from `light_center` |
| `texture` | Material with the light's falloff and shape |
| `_color`, `_overbright` | Color and its multiplier |
| `noshadows`, `nospecular` | Switches |

## Scattered models: `.clustb`

`stuff/<map>/stuff.clustb` holds the positions of grass, rocks and rubbish, up to about
140,000 per map. Read by [`clustb.py`](../quakewars_blender/formats/clustb.py).

The file starts with the `string` `Version 2`. Groups follow up to the end of the file:

| Type | Field | Notes |
| --- | --- | --- |
| `i32` | unknown | 1 in every file. The engines call it `numInstances`, but it is not the instance count |
| `string` | type | A `stuffType` decl |
| `f32` | scale | Not applied to the models |
| `i32` | instance count | |
| instance[] | instances | |

Each instance is 36 bytes:

| Type | Field | Notes |
| --- | --- | --- |
| `f32[3]` | origin | |
| `f32[3]` | angles | Pitch, yaw and roll in degrees |
| `f32[3]` | color | 0 to 1. Tints the diffuse texture |

A `stuffType` lists one or more models:

```text
stuffType area22/area22_grass {
    Model "stuff/area22/area22_grass01.lwo"
    Model "stuff/area22/area22_grass02.lwo"
}
```

The file does not say which one an instance uses. The game picks at random, and so does the
add-on.
