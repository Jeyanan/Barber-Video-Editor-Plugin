---
name: barber-video-editing
description: Assemble local short-form vertical videos with unique source clips, natural colors, beat-synced captions and smooth transitions.
---

Use the bundled Python CLI and README.md in the plugin root. Work in the user's
chosen media directory. Require FFmpeg and FFprobe on PATH. Copy only the generic
example configuration into that directory, then customize its media paths and cut
times from the user's instructions. Run the plugin's assemble_video.py with
--config pointing to the local configuration. Keep private footage, credentials,
configs and rendered exports outside this plugin's Git repository. Inspect the
export and report frame-grid rounding honestly. Never claim millisecond visual
precision in a 30 fps export.
