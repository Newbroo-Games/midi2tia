# This file is part of midi2tia, a MIDI-to-TIA music tool for the Atari 2600.
# Copyright (C) 2026 Newbroo Games LLC
# SPDX-License-Identifier: GPL-2.0-or-later
#
# midi2tia is free software; you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation; either version 2 of
# the License, or (at your option) any later version. It comes with NO WARRANTY: see LICENSE.
"""midi2tia: a MIDI file played on the Atari 2600's TIA.

    python midi2tia.py SONG.mid --list
        the file's parts (one for each track and channel with notes): instrument, name,
        notes, range, chords, bars; and the command to hear it

    python midi2tia.py SONG.mid --melody 2 --bass 3 [options]
        the melody from part 2 and the bass from part 3, fitted to the TIA's pitches:
        out/SONG.wav (as Stella would play it) and out/SONG.txt (the tuning report);
        with --asm also out/SONG.h and out/SONG.asm, the song for the 6502 player
        (player/midi2tia.asm)

    python midi2tia.py --songs music.txt
        several songs into one data file for a game: music.txt holds one song a line, its
        MIDI file (relative to the list's folder) and its options as above ('#' starts a
        comment); song 0 is the first line. Writes each song's WAV and report, and
        out/music.h and out/music.asm

Options:
    --split HOW       for a part with both hands in it (the melody and the bass the same
                      part). deal (the default): a note on top of what sounds goes to the
                      melody, one at the bottom to the bass, a note sounding alone to the
                      voice whose last note was nearer. Or a key (C4, F#3, Bb2, or a MIDI
                      number): the melody from that key up, the bass below it.
    --bars 1-8,21-24  the bars to play, in order (a pickup counts as bar 1). Default: all.
    --fpq N           frames a quarter note (60 frames a second; 3600 / N bpm). Default:
                      the file's own tempo, rounded so its notes land on whole frames.
    --lines RULE      sounding (default): a note joins the melody (bass) only if no note
                      above (below) it is sounding; onset (the older rule): the top
                      (bottom) of the notes starting together joins.
    --mel-shift 15-16.3:+12,21:+12   move the melody's notes in those bars (the file's own
                      bar numbers; 16.3 is bar 16's third beat) by that many semitones;
                      --bass-shift the same for the bass
    --env-mel NAME, --env-bass NAME   the notes' volume shapes (see --envelopes)
    --velocity N      softer notes quieter: N volume levels down for each halving of the
                      MIDI velocity under the voice's loud notes (most notes as loud or
                      softer than them: 90%), at most 6 levels; a change under 2 levels is
                      not made. Default 3 (gentle); 0 turns it off. Each change costs 2 bytes;
                      a file with every note at one velocity costs nothing
    --drums 3         the drums from that part (or parts, 3,7): General MIDI's drum keys
                      onto a kit of TIA sounds that borrow the bass's channel for a few
                      frames a hit, the bass going on underneath
    --kit NAME        the drum sounds (default short; --kits lists them)
    --tail N          frames the last notes ring on (default 60)
    --no-fade         end on the notes' own envelope instead of a fade
    --no-fold-bass    turn off the fold (on by default): a bass note a quarter tone or
                      more off pitch drops an octave when the TIA has a pitch nearer to
                      it there (its pitches sit closer together low down), so high
                      arpeggio notes come out in tune
    --no-bass-under   turn off keeping the bass under the melody (on by default): a bass
                      note that would start on the melody's note, above it, or a whole
                      tone or less under it drops an octave (the fit sets each voice's
                      octave on its own, which can squeeze the voices together)
    --loop            the song plays again from its top with no gap, until the game starts
                      another (no ending: --tail and the fade don't apply); the WAV plays
                      it twice
    --key N, --detune N   fix the transposition (semitones) or the detune (cents)
    --rom             also a 4K demo ROM of the songs, out/NAME.bin (player/demo.asm: Game
                      Select the next song, Game Reset the first), to hear in Stella; it
                      needs DASM, the 6502 assembler, with its vcs.h
    --dasm PATH       DASM's program (default: dasm on the PATH)
    --asm             also the song for the 6502 player: out/NAME.h and out/NAME.asm
    --name NAME       the output files' name (default: the MIDI file's, or the song list's);
                      in a song list, the song's name in the data
    --out DIR         where everything goes (default: out)
    --no-wav          the report only
    --envelopes       list the volume shapes;  --kits  list the drum kits
    -h, --help        this text

Standard library only (Python 3.8 or later). The how-to: docs/how-to.md.
"""
import argparse
import os
import shlex
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from m2t import VERSION, smf, arrange, asm, drums, envelopes, player, report, tia   # noqa: E402


