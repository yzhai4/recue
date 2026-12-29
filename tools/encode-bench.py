"""Align the recording's chapter marks with actual caption changes and export H.264."""

import argparse
import json
import re
import subprocess
from pathlib import Path


def process(*args):
    return subprocess.run(args, capture_output=True, check=True, text=True)


def encode(folder):
    source, movie = folder/"source.webm", folder/"local-bench.mp4"
    cues = json.loads((folder/"cues.json").read_text(encoding="utf8"))
    if movie.exists():
        raise FileExistsError(movie)
    # The recorder can include a still frame during browser shutdown. Use the
    # caption band alone for timing so unrelated scrolling does not split a cue.
    scan = process("ffmpeg", "-hide_banner", "-i", source, "-vf",
                   "crop=1440:76:0:820,select='gt(scene,0.04)',showinfo", "-an", "-f", "null", "-")
    times = [round(float(x)*1000) for x in re.findall(r"pts_time:([0-9.]+)",scan.stderr)]
    starts = [0]
    for cue in cues[1:]:
        candidates = [t for t in times if abs(t-cue["start"]) <= 650]
        if not candidates:
            raise ValueError("inspect the capture near chapter "+cue["id"])
        # A page change can include a couple of intermediate frames without a caption.
        starts.append(max(candidates))
    finish = starts[-1] + cues[-1]["hold"]
    metadata = [";FFMETADATA1", "title=ReCue · 本机实测回放"]
    for item, start, end in zip(cues, starts, starts[1:]+[finish]):
        if abs(end-start-item["hold"]) > 900 or re.search(r"[=;#\\\r\n]",item["label"]):
            raise ValueError("inspect the capture and label for chapter "+item["id"])
        metadata.extend(["[CHAPTER]", "TIMEBASE=1/1000", f"START={start}", f"END={end}",
                         "title="+item["id"]+" · "+item["label"]])
    chapters = folder/"chapters.ffmeta"
    chapters.write_text("\n".join(metadata)+"\n", encoding="utf8")
    subprocess.run(["ffmpeg", "-n", "-hide_banner", "-loglevel", "error", "-i", source,
                    "-f", "ffmetadata", "-i", chapters, "-t", str(finish/1000), "-map", "0:v:0",
                    "-map_metadata", "1", "-map_chapters", "1", "-an", "-force_key_frames", "chapters",
                    "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    movie], check=True)
    report = json.loads(process("ffprobe", "-v", "error", "-show_chapters", "-show_streams",
                                "-of", "json", movie).stdout)
    chapters = report["chapters"]
    video, = [s for s in report["streams"] if s["codec_type"] == "video"]
    if len(chapters) != len(cues) or abs(float(video["duration"])*1000-finish) > 80:
        raise ValueError("unexpected chapter count or video duration")
    for ch, start, cue in zip(chapters, starts, cues):
        if (abs(float(ch["start_time"])*1000-start) > 2
                or ch["tags"]["title"] != cue["id"]+" · "+cue["label"]):
            raise ValueError("chapter differs from its caption")
    print(f"Checked {len(chapters)} chapters, {finish/1000:.2f} seconds.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path, help="directory written by tools/record-bench.cjs")
    encode(cli.parse_args().folder)
