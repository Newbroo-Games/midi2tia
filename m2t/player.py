# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""The song data format, and a Python player that plays it just like the ROM does.

This file is the spec. The 6502 player (player/midi2tia.asm) has to do exactly what the
`Engine` here does, frame for frame.

A song has two voices, and each one is a stream of events:

  voice 0   the bass, on channel 0
  voice 1   the melody, on channel 1

Each event is one byte, and most of them have a second byte after it:

  %spp fffff  n   a note: AUDF is fffff, AUDC is VOICE_SEL[voice][pp] (pp is 0-2), and it
                  lasts n frames (1-255). If s is set, the note is slurred into the next one:
                  it doesn't release at its end, and the next note carries on with the
                  envelope's age instead of starting the envelope over.
  $60 n / $E0 n   a rest, n frames long
  $61 e           the voice's envelope is now e
  $62 a           the voice's attenuation is now a (it gets taken off the envelope's volume)
  $63             the end of the voice, which stays silent from then on. When the melody
                  ends, the song ends.

An envelope is a list of volumes, one for each frame from the start of the note (the last one
just holds), plus a release: unless the note is slurred, its last `rel` frames are silent.

Drums are optional. A song without them has no drum stream, and plays just like it did
before there were drums. When there are drums, they're a third stream, one byte per event,
read starting on the song's first frame:

  %ddd wwwww      start kit sound ddd (1-7, or 0 for none) on this frame, and read the next
                  byte wwwww frames later (1-31)
  $00             the end of the drums

A kit sound is a list of (AUDC, AUDV, AUDF) rows, one per frame. While a sound plays, its row
goes to channel 0 instead of the bass's. The bass keeps going underneath (its note's length
and envelope age carry on as if you could hear it), and you hear it again once the sound
ends. A new hit cuts off the sound before it.

Every note carries its own AUDF and a pick from a fixed AUDC table, so one player can play
any song. Nothing in the player depends on which songs you have.