def parse_bars(text):
    """Turn '1-8,21-24' into [(1, 8), (21, 24)]. A lone bar like '5' becomes (5, 5)."""
    bars = []
    for chunk in text.split(','):
        first, _, last = chunk.strip().partition('-')
        bars.append((int(first), int(last or first)))
    return bars


def parse_parts(text):
    """Turn '3,7' into [3, 7]."""
    return [int(part) for part in text.split(',')]


def parse_shift(text):
    """Read a --mel-shift or --bass-shift, like '15-16.3:+12,21:-12'.

    That one comes back as [(15, (16, 3), 12), (21, 21, -12)]: the bars to move and by how
    many semitones. A plain number is a whole bar; 16.3 means bar 16's third beat, for when
    the move starts or stops in the middle of a bar.
    """
    def spot(where):
        bar, _, beat = where.strip().partition('.')
        return (int(bar), int(beat)) if beat else int(bar)
    shifts = []
    for chunk in text.split(','):
        bars, _, semitones = chunk.partition(':')
        start, _, stop = bars.strip().partition('-')
        shifts.append((spot(start), spot(stop or start), int(semitones)))
    return shifts


def show_at(spot):
    """Write a bar back the way you'd type it: 16, or 16.3 for a bar and beat."""
    return '%d.%d' % spot if isinstance(spot, tuple) else str(spot)


def parser():
    """All the command line's options.

    We print the help text (the docstring at the top) ourselves, so argparse's own -h is off.
    """
    cli = argparse.ArgumentParser(prog='midi2tia', add_help=False,
                                  usage='python midi2tia.py SONG.mid --list   (-h for every option)',
                                  description='A MIDI file played on the Atari 2600\'s TIA.')
    cli.add_argument('-h', '--help', action='store_true')
    cli.add_argument('midi', nargs='?')
    cli.add_argument('--list', action='store_true')
    cli.add_argument('--envelopes', action='store_true')
    cli.add_argument('--kits', action='store_true')
    cli.add_argument('--songs')
    cli.add_argument('--asm', action='store_true')
    cli.add_argument('--loop', action='store_true')
    cli.add_argument('--rom', action='store_true')
    cli.add_argument('--dasm')
    cli.add_argument('--drums', type=parse_parts)
    cli.add_argument('--kit', default=drums.DEFAULT_KIT)
    cli.add_argument('--melody', type=parse_parts)
    cli.add_argument('--bass', type=parse_parts)
    cli.add_argument('--split', type=lambda text: 'deal' if text == 'deal' else smf.key_of(text))
    cli.add_argument('--bars', type=parse_bars)
    cli.add_argument('--fpq', type=int)
    cli.add_argument('--lines', choices=('sounding', 'onset'), default='sounding')
    cli.add_argument('--mel-shift', type=parse_shift, default=[])
    cli.add_argument('--bass-shift', type=parse_shift, default=[])
    cli.add_argument('--env-mel', default='piano_m')
    cli.add_argument('--env-bass', default='arp_b')
    cli.add_argument('--velocity', type=float, default=3)
    cli.add_argument('--tail', type=int, default=60)
    cli.add_argument('--no-fade', action='store_true')
    # The fold and keeping the bass under are both on unless you turn them off
    cli.add_argument('--fold-bass', dest='fold_bass', action='store_true', default=True)
    cli.add_argument('--no-fold-bass', dest='fold_bass', action='store_false')
    cli.add_argument('--bass-under', dest='bass_under', action='store_true', default=True)
    cli.add_argument('--no-bass-under', dest='bass_under', action='store_false')
    cli.add_argument('--key', type=int)
    cli.add_argument('--detune', type=int)
    cli.add_argument('--out', default='out')
    cli.add_argument('--name', help='the output files\' name (default: the MIDI file\'s)')
    cli.add_argument('--no-wav', action='store_true')
    return cli


