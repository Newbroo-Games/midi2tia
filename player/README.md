# The midi2tia player

A music player for Atari 2600 games, in 6502 assembly for DASM. It plays the songs midi2tia
makes: a melody, a bass and drums on the TIA's two channels. MIT license (`LICENSE`): use it in
any game, including games sold on cartridges.

| File | What |
|---|---|
| `midi2tia.asm` | the player's code: `M2T_Init` and `M2T_Play` |
| `midi2tia_ram.h` | its RAM |
| `demo.asm` | an example: a 4K ROM that plays songs over a black screen |

From midi2tia (`--songs music.txt`, or `--asm` for one song) you get two more:

| File | What |
|---|---|
| `music.h` | the constants: how many songs, whether any has drums, each song's number |
| `music.asm` | the songs' data |

## In your game

```
        processor 6502
        include "vcs.h"
        include "music.h"           ; first: the RAM and the code depend on it

        SEG.U ram
        ORG $80
        ; ... your variables ...
        include "midi2tia_ram.h"    ; in zero page

        SEG code
        ORG $F000
        ; ... your code ...
        include "midi2tia.asm"
        include "music.asm"
```

Start a song:

```
        lda #M2T_SONG_SKYDIVE       ; a song's number, from music.h
        jsr M2T_Init                ; from its top; both channels silent
```

Then once a frame, in the vertical blank or the overscan:

```
        jsr M2T_Play
```

To find out whether a song has ended (a song made without `--loop`):

```
        lda M2T_Playing             ; 0 once it has ended
        beq .ended
```

To stop a song: `lda #0` / `sta M2T_Playing`. From then on `M2T_Play` keeps both volumes at 0
until the next `M2T_Init`.

**Rules:**
- Decimal mode off (`cld`), as at the start of nearly every game.
- `M2T_Init` and `M2T_Play` use A, X and Y.
- Clear your RAM at power-up, as most games do, so `M2T_Playing` starts at 0. `M2T_Play` is then
  silent until the first `M2T_Init`.
- **With bank switching:** the player reads the songs through pointers, so `midi2tia.asm` and
  `music.asm` must be readable at the same time when `M2T_Play` runs: put them in the same bank,
  or in a bank that's always mapped.

## What it costs

| | with drums | without drums |
|---|---|---|
| code | 507 bytes | 356 bytes |
| RAM, zero page | 30 bytes | 25 bytes |

`music.h` sets `M2T_DRUMS` to 0 when no song has drums, and the drum code and its RAM are left
out.

**Cycles:** measured over the test songs in a simulator, `M2T_Play` takes about 430 cycles a
frame on average, and 1,358 at worst. The worst frames are the ones where a drum hit starts while
both voices start new notes. Leave about 1,400 cycles for it: 19 scanlines of the vertical
blank's 37. Measure your own songs in your game if you're short.

**Data:** midi2tia prints each song's size. Skydive, 71 seconds with drums, is 1,999 bytes with its
fade-out, plus the shared tables: the volume shapes the songs use (88 bytes for Skydive's), and
the drum kit's 63 bytes.

**RAM you can share:** `M2T_Chan`, `M2T_Tmp`, `M2T_Vol` and `M2T_Ptr` (5 bytes) are used only
inside `M2T_Init` and `M2T_Play`. Your game may use them as temporaries anywhere else.

## Sound effects

While a song plays, `M2T_Play` writes both channels every frame: the volume (AUDV) always, and
the tone and pitch (AUDC, AUDF) while a note sounds.

To play an effect over the music, write the effect's AUDC, AUDF and AUDV after `jsr M2T_Play`,
every frame the effect lasts. Your writes win for that frame. The song goes on underneath, and is
heard again on that channel the frame you stop. Channel 0 carries the bass and the drums, channel
1 the melody: most games put effects on channel 0, and keep the tune.

To have both channels to yourself, stop the song (`M2T_Playing` = 0) and don't call `M2T_Play`,
or call it before your own writes.

## The demo ROM

`demo.asm` is a whole game's frame with nothing on screen but the music: a good place to see the
player in use. midi2tia builds it for you with `--rom`. To build it yourself, name the songs
`demo_songs` (`--name demo_songs`) and:

```
dasm demo.asm -f3 -I<the songs' folder> -I<this folder> -I<the folder with vcs.h> -odemo.bin
```

At power-up it waits half a second, then plays song 0. When a song ends, it waits a second and a
half and plays the next, back to song 0 after the last. A looped song plays until you press a
switch. Game Select skips to the next song, Game Reset to song 0.

## The data format

For anyone writing their own player or tools. `m2t/player.py` has the same rules in Python, frame
by frame: the checks compare this player with it on every frame.

**A song** is three streams: the bass (channel 0), the melody (channel 1) and the drums. A voice
is a list of events, most of them two bytes:

| Bytes | Event |
|---|---|
| `%spp fffff` `n` | A note: AUDF `fffff`, AUDC from `M2T_SelAudc[channel * 4 + pp]` (bass 12, 6, 1; melody 4, 12, 6), for `n` frames (1-255). `s`: slurred into the next note (no release at its end; the next note keeps its envelope's age). |
| `$60` `n` | A rest of `n` frames. |
| `$61` `e` | The voice's volume shape (envelope) is now `e`. |
| `$62` `a` | The voice's attenuation is now `a`. |
| `$63` | The voice's end. The melody's end is the song's. A looped song starts all three streams again from the top, in the same frame. |

A note's volume is its envelope's value at the note's age (the last value held), minus the
attenuation, never below 0. A note is silent for its last `M2T_EnvRel` frames unless it is
slurred, so two notes of the same pitch in a row are heard as two.

**The drum stream** is one byte an event:

| Byte | Event |
|---|---|
| `%ddd wwwww` | Start drum sound `ddd` (1-7; 0: none) now, and read the next byte `wwwww` frames later (1-31). |
| `$00` | The end of the drums. |

A drum sound is a list of rows, one a frame. While one plays, its rows go to channel 0 in place of
the bass's, and the bass goes on underneath: its note keeps time and is heard again when the
sound ends. A new hit cuts off the sound before it.

**The tables** in `music.asm`, one entry a song: `M2T_BassLo/Hi`, `M2T_MelLo/Hi`,
`M2T_DrumLo/Hi` (a high byte of 0: no drums), `M2T_Loop` (1: it loops). One entry a volume shape:
`M2T_EnvLo/Hi`, `M2T_EnvLen`, `M2T_EnvRel`; a shape is one volume (0-15) a frame. One entry a drum
sound (numbered from 1): `M2T_KitLo/Hi`, `M2T_KitLen`; a sound's rows are two bytes a frame,
AUDC * 16 + AUDV, then AUDF.