A song can loop (that's one flag per song). Then a voice that reaches its $63 starts its
stream over from the top on the same frame, and the drums do the same at their $00. All
three streams are the same number of frames long (a looped song's drum stream gets padded
out to the end with waits), so they all start over together and the loop has no gap. A song
that doesn't loop ends at the melody's $63.

The game's player is `Engine` (player/midi2tia.asm). init(song) starts a song, with both
channels silent. Then you call play() once a frame to play it. Once a song that doesn't loop
has ended, `done` is set and play() keeps both channels silent. What comes next is up to
the game.

The demo plays its songs in a set order. `Player` is the first version's demo ROM, and
player/demo.asm keeps the same order, built on `Engine` (that's `Demo` here):
  - at power-up it waits PAUSE_START frames, then plays song 0
  - when a song ends it waits PAUSE_SONG frames and plays the next one, going back round to
    song 0 after the last
  - a fresh press of Game Select skips to the next song, and Game Reset goes to song 0, each
    after PAUSE_SWITCH silent frames
  - every frame it checks the switches first, then plays the music

This is the first version's format and Player (2026-11-11), unchanged, with the drums added.
M2 turns its 6502 player into a standalone include.
"""
from . import fit as fitmod
from .arrange import length, keep_apart

VOICE_SEL = fitmod.VOICE_SEL        # the 3 AUDCs a note's pp picks from (bass, melody)
CTRL, C_REST, C_ENV, C_ATT, C_END = 0x60, 0x60, 0x61, 0x62, 0x63     # the control bytes
PAUSE_START, PAUSE_SONG, PAUSE_SWITCH = 30, 90, 20      # the demo's silent waits, in frames


def encode(events, pitch_map, env_ids):
    """Turn one voice's events into the bytes the player reads.

    The events are ('env', name), ('att', attenuation), ('rest', frames) and
    ('note', MIDI note, frames, slurred). `pitch_map` is the fit's map for this voice, where
    each note's AUDC pick and AUDF come from, and `env_ids` numbers the envelopes.
    """
    out = []
    for event in events:
        if event[0] == 'env':
            out += [C_ENV, env_ids[event[1]]]
        elif event[0] == 'att':
            out += [C_ATT, event[1]]
        elif event[0] == 'rest':
            # A byte only counts to 255, so a long rest becomes a few rests in a row
            frames = event[1]
            while frames > 0:
                out += [C_REST, min(frames, 255)]
                frames -= min(frames, 255)
        elif event[0] == 'note':
            pick, audf = pitch_map[event[1]][:2]
            frames, slur = event[2], event[3]
            # Same for a long note, and its pieces are slurred together so it sounds like
            # one note. The last piece is slurred only if the note itself is.
            while frames > 0:
                part = min(frames, 255)
                frames -= part
                out += [(0x80 if (slur or frames) else 0) | pick << 5 | audf, part]
    out.append(C_END)
    return out


def encode_drums(hits, ids, total=None):
    """Turn the drum hits into the drum stream's bytes.

    `hits` is [(frame, sound)], sorted, with at most one hit per frame, and `ids` numbers
    each sound 1-7. For a looped song, `total` is its length in frames: we pad the stream with
    waits after the last hit, so the $00 gets read on frame `total`, right when the voices
    start over.
    """
    out = []

    def wait(frames):
        # A byte can only wait 31 frames, so a longer gap gets extra bytes that start no sound
        while frames > 0:
            out.append(min(frames, 31))
            frames -= min(frames, 31)
    wait(hits[0][0] if hits else 0)
    for i, (frame, sound) in enumerate(hits):
        # Wait until the next hit. After the last one, wait until the end of a looped song,
        # or just the one frame.
        next_frame = hits[i + 1][0] if i + 1 < len(hits) else (total if total else frame + 1)
        if next_frame <= frame:
            raise ValueError('two drum hits on frame %d' % frame)
        gap = min(31, next_frame - frame)
        out.append(ids[sound] << 5 | gap)
        wait(next_frame - frame - gap)
    if total and not hits:
        wait(total)
    out.append(0)
    return out


HOLD = 'hold'               # the flat envelope we play the volume-step notes in (see as_steps)
HOLD_ENV = ([15], 0)        # always 15, no release


def heard(envelope, att, slur, frames, age):
    """The volume the player gives a note on each of its frames.

    `envelope` is (volumes, release), `att` the attenuation, `slur` whether the note is
    slurred, `frames` how long it is, and `age` how old its envelope already is when the note
    starts.
    """
    volumes, release = envelope
    # encode() cuts a long note into slurred pieces of 255 frames, so only the last piece
    # can go quiet for the release
    last_part = frames - 255 * ((frames - 1) // 255)
    # (the envelope's age stops at 255, like the player's)
    return [0 if not slur and i >= frames - last_part and release >= frames - i
            else max(0, volumes[min(min(255, age + i), len(volumes) - 1)] - att)
            for i in range(frames)]


def as_steps(events, envelopes, names):
    """Rewrite a voice so the notes in the envelopes `names` are written as volume steps.

    Each of those notes gets cut up wherever its volume changes, and each piece is played in
    the flat envelope HOLD, at whatever attenuation gives that piece's volume (15 minus it).
    A silent bit after the note has started (like its release) becomes a rest. It sounds
    exactly the same, frame for frame, and we don't need those envelopes' tables anymore. So
    a long envelope that only a few notes use (a fade) ends up costing fewer bytes.

    Only use it on a voice of a song that doesn't loop. The other events only get written
    when they're needed: if the player already has that envelope or attenuation, we skip it.
    """
    out = []
    env, att = None, 0          # the envelope and attenuation the events ask for
    has = [None, 0]             # the envelope (None: not set yet) and attenuation the player has
    age = 0                     # how old the envelope is when the next note starts

    def send(kind, slot, value):
        # Only tell the player something it doesn't already have
        if has[slot] != value:
            out.append((kind, value))
            has[slot] = value
    for event in events:
        if event[0] == 'env':
            env = event[1]
        elif event[0] == 'att':
            att = event[1]
        elif event[0] == 'rest':
            out.append(event)
            age = 0
        elif event[0] == 'note':
            _, note, frames, slur = event
            # A slurred note hands its envelope's age on to the next one
            start, age = age, (min(255, age + frames) if slur else 0)
            if env not in names:
                # Not one of the envelopes we're rewriting, so play it as it is
                if env is not None:
                    send('env', 0, env)
                send('att', 1, att)
                out.append(event)
                continue

            # Group the note's frames into runs at the same volume
            runs = []
            for volume in heard(envelopes[env], att, slur, frames, start):
                if runs and runs[-1][0] == volume:
                    runs[-1][1] += 1
                else:
                    runs.append([volume, 1])

            # Each run is a note in HOLD at the right attenuation. Every piece but the last
            # is marked slurred, and the last one is slurred only if the note was.
            played = False
            for i, (volume, count) in enumerate(runs):
                if volume == 0 and played and not slur:
                    out.append(('rest', count))
                    continue
                send('env', 0, HOLD)
                send('att', 1, 15 - volume)
                out.append(('note', note, count, slur if i == len(runs) - 1 else True))
                played = True
        else:
            raise ValueError('an unknown event %r' % (event,))
    return out


def build(songs, envelopes, kit=None, steps=False):
    """Fit and encode a set of songs, and gather up everything the player needs.

    songs       a list with a dict for each song: 'name' and 'voices' (what arrange gives
                you), and if you like 'force', 'fold', 'apart', 'loop' and 'drums' (the
                [(frame, sound)] list drums.hits() makes)
    envelopes   {name: (volumes, release)}
    kit         {sound: rows}, one of drums.KITS. You only need it if a song has drums.
    steps       write an envelope as volume steps (see as_steps) when that makes the data
                smaller. Only envelopes that no looped song uses can be written this way.

    Gives back the data: each song fitted and encoded, plus the tables for the envelopes and
    the kit. Its 'steps' lists the envelopes that got written as steps.
    """
    for name in envelopes:
        if not 1 <= len(envelopes[name][0]) <= 255:
            raise ValueError('envelope %s is %d frames' % (name, len(envelopes[name][0])))
        if not all(0 <= volume <= 15 for volume in envelopes[name][0]):
            raise ValueError('envelope %s has a volume outside 0-15' % name)
    data = {'songs': []}
    kit_ids = {}
    if kit:
        if len(kit) > 7:
            raise ValueError('a kit holds 7 sounds at most, not %d' % len(kit))
        data['kit_names'] = list(kit)
        data['kit_rows'] = [kit[sound] for sound in kit]
        # The drum stream numbers the sounds from 1, since 0 means no sound
        kit_ids = {sound: i + 1 for i, sound in enumerate(kit)}

    for song in songs:
        voices = song['voices']
        if length(voices['mel']) != length(voices['bass']):
            raise ValueError('%s: the voices are %d and %d frames' % (
                song['name'], length(voices['bass']), length(voices['mel'])))
        fitted = fitmod.fit(voices, song.get('force'), song.get('fold', False))
        moves = []
        if song.get('apart'):
            # Keep the bass under the melody. If that moves any bass notes, fit again in the
            # same key, so the moved notes get their pitches too.
            voices, moves = keep_apart(voices, lambda voice, note: (
                note + fitted['t'] + fitted['oct'][voice] + fitted['fold'][voice].get(note, 0)))
            if moves:
                same_key = {'t': fitted['t'], 'd': fitted['d'], 'oct': fitted['oct']}
                fitted = fitmod.fit(voices, same_key, song.get('fold', False))
        data['songs'].append({
            'name': song['name'], 'song': song, 'voices': voices, 'fit': fitted, 'apart': moves,
            'loop': bool(song.get('loop')), 'frames': length(voices['mel'])})
        entry = data['songs'][-1]
        if song.get('drums') is not None:
            if not kit:
                raise ValueError('%s has drums but no kit was given' % song['name'])
            # Drop any hits past the end of the song
            hits = [hit for hit in song['drums'] if hit[0] < entry['frames']]
            entry['drum_hits'] = hits
            entry['drum_bytes'] = encode_drums(
                hits, kit_ids, entry['frames'] if song.get('loop') else None)

    # Volume steps: try each envelope on its own and keep the ones that save bytes, then use
    # them all if together they still come out smaller than writing none of them
    chosen = set()
    if steps:
        # Only envelopes that no looped song uses (and never HOLD itself)
        candidates = [name for name in envelopes if name != HOLD and not any(
            entry['loop'] and any(event == ('env', name) for voice in entry['voices'].values()
                                  for event in voice)
            for entry in data['songs'])]
        # A voice that plays a note before it sets an envelope gets envelope 0, and dropping
        # envelopes renumbers them. So we only try this when every voice sets one first.
        if all(first_env(voice) for entry in data['songs'] for voice in entry['voices'].values()):
            plain_size = encoded(data, envelopes, set())[1]
            savers = {name for name in candidates
                      if encoded(data, envelopes, {name})[1] < plain_size}
            if savers and encoded(data, envelopes, savers)[1] < plain_size:
                chosen = savers
    # Now encode for real with whatever won (this sets each song's 'bytes')
    tables, _ = encoded(data, envelopes, chosen)
    data.update(tables)
    data['steps'] = sorted(chosen)
    return data


def first_env(events):
    """True if the voice sets an envelope before its first note (or has no notes at all)."""
    for event in events:
        if event[0] == 'env':
            return True
        if event[0] == 'note':
            return False
    return True


def encoded(data, envelopes, chosen):
    """Encode every song, with the envelopes in `chosen` written as volume steps.

    Each song's 'bytes' in `data` gets set as we go. Gives back (the envelope tables, how
    many bytes the voices and envelopes take), so build() can compare choices by size.
    """
    names = [name for name in envelopes if name not in chosen]
    all_envelopes = dict(envelopes)
    if chosen and HOLD not in names:
        # The notes written as steps play in HOLD, so it needs a table too
        names.append(HOLD)
        all_envelopes[HOLD] = HOLD_ENV
    env_ids = {name: i for i, name in enumerate(names)}
    # Each envelope takes its volumes plus 4 bytes in the tables (EnvLo, EnvHi, EnvLen, EnvRel)
    total = sum(len(all_envelopes[name][0]) + 4 for name in names)
    for entry in data['songs']:
        fitted, voices = entry['fit'], entry['voices']
        if chosen and not entry['loop']:
            voices = {voice: as_steps(events, envelopes, chosen)
                      for voice, events in voices.items()}
        entry['bytes'] = [encode(voices['bass'], fitted['map']['bass'], env_ids),
                          encode(voices['mel'], fitted['map']['mel'], env_ids)]
        total += len(entry['bytes'][0]) + len(entry['bytes'][1])
    return ({'env_names': names, 'env_vol': [all_envelopes[name][0] for name in names],
             'env_len': [len(all_envelopes[name][0]) for name in names],
             'env_rel': [all_envelopes[name][1] for name in names]}, total)


class Voice:
    """Where one voice is in its stream, and what it's playing right now.

    It keeps the same things the 6502 player keeps for each voice:
      left         frames left in the current rest or note (0: read the next event)
      age          frames since the note's envelope started (it stops at 255)
      env, att     the envelope's number and the attenuation
      flags        bit 7: slurred into the next note, bit 6: a rest, bit 0: the voice has ended
      audc, audf   the note's registers
    """

    def __init__(self, stream, audcs):
        self.stream, self.pos, self.audcs = stream, 0, audcs
        self.left = self.age = self.env = self.att = 0
        self.flags = 0
        self.audc = self.audf = 0

    def fetch(self):
        """Read the next byte of the stream."""
        byte = self.stream[self.pos]
        self.pos += 1
        return byte


class Player:
    """The first version's demo ROM's music, frame for frame.

    Call frame(pressed) once a frame, where `pressed` is None, 'select' or 'reset' (a fresh
    press on this frame). It gives back the sound registers as they stand after the frame's
    writes: ((AUDC0, AUDV0, AUDF0), (AUDC1, AUDV1, AUDF1)).
    """

    def __init__(self, data):
        self.data = data
        self.song = 0
        self.pause = PAUSE_START
        self.voices = [Voice([C_END], VOICE_SEL[0]), Voice([C_END], VOICE_SEL[1])]
        self.regs = [[0, 0, 0], [0, 0, 0]]
        self.drum = None

    def start(self):
        """Start the song `self.song` from its top."""
        song = self.data['songs'][self.song]
        streams = song['bytes']
        self.voices = [Voice(streams[0], VOICE_SEL[0]), Voice(streams[1], VOICE_SEL[1])]
        self.drum = None
        if song.get('drum_bytes'):
            self.drum = {'stream': song['drum_bytes'], 'pos': 0, 'wait': 0, 'sound': 0, 'row': 0}

    def drums(self):
        """Play one frame of the drums.

        When the wait is up we read the next byte, and while a sound is playing, its row goes
        to channel 0 over the bass.
        """
        drum = self.drum
        if drum['wait'] == 0:
            while drum['pos'] < len(drum['stream']):
                byte = drum['stream'][drum['pos']]
                drum['pos'] += 1
                if byte == 0:
                    # The end. A looped song starts the drums over (only Engine has `loop`,
                    # and a stream that's nothing but the $00 would go round forever).
                    # Otherwise there's nothing more to read.
                    if getattr(self, 'loop', False) and len(drum['stream']) > 1:
                        drum['pos'] = 0
                        continue
                    drum['pos'] = len(drum['stream'])
                    break
                if byte >> 5:
                    drum['sound'], drum['row'] = byte >> 5, 0
                drum['wait'] = byte & 0x1F
                break
        if drum['sound']:
            rows = self.data['kit_rows'][drum['sound'] - 1]
            self.regs[0] = list(rows[drum['row']])
            drum['row'] += 1
            if drum['row'] == len(rows):
                drum['sound'] = 0
        if drum['wait']:
            drum['wait'] -= 1

    def voice(self, voice, channel, loop=False):
        """Play one frame of a voice on its channel.

        With `loop` on, a voice that reaches its end starts over from the top of its stream.
        """
        data = self.data
        if voice.flags & 1:
            # It's ended, so it stays quiet
            self.regs[channel][1] = 0
            return
        if voice.left == 0:
            # The last rest or note is over: read events until we get the next one
            while True:
                byte = voice.fetch()
                if byte & 0x60 == 0x60:
                    # Bits 5 and 6 both set: a control byte, and its low 5 bits say which
                    code = byte & 0x1F
                    if code == 0:
                        voice.flags = 0x40              # a rest
                        voice.left = voice.fetch()
                        break
                    if code == 1:
                        voice.env = voice.fetch()
                        continue
                    if code == 2:
                        voice.att = voice.fetch()
                        continue
                    # Anything else is the end
                    if loop:
                        voice.pos = 0                   # a looped song goes back to the top
                        continue
                    voice.flags = 1
                    self.regs[channel][1] = 0
                    return
                # A note. Its envelope starts over unless the note before was slurred into it.
                voice.audf = byte & 0x1F
                voice.audc = voice.audcs[(byte >> 5) & 3]
                if not voice.flags & 0x80:
                    voice.age = 0
                voice.flags = byte & 0x80
                voice.left = voice.fetch()
                break

        # The volume: nothing during a rest. Otherwise it's the envelope at the note's age,
        # minus the attenuation, and silent for the release at the end unless it's slurred.
        volume = 0
        if not voice.flags & 0x41:
            env = voice.env
            index = min(voice.age, data['env_len'][env] - 1)
            volume = max(0, data['env_vol'][env][index] - voice.att)
            if not voice.flags & 0x80 and data['env_rel'][env] >= voice.left:
                volume = 0
            if voice.age != 255:
                voice.age += 1
        voice.left -= 1
        self.regs[channel] = [voice.audc, volume, voice.audf]

    def frame(self, pressed=None):
        """Play one frame: the switches first, then the music. Gives back the registers."""
        count = len(self.data['songs'])
        if pressed == 'reset':
            self.song, self.pause = 0, PAUSE_SWITCH
        elif pressed == 'select':
            self.song, self.pause = (self.song + 1) % count, PAUSE_SWITCH
        if self.pause:
            # Waiting: stay quiet, and start the song when the wait runs out
            self.pause -= 1
            self.regs[0][1] = self.regs[1][1] = 0
            if not self.pause:
                self.start()
        else:
            self.voice(self.voices[0], 0)
            self.voice(self.voices[1], 1)
            if self.drum:
                self.drums()
            # When the melody ends, wait and then go on to the next song
            if self.voices[1].flags & 1:
                self.song, self.pause = (self.song + 1) % count, PAUSE_SONG
        return tuple(tuple(regs) for regs in self.regs)


class Engine(Player):
    """The game's player (player/midi2tia.asm), frame for frame.

    Call init(song) to start a song, then play() once a frame. play() gives back the sound
    registers as they stand after the frame's writes: ((AUDC0, AUDV0, AUDF0),
    (AUDC1, AUDV1, AUDF1)). `done` is True once a song that doesn't loop has ended, or if no
    song was ever started.
    """

    def __init__(self, data):
        super().__init__(data)
        self.done, self.loop = True, False

    def init(self, song):
        entry = self.data['songs'][song]
        self.song, self.loop, self.done = song, entry['loop'], False
        streams = entry['bytes']
        self.voices = [Voice(streams[0], VOICE_SEL[0]), Voice(streams[1], VOICE_SEL[1])]
        self.drum = None
        if entry.get('drum_bytes'):
            self.drum = {'stream': entry['drum_bytes'], 'pos': 0, 'wait': 0, 'sound': 0, 'row': 0}
        self.regs[0][1] = self.regs[1][1] = 0

    def play(self):
        if self.done:
            self.regs[0][1] = self.regs[1][1] = 0
        else:
            self.voice(self.voices[0], 0, self.loop)
            self.voice(self.voices[1], 1, self.loop)
            if self.drum:
                self.drums()
            if self.voices[1].flags & 1:
                self.done = True
        return tuple(tuple(regs) for regs in self.regs)


class Demo:
    """The demo ROM's music (player/demo.asm), frame for frame.

    It's `Engine` playing the songs in the first version's order: PAUSE_START, then the songs
    in turn, with PAUSE_SONG after each one that ends. Game Select goes to the next song and
    Game Reset to song 0, each after PAUSE_SWITCH. A looped song keeps playing until you
    press a switch. frame(pressed) works like Player.frame and gives back the registers.
    """

    def __init__(self, data):
        self.engine = Engine(data)
        self.count = len(data['songs'])
        self.song, self.pause = 0, PAUSE_START

    def frame(self, pressed=None):
        engine = self.engine
        if pressed == 'reset':
            self.song, self.pause = 0, PAUSE_SWITCH
        elif pressed == 'select':
            self.song, self.pause = (self.song + 1) % self.count, PAUSE_SWITCH
        if self.pause:
            self.pause -= 1
            engine.regs[0][1] = engine.regs[1][1] = 0
            if not self.pause:
                engine.init(self.song)
        else:
            engine.play()
            if engine.done:
                self.song, self.pause = (self.song + 1) % self.count, PAUSE_SONG
        return tuple(tuple(regs) for regs in engine.regs)


def engine_rows(data, song, frames=None):
    """Run one song through Engine and collect each channel's registers, frame by frame.

    Without `frames`, it stops when the song ends and leaves out the frame it ends on, the
    same as song_rows. A looped song never ends, so for one of those, say how many `frames`
    you want. Gives back (channel 0's rows, channel 1's rows).
    """
    engine = Engine(data)
    engine.init(song)
    rows0, rows1 = [], []
    while frames is None or len(rows0) < frames:
        regs0, regs1 = engine.play()
        if engine.done and frames is None:
            break                   # the frame it ends on isn't kept, same as song_rows
        rows0.append(regs0)
        rows1.append(regs1)
    return rows0, rows1


def song_rows(data, song):
    """Run one song through Player, from its first frame to its end.

    Gives back (channel 0's rows, channel 1's rows).
    """
    player = Player(data)
    # A wait of 1 frame, so the first frame() starts the song
    player.song, player.pause = song, 1
    player.frame()
    rows0, rows1 = [], []
    while True:
        regs0, regs1 = player.frame()
        if player.pause:
            break                   # it's ended and started waiting for the next song
        rows0.append(regs0)
        rows1.append(regs1)
    return rows0, rows1


def size(song):
    """How many bytes a song's streams take: both voices plus its drums."""
    return len(song['bytes'][0]) + len(song['bytes'][1]) + len(song.get('drum_bytes') or [])
