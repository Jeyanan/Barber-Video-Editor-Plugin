# Barber Video Editing tool

A standalone local plugin and Python CLI for beat-synced vertical video.
The default export is 1080×1920, 9:16, 30 fps, H.264/yuv420p with Rec.709 tags.
Python uses only its standard library.

## Setup

Install Python 3.9 or newer and a full FFmpeg build with FFprobe on PATH.
Required FFmpeg components include libx264, AAC, drawtext with a usable bold font,
scale, crop, fps, trim, tpad, settb, setpts, concat and xfade. HDR inputs also need
zscale and tonemap. Check your build with `ffmpeg -filters`.

Portable plugin clients discover `plugin.json` and the workflow under `skills/`.
The CLI also runs directly, without a plugin host or an API key. Host installation
is separate from running the CLI.

## Usage

Copy `edit_config.example.json` to a private working directory as
`edit_config.json`. Add your own source files there, edit the configuration, then run

```sh
python3 /path/to/plugin/assemble_video.py --config /path/to/private/edit_config.json
```

All configuration paths resolve relative to the config file. Existing final
exports are replaced only after the new render passes verification. Segment
renders are cached by source path, modification time, size, timing and filter
settings. Caption edits apply in the final composition.

## Configuration

| Field | Meaning |
| --- | --- |
| input_dir | Folder containing the cut sources, default input_clips |
| output_path | MP4 destination, default output/final_cut.mp4 |
| cache_dir | Generated segment cache, default build/segments |
| width / height / fps | Positive integer format values, default 1080 / 1920 / 30 |
| mute_clips | Must be true. Source audio is muted |
| audio_file | Replacement audio path, or null for silent output |
| font_file | Optional path to a bold font file |
| fontsize | Default caption size in pixels, default 72 |
| transition.type | fade, smoothleft, smoothright or slideleft |
| transition.duration | Requested overlap in seconds. Zero uses hard cuts |
| cuts | Ordered array of unique source clips |

Each cut accepts these fields.

| Field | Meaning |
| --- | --- |
| file | Source path relative to input_dir |
| start | In-point in the source, seconds, default 0 |
| timeline_start / timeline_end | Absolute output times. Both are required together and adjacent boundaries must match |
| duration | Positive seconds when explicit timeline fields are omitted |
| caption | UTF-8 text. JSON newlines create intentional line breaks |
| caption_align | left, middle, center or right |
| caption_y_ratio | Vertical center, between 0.1 and 0.9 |
| fontsize | Optional per-cut font size |
| caption_start / caption_end | Caption window relative to its cut |

Do not combine duration and explicit timeline bounds on a cut. Explicit bounds
take priority. The example demonstrates three caption heights forming a pyramid.
Tune each shot manually to avoid people and haircuts. Text is wrapped
conservatively and clamped to 24-pixel canvas margins. Text files contain the
letters, and drawtext expansion is disabled.

## Timing, transitions and color

At 30 fps, visual boundaries are spaced 33.333 ms apart. Absolute timeline
boundaries round upward to the first frame at or after the configured time.
This prevents early starts and cumulative rounding drift. Each cut needs at
least one visible frame. A millisecond timestamp cannot imply millisecond visual
precision at this frame rate.

Segments are normalized before composition. If a source runs out after a valid
in-point, its final frame is cloned to the required length. An in-point beyond
the source is an error. Every source must be distinct, including resolved
symbolic-link aliases.

Transition duration is capped strictly below 45% of the shorter adjacent segment.
Overlaps below two output frames use hard cuts. Outgoing and incoming frame
handles preserve the configured running timeline. The xfade offset is the padded
running duration minus the overlap. Incoming imagery first appears at the cut
boundary. Captions are drawn after all transitions so wipes do not mask letters.

HDR detection uses transfer, primaries and matrix metadata. HLG/PQ inputs receive
linear-light Hable tone mapping to Rec.709. SDR inputs receive no grading or tone
mapping. Unsupported wide-gamut transfer metadata produces an error, so it can be
identified explicitly. Re-encoding and HDR-to-SDR conversion cannot be lossless.

The console prints cut boundaries, source filenames, frame counts and transition
offsets. Every cached segment and final export is checked for frame count,
dimensions, pixel format and duration. This catches exhausted segments.
For an additional black-frame scan, run

```sh
ffmpeg -hide_banner -i output/final_cut.mp4 -vf blackframe=amount=99:threshold=32 -an -f null -
```

Review any reported dark frames against the source content.

## Privacy and safety

No media, local configurations, credentials or generated outputs belong in this
repository. The ignore file covers common media and credential patterns.
Ignore rules are a convenience and cannot prove a file is safe. Inspect
`git status --short`, `git diff --cached` and the complete staged file list before
committing. Keep your private working directory outside the plugin checkout.
No server uploads, API calls or telemetry are performed by the renderer.
