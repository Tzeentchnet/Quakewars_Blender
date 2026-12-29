# Decls

[Back to the overview](README.md), which explains the notation.

Decls are named definitions: materials, entity types, skins, sounds and so on. id Tech 4 games
keep them as text files. Quake Wars compiles them to tokens. Read by
[`decl.py`](../quakewars_blender/formats/decl.py).

## Compiled files: `.declb` and others

Compiled decls are in `generated/declb`. Each file keeps its source name with a `b` at the
end, so `.mtr` becomes `.mtrb` and `.def` becomes `.defb`. The add-on opens every file there
whose name ends in `b`, except `globaltokens.cacheb`.

| Type | Field | Notes |
| --- | --- | --- |
| `u8[4]` | magic | `DCLB` |
| `i32` | version | 3 |
| `u32` | checksum | |
| `i32` | decl count | |
| entry[] | index | |

Each entry of the index:

| Type | Field | Notes |
| --- | --- | --- |
| `string` | type | For example `material`. Ignores case |
| `string` | name | Ignores case and the direction of slashes |
| `bool` | is text | 1 for text, 0 for tokens |
| `u32` | offset | Position of the data in this file |

At the offset are a `u32` unpacked size, a `u32` stored size, and the stored bytes:

* **Text** is stored as it is, with a zero byte at the end.
* **Tokens** are [compressed](#compression).

Rely on *is text*, not on the sizes. Compression makes some short decls larger, and 59
compressed decls happen to have two equal sizes.

### Tokens

Unpacked token data:

| Type | Field | Notes |
| --- | --- | --- |
| `string` | version | `LEXB01` |
| token table | private tokens | Empty in every file |
| `i32` | token count | |
| `u16[]` | tokens | Numbers into the private table, or into the global table if that is empty |

A token table:

| Type | Field | Notes |
| --- | --- | --- |
| `i32` | token count | |
| token[] | tokens | |
| hash index | lookup for the game's compiler | |

A token:

| Type | Field | Notes |
| --- | --- | --- |
| `string` | text | Without the quotes, if it had any |
| `u8` | type | 1 quoted string, 2 literal in single quotes, 3 number, 4 name, 5 punctuation. Three tokens in the global table have 0 |
| `i32` | subtype | |
| `i32` | line breaks | Number of line breaks before the token |
| `i32` | flags | 0 in every file |
| `bool` | space before | White space came before the token |

The hash index has two arrays, each with an `i32` size, a `bool` that says whether its `u16`
values follow, and those values. Two `i32` numbers come last.

Some material keywords end at a line break, so a reader has to keep *line breaks*. A minus
sign is always its own token. A `/` can have the type *name*, because it can start a path.

### Global tokens: `globaltokens.cacheb`

`generated/declb/globaltokens.cacheb` is one token table that all decls share. It has 44,527
tokens and is about 2 MB unpacked.

| Type | Field | Notes |
| --- | --- | --- |
| `u8[4]` | magic | `DBCH` |
| `i32` | version | 2 |
| `u32` | unpacked size | |
| `u32` | stored size | |
| `u8[]` | token table | [Compressed](#compression) |

Unpacking takes seconds in Python, so the add-on keeps the result in its data folder.

### Compression

The data is packed with id Software's adaptive Huffman coder, which Quake III already had. The
coder has no header and no end mark, so a reader needs the unpacked size.

* Bits are read from the lowest bit of each byte first.
* The tree starts with a single escape symbol. A byte that is new follows an escape, as eight
  bits with the highest first.
* The tree changes after every byte. The order in which nodes of equal weight trade places
  affects all later codes, so a reader has to repeat the original steps exactly. See
  [`huffman.py`](../quakewars_blender/formats/huffman.py).

## Templates

Before a decl is parsed, `useTemplate` calls in it are replaced with the text of a `template`
decl:

```text
template wall {
    parameters < _name, _mode = clamp >
    text {
        map _mode textures/_name.tga
    }
}

material a {
    { useTemplate wall < "brick" > }
}
```

Material `a` then contains `map clamp textures/brick.tga`. Parameters are replaced inside
names, paths and quoted strings too. A quoted argument is source text and can hold several
tokens. A template can use other templates.

## Decls that the add-on uses

The game defines 50 types. The importer needs these.

### `entityDef`

Quoted keys and values, with the defaults for [entities](maps.md#entities-entities) of that
class. The keys `inherit`, `inherit2` and so on name other `entityDef` decls, which are applied
first.

### `model`

A skinned model and its animations:

```text
model vehicle_badger {
    mesh models/vehicles/edf_badger/badger.md5mesh
    anim idle models/vehicles/edf_badger/badger.md5anim { }
    animGroup "rifle" "shotgun" {
        anim run models/example/run.md5anim {
            frame begin sound_channel snd_player_move snd_movement_run
            frame 7 footstep _right
        }
        animGroup "crouch" {
            anim idle models/example/crouch.md5anim { }
        }
    }
}
```

| Keyword | Meaning |
| --- | --- |
| `inherit` | Start with a copy of another `model` decl |
| `mesh` | The [skinned model](models.md#skinned-models-md5b) |
| `skin` | Default skin |
| `offset` | Moves the model |
| `anim` | A name and one or more [animations](models.md#animations-animb), separated by commas. The game picks one at random. A block with [frame commands](#frame-commands) can follow |
| `animGroup` | A named block of `anim` lines and further groups. Several names give each animation several names |

The game joins the names with underscores: the example defines `rifle_crouch_idle` and
`shotgun_crouch_idle`. The add-on uses the first name of each group and slashes, as in
`rifle/crouch/idle`. Most animations of soldiers are in nested groups.

#### Frame commands

`frame <when> <command>` runs a command while the animation plays. *When* is a frame number,
counted from 1, or one of these words:

| When | The command runs |
| --- | --- |
| `begin` | Once, when the animation is started |
| `end` | Once, when the animation is stopped or replaced |
| `start`, `finish` | When its first or last moment is played |

The game has 1,738 of them:

| Command | Purpose | Uses |
| --- | --- | --- |
| `sound_channel <channel> <key>` | Plays the sound that the entity has under that key | 770 |
| `weaponState hide`, `weaponState show` | Hides or shows the weapon in the player's hands | 502 |
| `footstep`, `footstep _right` | Footstep of the left or right foot, for the ground below it | 240 |
| `fade_channel <channel> <volume> <seconds>` | Fades a sound, usually to -60 dB | 176 |
| `effect <key> <joint>` | Plays an effect at a joint | 49 |
| `object_call <function>` | Calls a function of the entity's script | 1 |

The engine also knows `call`, `event`, `skin` and `demoScriptEvent`, which no animation uses. The
block can contain hints for bots too, such as `ai_fixed_forward`. The add-on skips those.

### Skins and climates

A `skin` is a list of pairs: a material and its replacement. The name `*` stands for every
material that is not listed. `model` lines only matter to the editor.

Vehicles, soldiers and turrets use placeholder materials such as `dummy/metal/shader1`. Their
real skin depends on the map:

1. The entity's `climate_skin_key`, for example `gdf`, gives the key `skin_gdf`.
2. The `stringMap` decl `climate_skins_<map>` has the name of the skin under that key.
3. If it does not, the add-on looks in `climate_skins_temperate`.

### `stuffType`

The models of a group of [scattered models](maps.md#scattered-models-clustb).

### `atmosphere` and `ambientCubeMap`

| `atmosphere` keyword | Meaning |
| --- | --- |
| `sunDir` | Direction **towards** the sun |
| `sunColor`, `fogColor` | Colors from 0 to 1, as display values |
| `fogDistHalf` | Distance at which fog hides half of the view |
| `skyGradientImage` | Colors of the sky by direction |
| `cloudLayer` | Material of a sky layer |
| `ambientCubeMap` | The `ambientCubeMap` decl for surfaces in shadow |

An `ambientCubeMap` has a `brightness` and several `ambientLight` blocks, each with a
`direction` and a `color`. Blocks with `ambient 0` do not light surfaces in shadow.

### `table`

A list of numbers that material expressions look up by a position from 0 to 1. Values between
two entries are blended, unless the table has the keyword `snap`. Positions outside that range
repeat, unless it has the keyword `clamp`.

### `material`

Materials extend those of Doom 3. This is the part that the add-on reads in
[`material.py`](../quakewars_blender/formats/material.py).

```text
material textures/example {
    surfaceType "metal"
    twoSided
    diffuseMap textures/example_d.tga
    bumpMap    textures/example_local.tga
    {
        blend add
        map   clamp textures/example_glow.tga
        rgb   0.5
    }
}
```

The block has global keywords and any number of nested blocks, called stages. An image keyword
outside a stage is shorthand for a normally lit stage.

| Image keyword | Purpose |
| --- | --- |
| `diffuseMap`, `specularMap`, `bumpMap`, `selfIllumMap` | Basic textures of a lit surface |
| `diffuseDetailMap`, `specDetailMap`, `bumpDetailMap` | Finer textures, repeated `detailMult` times |
| `detailWeightMap` | Where the detail textures show |
| `map`, `mask` | Images of an unlit stage, or extra input of a special shader |
| `environmentCubeMap` | Reflection |
| `megaTexture` | A [`.mega` file](textures.md#megatextures-mega) |

Words such as `clamp`, `nopicmip` or `cubeMap` can come before the
[image name](textures.md#image-names).

| Stage keyword | Purpose |
| --- | --- |
| `if` | Shows the stage only if an expression is not zero |
| `blend` | A name such as `add` or `blend`, or an OpenGL source and destination factor |
| `program` | The shader. Without one, the engine picks it |
| `alphaTest`, `alphaToCoverage` | Cut-out edges, for example on leaves |
| `red`, `green`, `blue`, `alpha`, `rgb`, `rgba`, `color` | Multiplies the image |
| `vertexColor`, `vertexAlpha`, `inverseVertexColor` | Uses the color of the vertices |
| `scale`, `centerScale`, `translate`, `scroll`, `shear`, `rotate` | Moves texture coordinates |
| `maskColor` | Writes depth only. A material with no other stages is invisible |

Numbers can be expressions with `time`, `parm0` to `parm11`, tables and console variables:

```text
rgb 0.5 + 0.5 * sinTable[ time * 2 ]
```

A Blender material cannot follow the game's state, so the add-on works out one fixed value:
`time` and console variables are 0, `parm0` to `parm3` are 1, and other variables are 0.
