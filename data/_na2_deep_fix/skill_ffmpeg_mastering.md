# Skill: Programmatic FFmpeg Video & Audio Mastering

## Production Video Encoding Standard
- **Video Codec:** `libx264`, `-pix_fmt yuv420p`, `-movflags +faststart` (instant web/Electron `<video>` playback & seeking).
- **Resolution:** `1080x1920` (9:16 Reels/Shorts), `1920x1080` (16:9 YouTube/Desktop), `1080x1080` (1:1 Feed).
- **Zero CMD Popups on Windows:** Always execute `ffmpeg` / `ffprobe` with `CREATE_NO_WINDOW` (`0x08000000`) and `-loglevel error`.

## Broadcast Audio & Pacing Standard
- **Loudness Normalization:** Target `-14 LUFS` integrated loudness (`-af loudnorm=I=-14:TP=-1.5:LRA=11`) for Reels/TikTok/YouTube parity.
- **Music Ducking:** Keep background music bed `-18 dB` to `-20 dB` below narration/voiceover.
- **Mandatory `ffprobe` QA Gate:** Verify `video` stream (`h264`), `audio` stream (`aac`), exact duration, and `size_bytes > 20KB` before reporting completion. Never return a script-only `.zip`/`.rar` when the user asked for a video.
