# Test media

Put a few short video files here (`.mp4` or `.mkv`) to test the media server.

- Drag a file into this folder in Finder. A clip of a few seconds to a minute is plenty.
- The backend container sees this folder as `/media`, read-only, so the server
  can never change or delete your files.
- Video files in this folder are **not** saved to git (see `.gitignore`), so
  large files won't bloat the repository. Only this README is saved.

To use your real library instead, set `MEDIA_HOST_PATH` before starting, for example:

```bash
MEDIA_HOST_PATH=/Volumes/Media docker compose up
```

No test video handy? If FFmpeg is installed on your Mac (`brew install ffmpeg`),
this makes a 2-second test clip:

```bash
ffmpeg -f lavfi -i testsrc=duration=2:size=640x360:rate=30 -f lavfi -i sine=frequency=440:duration=2 -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest test-media/sample-2s.mp4
```
