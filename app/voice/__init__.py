"""Spoken voices and listening for the courtroom.

Speaking
    `local`   Pocket TTS on this machine's CPU. No key, no quota. Each character
              has one reference recording per emotion, and the model follows the
              delivery of the reference it is given.
    `azure`   Azure neural voices with speaking styles (free F0 tier).
    `browser` The player's own browser voice, shaped by emotion.

Listening
    SenseVoice transcribes a juror's question and a small classifier trained on
    top of it reads the tone it was asked in.
"""

from app.voice.service import voice

__all__ = ["voice"]
