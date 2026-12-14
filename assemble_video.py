#!/usr/bin/env python3
"""Barber Video Editing tool. Standard-library-only FFmpeg renderer."""
import argparse
import hashlib
import json
import shutil
import subprocess
import textwrap
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from tempfile import TemporaryDirectory

VERSION = "1.0.0"


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def probe(path):
    return json.loads(run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
        capture_output=True, text=True).stdout)["streams"]


def seconds(value):
    return format(value, ".9f")


def number(value, label):
    if type(value) not in (int, float, Decimal):
        raise ValueError(f"{label} must be a number")
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise ValueError(f"{label} must be finite and nonnegative")
    return result


def ffmpeg(args, cwd=None):
    run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         *args], cwd=cwd)


def tone_map(video):
    hdr = (video.get("color_transfer") in ("arib-std-b67", "smpte2084")
           or video.get("color_primaries") == "bt2020"
           or video.get("color_space") in ("bt2020nc", "bt2020c"))
    if not hdr:
        return []
    if video.get("color_transfer") not in ("arib-std-b67", "smpte2084"):
        raise ValueError("Wide-gamut input needs an explicit HLG/PQ transfer tag")
    return ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
            "tonemap=tonemap=hable:desat=0", "zscale=t=bt709:m=bt709:r=tv"]


def load_config(path):
    config = json.loads(path.read_text(encoding="utf-8"))
    root = path.parent
    width, height, fps = (config.get(k, v) for k, v in
                          (("width", 1080), ("height", 1920), ("fps", 30)))
    if any(type(x) is not int or x <= 0 for x in (width, height, fps)):
        raise ValueError("Dimensions and fps must be positive integers")
    if width % 2 or height % 2:
        raise ValueError("Dimensions must be even")
    if config.get("mute_clips", True) is not True:
        raise ValueError("This tool requires mute_clips true; use audio_file for sound")
    cuts, identities, timeline, frame = [], set(), Decimal(0), 0
    for index, entry in enumerate(config["cuts"], 1):
        source = (root / config.get("input_dir", "input_clips") / entry["file"]).resolve()
        if source in identities:
            raise ValueError(f"Cut {index} reuses a source clip (including aliases)")
        identities.add(source)
        if not source.is_file():
            raise ValueError(f"Cut {index} source does not exist")
        start = number(entry.get("start", 0), "source start")
        if "timeline_start" in entry or "timeline_end" in entry:
            first = number(entry["timeline_start"], "timeline_start")
            end = number(entry["timeline_end"], "timeline_end")
            if first != timeline:
                raise ValueError(f"Cut {index} must begin at {timeline}")
        else:
            first = timeline
            end = first + number(entry["duration"], "duration")
        duration = end - first
        if duration <= 0:
            raise ValueError(f"Cut {index} must have positive duration")
        last_frame = int((end * fps).to_integral_value(rounding=ROUND_CEILING))
        if last_frame <= frame:
            raise ValueError(f"Cut {index} has no visible frame at {fps} fps")
        caption = entry.get("caption", "")
        if not isinstance(caption, str) or any(
                ord(c) < 32 and c != "\n" for c in caption):
            raise ValueError("Captions must be printable UTF-8 text with optional newlines")
        size = entry.get("fontsize", config.get("fontsize", 72))
        if type(size) is not int or not 8 <= size <= height // 4:
            raise ValueError("fontsize must be an integer between 8 and height/4")
        y = float(number(entry.get("caption_y_ratio", .28), "caption_y_ratio"))
        if not .1 <= y <= .9:
            raise ValueError("caption_y_ratio must be between 0.1 and 0.9")
        align = entry.get("caption_align", "middle")
        if align not in ("left", "middle", "center", "right"):
            raise ValueError("caption_align must be left, middle, center or right")
        caption_start = number(entry.get("caption_start", 0), "caption_start")
        caption_end = number(entry.get("caption_end", duration), "caption_end")
        if not 0 <= caption_start < caption_end <= duration:
            raise ValueError("Caption window must fit within its cut")
        # Quantize absolute boundaries once, avoiding accumulated rounding drift.
        caption_first = max(frame, int(((first + caption_start) * fps)
                                      .to_integral_value(rounding=ROUND_CEILING)))
        caption_last = min(last_frame, int(((first + caption_end) * fps)
                                         .to_integral_value(rounding=ROUND_CEILING)))
        cuts.append(dict(source=source, start=start, first=first, end=end,
                         frame=frame, frames=last_frame-frame, caption=caption,
                         size=size, y=y, align=align,
                         caption_first=caption_first, caption_last=caption_last))
        timeline, frame = end, last_frame
    if not cuts:
        raise ValueError("At least one cut is required")
    output = (root / config.get("output_path", "output/final_cut.mp4")).resolve()
    audio = (root / config["audio_file"]).resolve() if config.get("audio_file") else None
    if output in identities or output == audio or output == path:
        raise ValueError("Output must not overwrite any input")
    if output.suffix.lower() != ".mp4":
        raise ValueError("Output must be an MP4")
    if audio and (not audio.is_file() or not any(
            x["codec_type"] == "audio" for x in probe(audio))):
        raise ValueError("audio_file must contain an audio stream")
    return config, (width, height, fps), cuts, output, audio


