; midi2tia.asm: the midi2tia music player, for the Atari 2600 (DASM).
; Copyright (c) 2026 Newbroo Games LLC. MIT license: LICENSE, in this folder.
; SPDX-License-Identifier: MIT
;
; This plays the songs midi2tia makes on the TIA's two channels: the bass on channel 0 and
; the melody on channel 1. The drums share channel 0 with the bass. A drum hit takes the
; channel over for its few frames while the bass keeps going underneath, so when the hit is
; done you hear the bass again right where it should be. Every note carries its own register
; values, so the player itself never has to change: any songs midi2tia makes will play on it.
;
; To use it (NAME.h and NAME.asm are the two files midi2tia writes for your songs):
;       include "NAME.h"            ; before the RAM: M2T_SONGS, M2T_DRUMS, the song numbers
;       include "midi2tia_ram.h"    ; in the game's zero-page RAM segment
;       include "midi2tia.asm"      ; in the code
;       include "NAME.asm"          ; the songs, anywhere this code can read
;
;       lda #M2T_SONG_...
;       jsr M2T_Init                ; start that song from the top, both channels silent
;       jsr M2T_Play                ; once a frame (in VBLANK or the overscan)
;       lda M2T_Playing             ; drops to 0 when a song that doesn't loop has ended
;
; Both routines use A, X and Y. While a song plays, M2T_Play writes AUDC, AUDF and AUDV for
; both channels every frame. Once the song is over (or before the first M2T_Init), it just
; keeps AUDV0 and AUDV1 at 0. A looped song (midi2tia's --loop) goes straight back to its top
; with no gap, and never ends.
;
; The song data (m2t/player.py has the whole format, and its Engine follows these same rules
; in Python, frame for frame). Each voice is a stream of events, most of them two bytes:
;   %spp fffff n    a note: AUDF is fffff, AUDC is M2T_SelAudc[channel * 4 + pp], and it
;                   lasts n frames. If s is set, it's slurred into the next note: no
;                   release, and the next note's envelope carries on from this one's age
;   $60 n           a rest of n frames
;   $61 e / $62 a   from now on, this voice's envelope is e / its attenuation is a
;   $63             the end of this voice. The melody's end is the end of the song (or, if
;                   the song loops, where it starts again)
; A note's volume is its envelope's value at the note's age (the envelope's last value once
; the note outlasts it), minus the attenuation, never below 0. A note goes silent for its last
; EnvRel frames, unless it's slurred.
;
; The drum stream is one byte per event:
;   %ddd wwwww      start kit sound ddd now (0: no new sound), and read the next byte
;                   wwwww frames later
;   $00             the end (if the song loops, the drums start again)

; Each voice keeps 9 bytes of RAM, at M2T_V0 or M2T_V1. These are the places in them. The
; code gets at them as M2T_V0 + one of these, with X = 0 for the bass or M2T_VSIZE for the
; melody.
M2T_PTR     = 0                 ; where the voice's next byte is (2 bytes)
M2T_LEFT    = 2                 ; frames left in this event (0: time to read the next one)
M2T_AGE     = 3                 ; frames since the note started (it stops counting at 255)
M2T_ENV     = 4                 ; which envelope the voice is using
M2T_ATT     = 5                 ; the attenuation: how much to take off the volume
M2T_AUDC    = 6                 ; the note's AUDC and AUDF
M2T_AUDF    = 7
M2T_FLAGS   = 8                 ; bit 7: slurred into the next note, bit 6: a rest, bit 0: ended
M2T_VSIZE   = 9

; ---------------------------------------------------------------- M2T_Init
; Start a song from the top, with both channels silent. A = the song's number (0 to
; M2T_SONGS - 1).
M2T_Init SUBROUTINE
        sta M2T_Song
        tay
        lda M2T_BassLo,y        ; point both voices at the start of their streams
        sta M2T_V0+M2T_PTR
        lda M2T_BassHi,y
        sta M2T_V0+M2T_PTR+1
        lda M2T_MelLo,y
        sta M2T_V1+M2T_PTR
        lda M2T_MelHi,y
        sta M2T_V1+M2T_PTR+1
    IF M2T_DRUMS
        lda M2T_DrumLo,y        ; and the drums
        sta M2T_DPtr
        lda M2T_DrumHi,y
        sta M2T_DPtr+1          ; (a high byte of 0 means this song has no drums)
    ENDIF
        lda #0
        ldx #M2T_VSIZE-1-M2T_LEFT
.clear  sta M2T_V0+M2T_LEFT,x   ; zero everything else in both voices
        sta M2T_V1+M2T_LEFT,x
        dex
        bpl .clear
    IF M2T_DRUMS
        sta M2T_DWait
        sta M2T_DSound
    ENDIF
        sta AUDV0
        sta AUDV1
        lda #1
        sta M2T_Playing
        rts

