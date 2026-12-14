# From a MIDI file to a song in your 2600 game

This walks through one song, `songs/Skydive.mid`, from the MIDI file to a ROM that plays it. Each
step works the same for your own files. On Mac and Linux, type `python3` where this says `python`.

1. [Look at the file](#1-look-at-the-file)
2. [Make a first WAV](#2-make-a-first-wav)
3. [Read the report](#3-read-the-report)
4. [Fix what you hear](#4-fix-what-you-hear)
5. [Decide how it ends](#5-decide-how-it-ends)
6. [Hear it on a 2600](#6-hear-it-on-a-2600)
7. [Put the songs in your game](#7-put-the-songs-in-your-game)

## 1. Look at the file

```
python midi2tia.py songs/Skydive.mid --list
```

```
songs/Skydive.mid: format 1, 192 ticks a quarter, 4/4, 120 bpm, 33 bars, 1:05.0
  2 time signature changes (bars are counted in the first one)

part  track  ch  instrument            name                    notes  range      chords  bars
   1      1   1  Sawtooth Lead         Staff                     360  A#3 -G4       120  1-33
   2      2   2  Synth Bass 1          Staff-1                   448  G1  -D#3        0  5-33
   3      3  10  Drums                 Staff-2                   965  E1  -A3       272  1-33
   4      4  11  Trumpet               Staff-3                   124  C4  -C5        40  1-26

To hear it (a guess; pick the parts yourself if it is wrong):
  python midi2tia.py "songs/Skydive.mid" --melody 4 --bass 2 --drums 3
```

A **part** is one track and channel's notes. The columns tell you what each part is: its
instrument, how many notes, its lowest and highest note, how many chords, and which bars it plays
in. Channel 10 is General MIDI's drum channel.

Look for three things:
- **The melody:** the tune you'd hum. Usually a lead, a voice, a flute, a right hand.
- **The bass:** the lowest line. A bass instrument, or a piano's left hand.
- **The drums:** a part on channel 10.

The guess at the bottom is a start, not an answer. Here the trumpet plays the tune only until bar
26, and the sawtooth lead plays it in the other bars, so the melody is both parts together.

## 2. Make a first WAV

```
python midi2tia.py songs/Skydive.mid --melody 1,4 --bass 2 --drums 3
```

Join parts with commas: `--melody 1,4` takes the melody from parts 1 and 4. If the melody and the
bass are the same part (a piano piece in one track), give the same number to both: midi2tia
deals the notes on top to the melody and the notes at the bottom to the bass.

This writes two files into `out/`:
- `Skydive.wav`: the song as Stella would play it. **Listen to it.** Your ears are the real test.
- `Skydive.txt`: the report (next step).

## 3. Read the report

The report's first lines are also printed on screen:

```
melody: part 1 (Sawtooth Lead), part 4 (Trumpet); bass: part 2 (Synth Bass 1)
bars 1-33; 32 frames a quarter (112 bpm; the file's own is 120), a note grid of 1/4 of a quarter, 0 notes off it; lines: sounding
envelopes: melody piano_m, bass arp_b, fading out over the last 60 frames
length 1:11.4 (4284 frames)
key: transposed +8 semitones, detuned +16 cents; melody octave +0, bass octave +0
notes: 932 given, melody 158, bass 448, 326 left out (inner notes of the 160 chords, and notes under a held one)
melody 5 pitches, AUDC 4, error 9.8 cents on average (100 = a semitone), worst F5 +23 G#5 -23 C#5 +6
bass   9 pitches, AUDC 1 6 12, error 10.6 cents on average (100 = a semitone), worst F#2 -22 B2 -18 A#2 -17
drums: part 3 (Drums), kit short (every drum, each cut short (kick and snare 3 frames, hat 1), so the bass is covered less)
  965 hits given, 398 played (kick 220, snare 48, low tom 1, high tom 3, open hat 60, hat 66)
  ...
  the drums hold channel 0 (the bass's) on 1002 of the 4284 frames (23%)
data: 1999 bytes in the player's format (bass 949, melody 619, drums 431); the kit's table 63 bytes more
```

What the lines mean:
- **The tempo:** 120 bpm would make a 16th note 7.5 frames long, and a note can't last half a
  frame. So midi2tia slowed the song to 112.5 bpm, where a 16th note is exactly 8 frames.
- **The key:** the whole song moved up 8 semitones and 16 cents. That's where its notes land
  nearest the TIA's pitches. Most songs move; it is rarely noticed, as everything moves together.
- **The error:** how far the notes are from true pitch, in cents (a semitone is 100). Under about
  10 on average is good. The worst notes are listed. A note held for a long time and far off is
  the one you'll hear.
- **The drums:** how many hits were played. Hits on the same frame keep the strongest one (a kick
  over a hat). A drum the kit has no sound for is dropped and named.
- **The data:** what the song costs in your ROM.

Below that, the report has a table for each voice: every pitch, as written and as played, the
TIA registers that make it, the frequency, how far off it is, and how many frames it sounds.

## 4. Fix what you hear

Change one thing at a time, and listen again. To keep two versions side by side, give each its
own name: `--name "Skydive B"`.

| You hear | Try |
|---|---|
| The wrong tune on top | Another part for `--melody`, or more than one (`--melody 1,4`). `--list` again. |
| A piano piece's two hands mixed up | `--split C4`: everything from C4 up is the melody, below it the bass. |
| Only part of the song wanted | `--bars 1-16`, or several ranges in order: `--bars 1-8,17-24`. |
| A slow passage out of tune | Move it up an octave: `--mel-shift 5-8:+12` (bars 5 to 8; `5.3` is bar 5's third beat). The TIA's melody pitches sit closest together between about 490 and 980 Hz. Fast runs hide tuning, so judge by the slow notes. |
| The bass too high or too low in a passage | `--bass-shift 9-12:-12`. |
| The bass bumping into the melody | This is handled already: a bass note that would start on the melody's note, above it, or a whole tone or less under it drops an octave. `--no-bass-under` turns it off. |
| Notes too plucky, too long or too soft | Other volume shapes: `--env-mel NAME`, `--env-bass NAME`. `--envelopes` lists them. |
| Drums that sound like static, or bury the bass | The default kit, `short`, keeps each drum to a few frames. `--kit nohats` leaves out the hats. `--kits` lists the kits. |
| Soft notes too loud or too quiet | `--velocity N`: how much quieter a softly played note is (default 3; 6 is strong; 0 is off). It costs 2 bytes each time the volume changes. |
| The tempo wrong | `--fpq N`: N frames a quarter note, which is 3600 / N beats a minute. |
| The song in a better key by ear | `--key N` (semitones) and `--detune N` (cents) fix them yourself. |

## 5. Decide how it ends

- **A song that ends** (the default): the last notes ring on for 60 frames and fade out.
  `--tail N` changes the 60, and `--no-fade` ends on the notes' own volume shape. Your game can
  see when it has ended. The fade costs about 80 bytes a song. midi2tia picks whichever is
  smaller: with four or more fading songs in one data file, that is usually one shared fade
  table (about 280 bytes).
- **A song that loops** (`--loop`): it starts again from the top with no gap, until your game
  starts something else. This is for title screens and level music. The WAV plays it twice, so
  you can hear the join.

## 6. Hear it on a 2600

You'll need DASM (the 6502 assembler) with its `vcs.h`. midi2tia finds `vcs.h` beside DASM or in
DASM's `machines/atari2600` folder.

```
python midi2tia.py songs/Skydive.mid --melody 1,4 --bass 2 --drums 3 --loop --rom --dasm path/to/dasm
```

This writes `out/Skydive.bin`, a 4K ROM with a black screen. Open it in Stella. Game Select plays
the next song, Game Reset the first. If DASM is on your PATH, leave out `--dasm`.

The demo ROM holds about 3.4 KB of songs. If yours don't fit, midi2tia says how many bytes too
many: use fewer songs, or fewer bars.

## 7. Put the songs in your game

Most games have more than one song. Put them in a song list: a text file with one song a line,
written just as on the command line. Song 0 is the first line.

```
# music.txt: my game's songs
Skydive.mid --melody 1,4 --bass 2 --drums 3 --loop --name Skydive
"Unidentified Flying Scotsman.mid" --melody 1 --bass 3 --bars 2-9 --name Scotsman
```

```
python midi2tia.py --songs music.txt
```

The MIDI files are found from the list's own folder. This writes each song's WAV and report, and
one data file for all of them:
- `out/music.h`: the constants. Each song gets a number with its name: `M2T_SONG_SKYDIVE = 0`,
  `M2T_SONG_SCOTSMAN = 1`.
- `out/music.asm`: the songs' data.

Add `--rom` to hear them all in the demo ROM. For one song alone, `--asm` writes the same two
files from the single song's command.

All the songs in one data file share one drum kit: songs with drums must all use the same
`--kit`.

Then [player/README.md](../player/README.md) shows how your game includes the player and these
two files, and plays the songs.