def render(config_path):
    for executable in ("ffmpeg", "ffprobe"):
        if not shutil.which(executable):
            raise ValueError(f"Install {executable} and add it to PATH")
    config, shape, cuts, output, audio = load_config(config_path)
    width, height, fps = shape
    transition = config.get("transition", {})
    requested = number(transition.get("duration", .067), "transition duration")
    kind = transition.get("type", "smoothleft")
    if kind not in ("fade", "smoothleft", "smoothright", "slideleft"):
        raise ValueError("Unsupported transition type")
    cache = (config_path.parent / config.get("cache_dir", "build/segments")).resolve()
    if cache == output or cache in [c["source"] for c in cuts]:
        raise ValueError("cache_dir must be a separate directory")
    cache.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    font = None
    if config.get("font_file"):
        font = (config_path.parent / config["font_file"]).resolve()
        if not font.is_file():
            raise ValueError("font_file does not exist")
    tags = ["-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709", "-color_range", "tv"]
    segments = []
    for index, cut in enumerate(cuts, 1):
        video = next(x for x in probe(cut["source"]) if x["codec_type"] == "video")
        if "duration" not in video or cut["start"] >= Decimal(video["duration"]):
            raise ValueError(f"Cut {index} source start is outside the video duration")
        filters = tone_map(video) + [
            f"scale={width}:{height}:force_original_aspect_ratio=increase",
            f"crop={width}:{height}", f"fps={fps}", "format=yuv420p",
            f"tpad=stop_mode=clone:stop={cut['frames']}",
            f"trim=end_frame={cut['frames']}", f"settb=1/{fps}",
            "setpts=PTS-STARTPTS"]
        stat = cut["source"].stat()
        key = json.dumps([VERSION, str(cut["source"]), stat.st_mtime_ns,
                          stat.st_size, str(cut["start"]), filters])
        target = cache / (hashlib.sha256(key.encode()).hexdigest() + ".mp4")
        if not target.is_file():
            with TemporaryDirectory(dir=cache) as temporary:
                encoded = Path(temporary) / "segment.mp4"
                ffmpeg(["-ss", str(cut["start"]), "-i", str(cut["source"]), "-an",
                        "-vf", ",".join(filters), "-frames:v", str(cut["frames"]),
                        "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                        "-bf", "0", *tags, str(encoded)])
                verify(encoded, cut["frames"], shape)
                encoded.replace(target)
        verify(target, cut["frames"], shape)
        segments.append(target)
        print(f"Cut {index}: {cut['first']:.3f} -> {cut['end']:.3f} "
              f"({cut['end']-cut['first']:.3f}s), {cut['frames']} frames, "
              f"{cut['source'].name}", flush=True)
    with TemporaryDirectory(dir=output.parent) as work_dir:
        work = Path(work_dir)
        args, graph = [], []
        for index, segment in enumerate(segments):
            args += ["-i", str(segment)]
            graph.append(f"[{index}:v]settb=1/{fps},setpts=PTS-STARTPTS[v{index}]")
        current, running = "v0", cuts[0]["frames"]
        for index in range(1, len(cuts)):
            shorter = min(cuts[index-1]["frames"], cuts[index]["frames"])
            overlap = min(round(requested * fps), (shorter * 45 - 1) // 100)
            # Extend the outgoing image by overlap-1 frames. The first xfade
            # sample is outgoing-only, so incoming imagery begins at the onset.
            if overlap >= 2:
                padded_running = running + overlap - 1
                offset = max(0, padded_running - overlap)
                graph.append(f"[{current}]tpad=stop_mode=clone:stop={overlap-1}[p{index}]")
                graph.append(f"[v{index}]tpad=start_mode=clone:start=1[q{index}]")
                graph.append(f"[p{index}][q{index}]xfade=transition={kind}:"
                             f"duration={seconds(Decimal(overlap)/fps)}:"
                             f"offset={seconds(Decimal(offset)/fps)}[m{index}]")
            else:
                offset = running
                graph.append(f"[{current}][v{index}]concat=n=2:v=1:a=0,"
                             f"settb=1/{fps}[m{index}]")
            print(f"Cut {index+1} xfade offset {offset/fps:.9f}s, "
                  f"overlap {overlap/fps if overlap >= 2 else 0:.9f}s", flush=True)
            current, running = f"m{index}", running + cuts[index]["frames"]
        lettering = []
        if font:
            (work / "font.ttf").symlink_to(font)
        for index, cut in enumerate(cuts):
            if not cut["caption"]:
                continue
            size = cut["size"]
            lines = [line for part in cut["caption"].splitlines()
                     for line in textwrap.wrap(part, max(1, int((width-96)/(size*.7))))]
            pitch = size * 1.16
            for row, line in enumerate(lines):
                name = f"caption-{index}-{row}.txt"
                (work / name).write_text(line, encoding="utf-8")
                x = {"left": "24", "middle": "(w-text_w)/2",
                     "center": "(w-text_w)/2", "right": "w-text_w-24"}[cut["align"]]
                y = f"h*{cut['y']}-text_h/2+{(row-(len(lines)-1)/2)*pitch}"
                font_arg = "fontfile=font.ttf" if font else "font='sans-serif:style=Bold'"
                lettering.append(
                    f"drawtext={font_arg}:textfile={name}:expansion=none:"
                    f"fontsize={size}:fontcolor=white:bordercolor=black:borderw=3:"
                    f"shadowcolor=black@0.55:shadowx=2:shadowy=3:"
                    f"x='clip({x},24,w-text_w-24)':y='clip({y},24,h-text_h-24)':"
                    f"enable='gte(n,{cut['caption_first']})*lt(n,{cut['caption_last']})'")
        if lettering:
            graph.append(f"[{current}]" + ",".join(lettering) + "[captioned]")
            current = "captioned"
        audio_args = ["-an"]
        if audio:
            args += ["-i", str(audio)]
            audio_args = ["-map", f"{len(cuts)}:a:0", "-af", "apad",
                          "-c:a", "aac", "-b:a", "192k"]
        temporary = work / "final.mp4"
        ffmpeg([*args, "-filter_complex_threads", "1", "-filter_complex", ";".join(graph),
                "-map", f"[{current}]", *audio_args, "-t", seconds(Decimal(running)/fps),
                "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-r", str(fps),
                "-pix_fmt", "yuv420p", *tags, "-movflags", "+faststart", str(temporary)],
               cwd=work)
        verify(temporary, running, shape)
        temporary.replace(output)
    print(f"Wrote {output.name}: {running} frames, {running/fps:.3f}s")


def verify(path, expected, shape):
    video = next(x for x in probe(path) if x["codec_type"] == "video")
    if (int(video.get("nb_frames", 0)) != expected
            or (video["width"], video["height"]) != shape[:2]
            or video["pix_fmt"] != "yuv420p"
            or video["avg_frame_rate"] != f"{shape[2]}/1"
            or Decimal(video["duration"]) < Decimal(expected)/shape[2] - Decimal(".001")):
        raise ValueError("Output frame count, dimensions, format or duration mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("edit_config.json"))
    args = parser.parse_args()
    try:
        render(args.config.resolve())
    except (OSError, ValueError, KeyError, StopIteration, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Render failed: {error}\n")


if __name__ == "__main__":
    main()