; ---------------------------------------------------------------- M2T_Play
; Call this once a frame.
M2T_Play SUBROUTINE
        lda M2T_Playing
        bne .playing
        sta AUDV0               ; no song playing (A is 0 here), so keep quiet
        sta AUDV1
        rts
.playing
    IF M2T_DRUMS
        jsr M2T_Drums           ; drums first, so the bass knows if a drum has channel 0
    ENDIF
        ldx #0                  ; the bass: voice 0 on channel 0
        ldy #0
        jsr M2T_Voice
        ldx #M2T_VSIZE          ; the melody: voice 1 on channel 1
        ldy #1
        jsr M2T_Voice
        lda M2T_V1+M2T_FLAGS    ; once the melody has ended, so has the song
        lsr
        bcc .done
        lda #0
        sta M2T_Playing
.done   rts

; M2T_Fetch: read voice X's next byte into A and move its pointer on. Y is left alone.
M2T_Fetch SUBROUTINE
        lda (M2T_V0+M2T_PTR,x)
        inc M2T_V0+M2T_PTR,x
        bne .done
        inc M2T_V0+M2T_PTR+1,x
.done   rts

; M2T_Voice: play one frame of a voice. X picks the voice (0 or M2T_VSIZE), Y the channel.
M2T_Voice SUBROUTINE
        sty M2T_Chan
        lda M2T_V0+M2T_FLAGS,x
        lsr
        bcc .live
        lda #0                  ; this voice has ended: just keep it quiet
        sta M2T_Vol
        jmp .vol
.live   lda M2T_V0+M2T_LEFT,x
        beq .fetch
        jmp .play               ; the event is still going (too far away for a branch)

; Time for the next event. A new envelope or attenuation takes no time, so we keep reading
; until we get a note, a rest or the end.
.fetch  jsr M2T_Fetch
        sta M2T_Tmp
        and #$60
        cmp #$60
        bne .note               ; bits 6 and 5 both set means a control, anything else a note
        lda M2T_Tmp             ; a control: its low 5 bits say which one
        and #$1F
        beq .rest
        cmp #3
        bcs .end
        tay                     ; 1 is a new envelope, 2 a new attenuation
        jsr M2T_Fetch
        cpy #1
        bne .att
        sta M2T_V0+M2T_ENV,x
        jmp .fetch
.att    sta M2T_V0+M2T_ATT,x
        jmp .fetch
.end    ldy M2T_Song            ; the end of this voice's stream
        lda M2T_Loop,y
        beq .ended
        cpx #0                  ; the song loops: start this voice's stream over
        bne .mel
        lda M2T_BassLo,y
        sta M2T_V0+M2T_PTR
        lda M2T_BassHi,y
        sta M2T_V0+M2T_PTR+1
        jmp .fetch
.mel    lda M2T_MelLo,y
        sta M2T_V1+M2T_PTR
        lda M2T_MelHi,y
        sta M2T_V1+M2T_PTR+1
        jmp .fetch
.ended  lda #1                  ; it doesn't loop: mark the voice as ended, and go quiet
        sta M2T_V0+M2T_FLAGS,x
        lda #0
        sta M2T_Vol
        jmp .vol
.rest   lda #$40                ; a rest: flag it (which also clears the slur)
        sta M2T_V0+M2T_FLAGS,x
        bne .length             ; (always taken: A is $40)
.note   lda M2T_Tmp             ; a note: AUDF is the low 5 bits
        and #$1F
        sta M2T_V0+M2T_AUDF,x
        lda M2T_Tmp             ; and pp is bits 6 and 5
        lsr
        lsr
        lsr
        lsr
        lsr
        and #3                  ; pp (without the s)
        sta M2T_Vol             ; (M2T_Vol is just somewhere to keep it for a moment)
        lda M2T_Chan            ; AUDC = M2T_SelAudc[channel * 4 + pp]
        asl
        asl
        ora M2T_Vol
        tay
        lda M2T_SelAudc,y
        sta M2T_V0+M2T_AUDC,x
        lda M2T_V0+M2T_FLAGS,x  ; if the note before was slurred into this one, the age
        bmi .keepAge            ; carries on; otherwise this note starts again from 0
        lda #0
        sta M2T_V0+M2T_AGE,x
.keepAge
        lda M2T_Tmp             ; keep this note's slur bit, and clear the other flags
        and #$80
        sta M2T_V0+M2T_FLAGS,x
.length jsr M2T_Fetch           ; the event's second byte: how many frames it lasts
        sta M2T_V0+M2T_LEFT,x

; Work out this frame's volume.
.play   lda #0
        sta M2T_Vol
        lda M2T_V0+M2T_FLAGS,x
        and #$41                ; a rest (or an ended voice) is silent
        bne .write
        ldy M2T_V0+M2T_ENV,x    ; point M2T_Ptr at the voice's envelope
        lda M2T_EnvLo,y
        sta M2T_Ptr
        lda M2T_EnvHi,y
        sta M2T_Ptr+1
        lda M2T_V0+M2T_AGE,x    ; we want the envelope's volume at the note's age...
        cmp M2T_EnvLen,y
        bcc .inEnv
        lda M2T_EnvLen,y        ; ...or its last one, if the note has outlasted it
        sbc #1                  ; (the carry is set: the bcc wasn't taken)
