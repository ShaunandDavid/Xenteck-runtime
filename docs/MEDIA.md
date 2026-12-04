# Inspect a local image or audio file

```sh
uv run --locked xenteck media inspect ./screenshot.png
uv run --locked xenteck media inspect ./voice-note.wav
uv run --locked xenteck media fixture ./voice-note.wav
```

`inspect` reports format, size, dimensions or audio duration, and SHA-256 fingerprints. For audio it also measures the actual PCM peak. It doesn't trust the file extension. `fixture` verifies the normalized bytes made it to the model-neutral adapter. It is a wiring check, not a transcript or a description of the image.

Supported inputs:

- Up to 4 MiB of noninterlaced 8-bit PNG with grayscale or RGB and optional alpha channels. Maximum 4,096 pixels on a side and four million pixels total. Palette images, animation, and separate transparency chunks are not accepted. Chunk sizes, CRCs, and bounded decompressed scanline lengths are checked. The intake does not reconstruct pixels, interpret color profiles, or claim to support every valid PNG. See the [W3C PNG specification](https://www.w3.org/TR/png/).
- Up to 4 MiB and 30 seconds of signed 16-bit PCM WAV, mono or stereo, 8–48 kHz. RIFF lengths, frame alignment and capture duration are verified. MP3, compressed WAV, and float PCM are not supported. See the [RIFF structure](https://learn.microsoft.com/en-us/windows/win32/xaudio2/resource-interchange-file-format--riff-) and the [WAVE format fields](https://learn.microsoft.com/en-us/windows/win32/api/mmreg/ns-mmreg-waveformatex).

The adapter copy omits optional metadata chunks, so its fingerprint usually differs from the source. Source files stay unchanged. This is not anonymization: the image and audio still contain the original media, and the report includes identifying fingerprints. Nothing is uploaded, persisted, added to an agent context, included in task audit, or sent to a webhook. Use only a trusted local file. Keep reports private if they describe private files. Actual transcription, voice output and vision require separately verified adapters.
