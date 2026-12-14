; demo.asm: a 4K ROM that plays midi2tia songs over a black screen (DASM).
; Copyright (c) 2026 Newbroo Games LLC. MIT license: LICENSE, in this folder.
; SPDX-License-Identifier: MIT
;
; A small example of the player in a real frame, and the ROM the checks run. Its songs are
; midi2tia's demo_songs.h and demo_songs.asm. To assemble it, point -I at the songs' folder,
; at this folder and at the folder with DASM's vcs.h:
;       dasm demo.asm -f3 -I<songs> -I<player> -I<dasm> -odemo.bin
;
; At power-up it waits PAUSE_START frames, then plays song 0. When a song ends, it waits
; PAUSE_SONG frames and plays the next one (back to song 0 after the last). A looped song
; plays until you press a switch. Game Select skips to the next song and Game Reset goes back
; to song 0, each after PAUSE_SWITCH silent frames (holding a switch down only counts once).
; (m2t/player.py's Demo does the same thing in Python.)
;
; Each frame is 262 lines: 3 of VSYNC, 37 of VBLANK (the switches and the music go here,
; timed with TIM64T), 192 black picture lines and 30 of overscan. Every line ends with a
; WSYNC.

        processor 6502
        include "vcs.h"
        include "demo_songs.h"

PAUSE_START  = 30               ; frames of quiet at power-up (half a second)
PAUSE_SONG   = 90               ; between songs (a second and a half)
PAUSE_SWITCH = 20               ; after Game Select or Game Reset

; ---------------------------------------------------------------- RAM
        SEG.U ram
        ORG $80
Song    ds 1                    ; the song that's playing, or the one up next
Pause   ds 1                    ; silent frames left before Song starts (0: it's playing)
LastSwitches ds 1               ; SWCHB as it was last frame (a bit is 1 while its switch is up)
        include "midi2tia_ram.h"
RamEnd                          ; (the first byte nobody uses: the stack has the rest)

        SEG code
        ORG $F000

; ---------------------------------------------------------------- start
Start   sei
        cld
        ldx #0
        txa
.clear  dex                     ; clear all of zero page (the TIA and the RAM), and leave
        txs                     ; the stack pointer at $FF
        pha
        bne .clear
        lda SWCHB               ; a switch already held down at power-up doesn't count as
        sta LastSwitches        ; a press
        lda #PAUSE_START
        sta Pause

; ---------------------------------------------------------------- the frame
Frame   lda #2
        sta WSYNC               ; (this ends the overscan's last line)
        sta VSYNC               ; line 0
        sta VBLANK
        sta WSYNC
        sta WSYNC
        sta WSYNC
        lda #0
        sta VSYNC               ; line 3
        lda #44                 ; runs out (44 - 1) * 64 + 1 cycles after the second
        sta TIM64T              ; write: line 39, about cycle 35
        sta TIM64T              ; (written twice, so it's never lost on a wrap)
        sta HMCLR               ; (harmless here: a mark for the checks, the music's start)
        jsr Music
        sta HMCLR               ; (and its end)
.vblank lda INTIM               ; wait out the rest of VBLANK
        bne .vblank
        sta WSYNC               ; line 39 ends
        lda #0
        sta VBLANK
        ldx #192
.pic    sta WSYNC               ; lines 40-231, black
        dex
        bne .pic
        lda #2
        sta VBLANK
        ldx #29
.over   sta WSYNC               ; lines 232-260, the overscan
        dex
        bne .over
        jmp Frame               ; (Frame's first WSYNC ends line 261)

; ---------------------------------------------------------------- the music
; Once a frame: check the switches, then play the song (or count down the pause before it).
Music   SUBROUTINE
        lda SWCHB
        tay
        eor #$FF                ; a bit is 1 if that switch is down now...
        and LastSwitches        ; ...and was up last frame: a new press
        sty LastSwitches
        lsr                     ; bit 0: Game Reset
        bcc .noReset
        lda #0                  ; back to song 0
        sta Song
        beq .switched           ; (always taken: A is 0)
.noReset
        lsr                     ; bit 1: Game Select
        bcc .noSelect
        jsr NextSong
.switched
        lda #PAUSE_SWITCH       ; either way, a short quiet pause first
        sta Pause
.noSelect
        lda Pause
        beq .play
        dec Pause               ; in a pause: keep quiet
        lda #0
        sta AUDV0
        sta AUDV1
        lda Pause
        bne .done
        lda Song                ; the pause's last frame: start the song (a jmp, so
        jmp M2T_Init            ; M2T_Init's rts returns from here too)
.play   jsr M2T_Play
        lda M2T_Playing
        bne .done
        jsr NextSong            ; the song has ended: on to the next, after a pause
        lda #PAUSE_SONG
        sta Pause
.done   rts

; Move Song on to the next one, back to 0 after the last
NextSong SUBROUTINE
        ldx Song
        inx
        cpx #M2T_SONGS
        bcc .ok
        ldx #0
.ok     stx Song
        rts

; ---------------------------------------------------------------- the player and the songs
PlayerStart
        include "midi2tia.asm"
        include "demo_songs.asm"

; How much room is left (midi2tia reads this line to tell you), and stop if the songs don't
; fit or the RAM would crowd out the stack
        ECHO "ROM bytes free:", [$FFFC - *]d
        IF * > $FFFC
          ECHO "the ROM is full"
          ERR
        ENDIF
        IF RamEnd > $F8
          ECHO "the RAM leaves under 8 bytes for the stack"
          ERR
        ENDIF

; Where the 6507 starts: the reset address, and the same again for a BRK
        ORG $FFFC
        .word Start
        .word Start