.inEnv  sty M2T_Tmp             ; (hang on to the envelope's number for the release)
        tay
        lda (M2T_Ptr),y
        sec                     ; take off the attenuation, but don't go below 0
        sbc M2T_V0+M2T_ATT,x
        bcs .setVol
        lda #0
.setVol sta M2T_Vol
        lda M2T_V0+M2T_FLAGS,x  ; a slurred note has no release
        bmi .age
        ldy M2T_Tmp
        lda M2T_EnvRel,y        ; any other note is silent for its last EnvRel frames
        cmp M2T_V0+M2T_LEFT,x
        bcc .age
        lda #0
        sta M2T_Vol
.age    lda M2T_V0+M2T_AGE,x    ; the note gets a frame older (stopping at 255)
        cmp #255
        beq .write
        inc M2T_V0+M2T_AGE,x

; Write the channel's registers, unless a drum has channel 0 this frame.
.write  dec M2T_V0+M2T_LEFT,x
        ldy M2T_Chan
    IF M2T_DRUMS
        bne .free               ; channel 1 is always ours
        lda M2T_DSound          ; channel 0 belongs to a drum sound while one plays
        bne .done
.free
    ENDIF
        lda M2T_V0+M2T_AUDC,x
        sta AUDC0,y
        lda M2T_V0+M2T_AUDF,x
        sta AUDF0,y
        lda M2T_Vol
        sta AUDV0,y
.done   rts
.vol    ldy M2T_Chan            ; just the volume this time (a silent, ended voice)
    IF M2T_DRUMS
        bne .free2
        lda M2T_DSound
        bne .done
.free2
    ENDIF
        lda M2T_Vol
        sta AUDV0,y
        rts

    IF M2T_DRUMS
; M2T_Drums: one frame of the drum stream. While a drum sound plays, its row for this frame
; goes straight to channel 0.
M2T_Drums SUBROUTINE
        lda M2T_DPtr+1
        beq .done               ; this song has no drums
        ldx M2T_DSound          ; is a sound playing, and has it played all its rows?
        beq .read
        lda M2T_DRow
        cmp M2T_KitLen-1,x
        bcc .read
        lda #0                  ; yes: it's over, and channel 0 goes back to the bass
        sta M2T_DSound
.read   lda M2T_DWait           ; still waiting for the next byte?
        bne .row
.fetch  ldy #0
        lda (M2T_DPtr),y
        bne .event
        ldy M2T_Song            ; a $00: the end of the drums
        lda M2T_Loop,y
        beq .stop
        lda M2T_DrumLo,y        ; the song loops: back to the top, still in this frame
        sta M2T_DPtr
        lda M2T_DrumHi,y
        sta M2T_DPtr+1
        jmp .fetch
.stop   lda #$FF                ; no loop: read the same end again in 255 frames, and so on,
        sta M2T_DWait           ; so no new hit ever starts
        bne .row                ; (always taken: A is $FF)
.event  inc M2T_DPtr            ; an event: move past it
        bne .split
        inc M2T_DPtr+1
.split  tay
        and #$1F                ; the low 5 bits: frames to wait before the next byte
        sta M2T_DWait
        tya
        lsr                     ; the top 3: the kit sound to start
        lsr
        lsr
        lsr
        lsr
        beq .row                ; 0 is just a wait: whatever's playing keeps going
        sta M2T_DSound
        lda #0
        sta M2T_DRow
.row    ldx M2T_DSound          ; if a sound is playing, its next row goes to channel 0
        beq .countDown
        lda M2T_KitLo-1,x       ; (the sounds count from 1, the tables from 0)
        sta M2T_Ptr
        lda M2T_KitHi-1,x
        sta M2T_Ptr+1
        lda M2T_DRow            ; each row is two bytes
        asl
        tay
        lda (M2T_Ptr),y         ; AUDC * 16 + AUDV
        sta AUDV0               ; (AUDV only keeps the low 4 bits)
        lsr
        lsr
        lsr
        lsr
        sta AUDC0
        iny
        lda (M2T_Ptr),y         ; then AUDF
        sta AUDF0
        inc M2T_DRow
.countDown
        lda M2T_DWait           ; one frame less to wait
        beq .done
        dec M2T_DWait
.done   rts
    ENDIF

; A note's pp picks its AUDC from here: the bass's on channel 0, the melody's on channel 1.
; (pp is never 3, because those bytes are controls, so each fourth entry is only filler.)
M2T_SelAudc
        .byte 12, 6, 1, 0
        .byte 4, 12, 6, 0
M2T_PlayerEnd                   ; the end of the player (its last byte is the one before)
