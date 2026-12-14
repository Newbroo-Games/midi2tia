# The example songs

Five songs to try midi2tia on. Run each command from midi2tia's folder: it writes the song's WAV
(as Stella plays it) and its tuning report in `out/`.

| Song | What it shows | License |
|---|---|---|
| Skydive | drums, a melody taken from two parts (the how-to's song) | GPL version 2 |
| Say What | drums, softer notes played quieter (velocity) | GPL version 2 |
| Unidentified Flying Scotsman | a few bars of a song | GPL version 2 |
| Old French Song | three passages joined, a slower tempo, chosen volume shapes | public domain |
| Tambourin | bars in a new order, a short ending | public domain |

```
python midi2tia.py songs/Skydive.mid --melody 1,4 --bass 2 --drums 3
python midi2tia.py "songs/Say What.mid" --melody 1 --bass 4 --drums 5,6
python midi2tia.py "songs/Unidentified Flying Scotsman.mid" --melody 1 --bass 3 --bars 2-9
python midi2tia.py "songs/Old French Song.mid" --melody 1 --bass 2 --bars 1-8,21-24,29-32 --fpq 44 --env-mel sing_m --env-bass soft_b --tail 50
python midi2tia.py songs/Tambourin.mid --melody 1 --bass 2 --bars 9-23,8-8 --fpq 20 --env-mel harp_m --env-bass drum_b --tail 30
```

`examples.txt` is a song list of the last three, small enough for the demo ROM together:

```
python midi2tia.py --songs songs/examples.txt --rom
```

## From OpenMSX: GNU GPL version 2

Skydive, Say What and the Scotsman come from **OpenMSX**, the free music set for the game
OpenTTD: https://github.com/OpenTTD/OpenMSX (folder `src/`, commit `312ca0a`). License: **GNU GPL
version 2** ("Copyright (C) 2010-2021 OpenMSX Authors"). A game that includes music made from them
must follow the GPL version 2 too.

| File here | Original file | Title | Author |
|---|---|---|---|
| `Skydive.mid` | `ttsong_iii_imuh3.mid` | Skydive | imuh3 |
| `Say What.mid` | `say_what_redfarn.mid` | Say What | Jim Redfarn |
| `Unidentified Flying Scotsman.mid` | `flying_scotsman.mid` | Unidentifed Flying Scotsman (spelled so in the set) | imuh3 |

## From the Mutopia Project: public domain

Old French Song and Tambourin come from the **Mutopia Project**
(https://www.mutopiaproject.org), whose files for them say "Public Domain". Music made from them
can go in any game, sold on cartridges or not.

| File here | Original file | Piece | Typeset for Mutopia by |
|---|---|---|---|
| `Old French Song.mid` | `16OldFrenchSong.mid` (Mutopia-2015/11/27-2080) | Tchaikovsky, Old French Song, Op. 39 No. 16 (1878) | David McNamara |
| `Tambourin.mid` | `tambourin.mid` (Mutopia-2015/01/17-487) | Rameau, Tambourin (1724) | Ludovic Sardain |
