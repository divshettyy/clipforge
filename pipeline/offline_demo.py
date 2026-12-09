"""Render a short vertical clip from locally generated video and audio."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

from pipeline.render import render_clip


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new MP4 output path")
    output = parser.parse_args().output
    if output.exists():
        parser.error(f"output already exists: {output}")

    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source.mp4"
        subprocess.run([
            "ffmpeg", "-nostdin", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=12",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
            "-t", "1", "-c:v", "libx264", "-c:a", "aac", str(source),
        ], check=True)
        clip = {"start": 0, "end": 1, "slug": "offline", "render": {"mode": "crop"}}
        rendered = Path(render_clip(tmp, clip, 1))
        with rendered.open("rb") as src, output.open("xb") as dest:
            try:
                shutil.copyfileobj(src, dest)
            except OSError:
                dest.close()
                output.unlink()
                raise


if __name__ == "__main__":
    main()
