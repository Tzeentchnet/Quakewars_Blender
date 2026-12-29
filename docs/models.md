# Models and animations

[Back to the overview](README.md), which explains the notation.

## Vertex

Static and skinned models share one 52-byte vertex, the engine's `idDrawVert`.

| Type | Field | Notes |
| --- | --- | --- |
| `f32[3]` | position | Model space |
| `f32[2]` | texture coordinates | T grows downward |
| `f32[3]` | normal | |
| `f32[3]` | tangent | |
| `f32` | bitangent sign | |
| `u8[4]` | color | RGBA |

## Static models: `.modelb`

Baked from LightWave, ASE and Maya files. Read by
[`modelb.py`](../quakewars_blender/formats/modelb.py).

| Type | Field | Notes |
| --- | --- | --- |
| `i32` | version | 1 |
| `bounds` | model bounds | |
| `i32` | surface count | |
| surface[] | surfaces | Up to the end of the file |

Each surface:

| Type | Field | Notes |
| --- | --- | --- |
| `bounds` | surface bounds | |
| `i32` | vertex count | |
| `i32` | index count | A multiple of 3 |
| `string` | material | |
| vertex[] | vertices | |
| `u16[]` | indices | |

## Skinned models: `.md5b`

Baked from MD5Mesh version 11. Read by [`md5b.py`](../quakewars_blender/formats/md5b.py).

| Type | Field | Notes |
| --- | --- | --- |
| `i32` | version | 1 |
| `i32` | LOD count | 1 or 2 in the game |
| `i32` | joint count | |
| joint[] | joints | Parents come before their children |
| LOD[] | levels of detail | Level 0 is the most detailed. Each is an `i32` mesh count and that many meshes |
| `bounds` | model bounds | Level 0 in the bind pose |
| `i32` | GUI surface count | 0 in most files |
| GUI surface[] | GUI surfaces | Screens on first-person models |

### Joint

| Type | Field | Notes |
| --- | --- | --- |
| `string` | name | |
| `i32` | parent | -1 for a root |
| `f32[4]` | rotation | Relative to the parent |
| `f32[3]` | translation | Relative to the parent |
| `f32` | padding | Garbage |
| `f32[12]` | inverse bind matrix | Three rows of `[R \| t]` |

The matrix takes a point from model space to joint space. It is the **inverse** of what
chaining the relative transforms from the root gives. The two agree for every joint in the
game.

### Mesh

| Type | Field | Notes |
| --- | --- | --- |
| `string` | name | Can list several source meshes, separated by commas |
| `i32[2]` | unknown | Small numbers, sometimes -1 |
| `i32` | unused | Garbage |
| `i32` | source vertex count | Repeated below. 0 without own vertices |
| `bool` | no animate | The mesh never moves with an animation |
| `bool` | shares vertices | The mesh has no vertices of its own |
| `bool` | rigid | Each vertex follows one joint |
| `string` | material | |
| `i32` | used source vertices | Mirrored copies do not count |
| `i32` | triangle count | |
| `i32` | index count | Three times the triangle count |
| `u16[]` | indices | |
| `i32` | silhouette edge count | |
| `u16[4][]` | silhouette edges | For stencil shadows: two triangles, then two vertices. The triangle count stands for "no triangle". Vertices are stored as **twice** their source vertex number |
| `u16[]` | joint offsets | One per used source vertex: 48 times its first joint. **Only without** *shares vertices* |
| `i32` | source vertex count | |
| `i32` | vertex count | Source plus mirrored vertices |
| `i32` | mirrored vertex count | |
| `i32[]` | mirrored vertices | The source vertex that each mirrored vertex copies |
| `i32` | buffer index count | Sum of the index counts of all meshes that use this vertex buffer. 0 without own vertices |
| `i32` | unknown | 0 in every file |
| `i32` | joint table size | |
| `u8[]` | joint table | Model joint numbers |
| vertex[] | vertices | In the bind pose |
| `u8[]` | influences | See below |
| `u8` | unused | Garbage |
| `i32` | unused | Garbage |

### Influences

A joint slot is **three times** an index into the mesh's joint table, because the shaders
address the joint palette in rows.

* Rigid meshes have one byte per vertex, the slot. Its weight is 1.
* Other meshes have four pairs of bytes per vertex: slot, then weight. The weights add up to
  255. Ignore the slot of a pair whose weight is 0.

### Shared vertex buffers

Only some meshes store vertices. A mesh that *shares vertices* indexes the buffer of an
earlier mesh in the same LOD that has the same material (ignoring case) **and** the same
*no animate* flag. Matching the material alone is not enough: a vehicle's body and its wheels
can use one material but keep separate buffers.

A mesh usually uses only part of a shared buffer, so the add-on removes unused vertices.

### GUI surface

A rectangle on which the game draws a display. The add-on imports its outline.

| Type | Field | Notes |
| --- | --- | --- |
| `i32` | GUI number | 0 for the entity's `gui` key, 1 for `gui2`, and so on |
| `bounds` | bounds | |
| `f32[3]` | origin | Top left corner, relative to the joint |
| `f32[9]` | axes | The whole top edge, the whole left edge downward, and the normal |
| `i32` | joint | |
| `f32[4]` | plane | |
| `i32` | triangle count | |
| `f32[8][]` | edge planes | Two planes per triangle |

### Attachment points

The format has no separate sockets. The game attaches things to ordinary joints, which
entities and vehicles name in keys such as `joint_attach`, `joint_muzzle` and `eyeJoint`.
Most of these joints have no vertices on them or on their children, and that is how the
add-on tells them apart. In the retail game this is true of 575 of the 4,834 joints that
the `model` decls use.

## Animations: `.animb`

Baked from MD5Anim. Read by [`animb.py`](../quakewars_blender/formats/animb.py).

| Type | Field | Notes |
| --- | --- | --- |
| `u8[4]` | magic | `BMNA` |
| `i32` | version | 1 |
| `i32` | frame count | |
| `i32` | frame rate | 24 for most, up to 45 |
| `i32` | length | Milliseconds: `(frames - 1) * 1000 / rate`, rounded up |
| `i32` | joint count | |
| `i32` | animated component count | Values stored per frame |
| `i32` | bounds count | Equals the frame count |
| `i16[6][]` | bounds | Minimum and maximum of each frame, in whole units |
| `i32` | joint count | Again |
| joint[] | joints | |
| `i32` | base frame joint count | Equals the joint count |
| `i16[6][]` | base frame | Rotation X, Y, Z, then translation X, Y, Z of each joint |
| `i32` | component count | Frames times animated components |
| `i16[]` | components | Frame after frame |
| `string` | name | The source file |
| `f32[3]` | total movement | From the first frame to the last |

Each joint is a `string` name, `i16` parent, `i16` component bits and `i16` first component.

### Decoding a frame

Start with the base frame. For each joint, go through its component bits from low to high.
Every set bit replaces one value with the next component of the frame, starting at the
joint's first component:

| Bit | Value |
| --- | --- |
| 1, 2, 4 | Translation X, Y, Z |
| 8, 16, 32 | Rotation X, Y, Z |

The order differs from the base frame, which stores the rotation first. The game ignores
the components of frame 0 and shows the base frame there.

Then convert the integers:

```text
translation = value / 32767 * 256
rotation    = value / 32767
rotation.w  = sqrt(abs(1 - x*x - y*y - z*z))
```

The results are relative to the parent joint, like the joints of a model. An animation
belongs to a model by joint **name**. The order and the number of joints can differ.
