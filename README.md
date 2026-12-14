# midi2tia

Music for the Atari 2600 from a MIDI file.

midi2tia reads a MIDI file, takes a melody, a bass and drums from it, and fits the notes to the
pitches the 2600's sound chip (the TIA) can make. It writes:

- **a WAV** that sounds the way the song will play in Stella, so you can judge it by ear before
  it goes anywhere near a ROM;
- **a report** of how far each note lands from its true pitch, and what the song costs in bytes;
- **the song as data** for one small 6502 player (`player/`) that any game can include;
- **a 4K demo ROM** of your songs, if you need one (you do).

The player never changes. Every note in the data carries its own sound register values, so any
song midi2tia makes plays on the same player.

## What you need

- **Python 3.8 or later.** Nothing else to install: midi2tia uses only Python's standard
  library, and runs on Windows, Mac and Linux.
- **To build a ROM:** [DASM](https://dasm-assembler.github.io/), the 6502 assembler, with its
  `vcs.h`.
- **To hear a ROM:** [Stella](https://stella-emu.github.io/), the 2600 emulator.

## Quick start

```
python midi2tia.py songs/Skydive.mid --list
```

This shows the file's parts (one for each track and channel that has notes) and suggests a
command to hear it. Then:

```
python midi2tia.py songs/Skydive.mid --melody 1,4 --bass 2 --drums 3
```

This writes `out/Skydive.wav` and `out/Skydive.txt` (the report). Listen to the WAV. To hear the
song on a 2600, in Stella:

```
python midi2tia.py songs/Skydive.mid --melody 1,4 --bass 2 --drums 3 --rom --dasm path/to/dasm
```

This writes `out/Skydive.bin`. Four more example songs, each with its command, are in
[songs/SOURCES.md](songs/SOURCES.md).

## The docs

- [docs/how-to.md](docs/how-to.md): from a MIDI file to a song in your game, step by step, and
  what to try when something doesn't sound right.
- [player/README.md](player/README.md): the player in your game: the calls, the RAM and cycles it
  needs, sound effects, and the data format.
- `python midi2tia.py -h`: every option.

## What the TIA can and can't do

- **Two channels, one note each.** midi2tia gives channel 1 to the melody and channel 0 to the
  bass. A chord becomes its top note (the melody) and its bottom note (the bass). Drum hits
  borrow channel 0 for a few frames each while the bass goes on underneath.
- **Few pitches, unevenly spaced.** Many notes land off true pitch, some by 20 cents or more (a
  semitone is 100). midi2tia moves the whole song to the key and fine tuning where its notes
  land nearest, and the report shows what's left. The melody's pitches are closest together
  between about 490 and 980 Hz; below that, slow notes can sound out of tune.
- **Time in frames.** Music is played 60 frames a second, so a tempo is rounded until the song's
  shortest notes last a whole number of frames.

## Licenses

Copyright (C) 2026 Newbroo Games LLC.

- **The tool** (`midi2tia.py` and `m2t/`): GNU GPL version 2 or any later version (`LICENSE`).
  Its model of the TIA's sound is translated from Stella's source code, which is under the same
  license.
- **The player** (`player/`): MIT (`player/LICENSE`), so any game can use it, including games
  sold on cartridges.
- **Your songs:** the data midi2tia makes from your MIDI file is yours.
- **The example songs** in `songs/` have their own licenses and authors: `songs/SOURCES.md`.
  Three are GPL version 2, so music made from them carries that license into a game; two are
  public domain.

## Credits

- The TIA sound model follows [Stella](https://github.com/stella-emu/stella)'s.
- The example songs are from [OpenMSX](https://github.com/OpenTTD/OpenMSX), the free music set for
  OpenTTD, and the [Mutopia Project](https://www.mutopiaproject.org).
