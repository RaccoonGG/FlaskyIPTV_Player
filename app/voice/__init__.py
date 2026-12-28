"""Dota 2 voice chat transcription (optional, experimental feature).

capture.py   audio of dota2.exe via Windows 'process loopback' (no virtual cards)
engine.py    installs the built-in engine (libraries), prepares CUDA/the Whisper model and loads it
service.py   ties everything together: segments, transcribes with Whisper and delivers the text
"""