def prepare(args):
    """Get one song ready from its options.

    This reads the MIDI file, picks out the melody, the bass and any drums, and writes the
    top lines of the song's report as it goes. You get back two things: the song's entry
    for player.build, and (song, spec, header), which outputs() needs later for the report.
    """
    song = smf.read(args.midi)
    song_name = args.name or os.path.splitext(os.path.basename(args.midi))[0]

    # Catch the easy mistakes first
    if args.melody is None or args.bass is None:
        raise ValueError('%s: give both --melody and --bass (--list shows the parts)' % args.midi)
    if args.kit not in drums.KITS:
        raise ValueError('no kit %r (--kits lists them)' % args.kit)
    for name in (args.env_mel, args.env_bass):
        if name not in envelopes.ENVELOPES:
            raise ValueError('no envelope %r (--envelopes lists them)' % name)

    mel_parts = [song.part(number) for number in args.melody]
    bass_parts = [song.part(number) for number in args.bass]
    header = ['midi2tia %s: %s' % (VERSION, args.midi)]
    # If the melody and the bass come out of the same part, deal its notes between them
    split = args.split
    if split is None and set(args.melody) & set(args.bass):
        split = 'deal'
    melody_notes = [part['notes'] for part in mel_parts]
    bass_notes = [part['notes'] for part in bass_parts]

    # Pick a tempo in whole frames from every part we'll play, drums too
    all_notes = [song.part(number)['notes']
                 for number in sorted(set(args.melody) | set(args.bass) | set(args.drums or []))]
    fpq, steps, off_grid = arrange.suggest_fpq(song, all_notes, args.bars)
    if args.fpq:
        fpq = args.fpq

    # Everything arrange() needs to know
    spec = {'melody_from': melody_notes, 'bass_from': bass_notes, 'split': split,
            'lines': args.lines, 'bars': args.bars, 'fpq': fpq,
            'env': {'mel': args.env_mel, 'bass': args.env_bass},
            'tail': 0 if args.loop else args.tail,
            'mel_shift': args.mel_shift, 'bass_shift': args.bass_shift,
            'velocity': args.velocity}
    if not args.no_fade and not args.loop:
        spec['final_env'] = {'mel': 'fade_m', 'bass': 'fade_b'}
    # --key and --detune pin the fit's transpose ('t') and detune ('d')
    force = {}
    if args.key is not None:
        force['t'] = args.key
    if args.detune is not None:
        force['d'] = args.detune
    if force:
        spec['force'] = force

    # The report's header: which parts, which bars, the tempo, the envelopes
    def describe(parts):
        return ', '.join('part %d (%s)' % (part['n'], smf.instrument(part)) for part in parts)
    split_at_key = split is not None and split != 'deal'
    header.append('melody: %s%s; bass: %s%s%s' % (
        describe(mel_parts), ', from %s up' % smf.name(split) if split_at_key else '',
        describe(bass_parts), ', below %s' % smf.name(split) if split_at_key else '',
        '; the notes dealt between them' if split == 'deal' else ''))
    # With no --bars it's the whole song: -(-a // b) divides rounding up, so a last bar
    # that's only partly filled still counts
    bars = args.bars or [(1, -(-song.end_tick() // song.bar_ticks()))]
    header.append('bars %s; %d frames a quarter (%.0f bpm; the file\'s own is %.0f), %s; lines: %s' % (
        ','.join('%d-%d' % span for span in bars), fpq, 3600.0 / fpq, 60e6 / song.first_tempo(),
        'a note grid of 1/%d of a quarter, %d notes off it' % (steps, off_grid) if not args.fpq
        else 'set by --fpq',
        args.lines))
    header.append('envelopes: melody %s, bass %s%s' % (
        args.env_mel, args.env_bass,
        '; it loops: from its top again with no gap (the WAV plays it twice)' if args.loop else
        '' if args.no_fade else ', fading out over the last %d frames' % args.tail))
    if args.velocity:
        header.append('velocity: softer notes %g levels down a halving under the loud notes '
                      '(at most %d)' % (args.velocity, arrange.VEL_MOST))
    for voice, shifts in (('melody', args.mel_shift), ('bass', args.bass_shift)):
        if shifts:
            # Each shift is (from, to, semitones); see parse_shift
            header.append('%s moved: %s' % (voice, ', '.join(
                '%s-%s %+d' % (show_at(shift[0]), show_at(shift[1]), shift[2])
                if shift[0] != shift[1] else '%s %+d' % (show_at(shift[0]), shift[2])
                for shift in shifts)))

    # Now the real work: pick out the voices, then the drums if there are any
    voices = arrange.arrange(song, spec)
    entry = {'name': song_name, 'voices': voices, 'force': spec.get('force'),
             'fold': args.fold_bass, 'apart': args.bass_under, 'loop': args.loop, 'kit': None}
    if args.drums:
        drum_parts = [song.part(number) for number in args.drums]
        entry['drums'], stats = drums.hits(song, [part['notes'] for part in drum_parts], spec,
                                           drums.KITS[args.kit])
        entry['drum_info'] = {'parts': describe(drum_parts), 'kit': args.kit, 'stats': stats}
        entry['kit'] = args.kit
    return entry, (song, spec, header)


def build_all(entries):
    """Put the songs together into one data set with player.build.

    They share one set of envelopes (just the ones they use) and at most one drum kit.
    """
    kits = {entry['kit'] for entry in entries if entry['kit']}
    if len(kits) > 1:
        raise ValueError('the songs use the kits %s: one data file holds one kit'
                         % ', '.join(sorted(kits)))
    # An ('env', name) event is where a voice switches to that envelope
    used = {event[1]
            for entry in entries for events in entry['voices'].values() for event in events
            if event[0] == 'env'}
    # Keep them in ENVELOPES' own order, not the order the songs happen to use them
    envs = {name: envelopes.ENVELOPES[name] for name in envelopes.ENVELOPES if name in used}
    return player.build(entries, envs, drums.KITS[kits.pop()] if kits else None, steps=True)


def outputs(data, i, info, out, wav=True, quiet=False):
    """Write song number i's report, and its WAV unless wav is off.

    `info` is the (song, spec, header) that prepare() handed back. With quiet on, we don't
    print the top of the report, just where the files went (a song list does that, so the
    screen doesn't fill up).
    """
    song, spec, header = info
    built = data['songs'][i]
    lines = report.tuning(data, song, spec, header, i)
    os.makedirs(out, exist_ok=True)
    report_path = os.path.join(out, built['name'] + '.txt')
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    if not quiet:
        # Just the report's first block, up to its first blank line
        print('\n'.join(lines[:lines.index('') if '' in lines else len(lines)]))
    print('report: ' + report_path)
    if wav:
        # A looping song never ends, so the WAV plays it through twice
        if built['loop']:
            channel0, channel1 = player.engine_rows(data, i, 2 * built['frames'])
        else:
            channel0, channel1 = player.song_rows(data, i)
        wav_path = os.path.join(out, built['name'] + '.wav')
        tia.write_wav(wav_path, tia.render(channel0, channel1))
        print('wav:    ' + wav_path)


def write_asm(data, base, made_by):
    """Write the songs as DASM source (base.h and base.asm), and say how big they came out."""
    h_path, asm_path = asm.write(data, base, made_by)
    tables, envs, kit, streams = asm.size(data)
    print('asm:    %s, %s (%d bytes: tables %d, envelopes %d, kit %d, songs %d)' % (
        h_path, asm_path, tables + envs + kit + streams, tables, envs, kit, streams))
    # 'steps' lists the envelopes that came out smaller written straight into the songs
    if data.get('steps'):
        print('        written as volume steps in the songs, smaller than their tables: %s'
              % ', '.join(data['steps']))


def make_rom(data, base, dasm):
    """Build the 4K demo ROM (player/demo.asm) with these songs in it, as base.bin."""
    # Find DASM, and the vcs.h that came with it
    dasm_exe = dasm or shutil.which('dasm')
    if not dasm_exe or not os.path.exists(dasm_exe):
        raise ValueError('--rom needs DASM: give --dasm PATH, or put dasm on the PATH')
    dasm_dir = os.path.dirname(os.path.abspath(dasm_exe))
    includes = [folder for folder in (dasm_dir, os.path.join(dasm_dir, 'machines', 'atari2600'))
                if os.path.exists(os.path.join(folder, 'vcs.h'))]
    if not includes:
        raise ValueError('vcs.h is not beside DASM (%s) or in its machines/atari2600' % dasm_dir)

    # The songs go in a folder of their own, where demo.asm will find them
    work_dir = base + '_rom'
    asm.write(data, os.path.join(work_dir, 'demo_songs'), 'for the demo ROM')
    rom = base + '.bin'
    result = subprocess.run(
        [dasm_exe, os.path.join(HERE, 'player', 'demo.asm'), '-f3', '-I' + work_dir,
         '-I' + os.path.join(HERE, 'player')]
        + ['-I' + folder for folder in includes] + ['-o' + rom],
        capture_output=True, text=True)

    # DASM prints how many bytes are left free; below zero means the songs didn't fit
    free_counts = [line.split(':')[-1].strip() for line in result.stdout.splitlines()
                   if 'bytes free' in line]
    if free_counts and free_counts[0].lstrip('-').isdigit() and int(free_counts[0]) < 0:
        raise ValueError('the songs are %d bytes too many for the 4K demo ROM: fewer songs, '
                         'or fewer bars (--bars)' % -int(free_counts[0]))
    if result.returncode or not os.path.exists(rom) or os.path.getsize(rom) != 4096:
        # Show the last few lines DASM printed, which is usually where the trouble is
        last_lines = [line for line in (result.stdout + result.stderr).splitlines()
                      if line.strip()][-4:]
        raise ValueError('DASM could not build the ROM: %s' % ' / '.join(last_lines))
    free = [line.split(':')[-1].strip() for line in result.stdout.splitlines()
            if 'bytes free' in line]
    print('rom:    %s (%s bytes free)' % (rom, free[0] if free else '?'))


def song_lines(path):
    """Read a song list.

    It's one song a line: the MIDI file, then its options, just like on the command line.
    Blank lines and lines starting with # are skipped. You get back (line number, the
    line's words) for each song.
    """
    songs = []
    with open(path, encoding='utf-8') as f:
        for number, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            # shlex in non-POSIX mode keeps a quoted word's quotes, so we take them off here
            words = [word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in '"\''
                     else word
                     for word in shlex.split(line, posix=False)]
            songs.append((number, words))
    if not songs:
        raise ValueError('%s: no songs in it' % path)
    return songs


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)

    if args.help:
        print(__doc__)
        return 0

    # --envelopes and --kits just list what there is and stop
    if args.envelopes:
        for name, (volumes, release) in envelopes.ENVELOPES.items():
            print('%-8s %3d frames, release %d: %s' % (name, len(volumes), release,
                                                       ' '.join(map(str, volumes[:24]))
                                                       + (' ...' if len(volumes) > 24 else '')))
        return 0
    if args.kits:
        for name, kit in drums.KITS.items():
            print('%-7s %s' % (name, drums.KIT_NOTES[name]))
            for sound, rows in kit.items():
                print('          %-9s %2d frames  %s' % (
                    sound, len(rows), ' '.join('%d,%d,%d' % row for row in rows)))
        return 0

    # A song list: every song in it goes into one data file
    if args.songs:
        list_dir = os.path.dirname(os.path.abspath(args.songs))
        entries, infos = [], []
        for line_number, words in song_lines(args.songs):
            song_args = cli.parse_args(words)
            if not song_args.midi:
                raise ValueError('%s line %d: no MIDI file' % (args.songs, line_number))
            # A MIDI file in the list is found from the list's own folder
            if not os.path.isabs(song_args.midi):
                song_args.midi = os.path.join(list_dir, song_args.midi)
            entry, info = prepare(song_args)
            entries.append(entry)
            infos.append(info)
        data = build_all(entries)
        for i, info in enumerate(infos):
            outputs(data, i, info, args.out, not args.no_wav, quiet=True)
        name = args.name or os.path.splitext(os.path.basename(args.songs))[0]
        write_asm(data, os.path.join(args.out, name), 'from %s' % os.path.basename(args.songs))
        if args.rom:
            make_rom(data, os.path.join(args.out, name), args.dasm)
        return 0

    if not args.midi:
        cli.print_usage()
        return 2

    # No parts picked yet: show what's in the file, and guess a command to try
    if args.list or (args.melody is None and args.bass is None):
        song = smf.read(args.midi)
        print('\n'.join(report.listing(song, args.midi)))
        melody, bass = report.guess_parts(song)
        if melody is not None:
            drum_parts = report.drum_parts(song)
            command = 'python midi2tia.py "%s" --melody %d --bass %d%s' % (
                args.midi, melody, bass,
                ' --drums %s' % ','.join(map(str, drum_parts)) if drum_parts else '')
            print('\nTo hear it (a guess; pick the parts yourself if it is wrong):\n  ' + command)
        return 0

    # One song
    entry, info = prepare(args)
    data = build_all([entry])
    outputs(data, 0, info, args.out, not args.no_wav)
    if args.asm:
        write_asm(data, os.path.join(args.out, entry['name']),
                  'from %s' % os.path.basename(args.midi))
    if args.rom:
        make_rom(data, os.path.join(args.out, entry['name']), args.dasm)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except OSError as error:
        print('midi2tia: %s: %s' % (error.filename, error.strerror))
        sys.exit(2)
    except (KeyError, ValueError) as error:
        # These carry a plain message for the user, so print just that, no traceback
        print('midi2tia: %s' % (error.args[-1] if error.args else error))
        sys.exit(2)
