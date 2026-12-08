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

## Generate a spoken WAV offline

Use an already installed, trusted FFmpeg build that lists the `flite` filter:

```sh
/usr/bin/ffmpeg -hide_banner -filters
uv run --locked xenteck media speak --ffmpeg /usr/bin/ffmpeg ./new-voice.wav < ./phrase.txt
```

The input is a short plain ASCII English phrase, up to 240 characters after whitespace normalization. Text is read from stdin, not passed in process arguments, and is staged only in a private temporary file. The adapter uses the built-in `kal` voice, produces a validated 16 kHz mono WAV, and never overwrites an existing file. Choose a private output directory outside task workspaces. The WAV contains your phrase, even though the JSON report does not. A crash can leave temporary data on the operator's host; normal completion and handled errors remove it.

This is a fixed operator action, not a model tool, streaming playback, microphone capture, or speech-to-text. No fallback calls a service. The feature invokes a separately installed executable; it does not package FFmpeg, Flite, or a voice asset. Refer to the [FFmpeg Flite filter manual](https://ffmpeg.org/ffmpeg-filters.html#flite), [FFmpeg license notes](https://ffmpeg.org/legal.html) and [Flite licensing notices](https://github.com/festvox/flite/blob/master/COPYING) before choosing a distribution bundle. The license for the installed FFmpeg binary depends on its build.

### Render one exact private text file

On Linux or WSL2, place the short ASCII phrase in a regular file with
permissions 0600 in a directory you own with permissions 0700.
Use a separate private output directory or the same private directory:

```sh
sha256sum /private/notes/status.txt
xenteck media speak-file --ffmpeg /usr/bin/ffmpeg \
  --source-sha256 PHRASE_SHA256 /private/notes/status.txt /private/audio/status.wav
```

The command checks the exact raw file before normalizing whitespace for
speech. It refuses a changed, oversized, linked or public source. It
rechecks the original file and destination directory before publishing
complete audio to a new 0600 file. JSON contains the source and audio
fingerprints, not the phrase or the paths. The WAV still contains the
spoken contents; treat it as privately as the original. If publication
reports an I/O failure, inspect the output path before retrying.

The dedicated hosted test qualifies the actual distro-installed FFmpeg
and Flite using generated phrases. If needed, CI installs the official
[Ubuntu FFmpeg package](https://packages.ubuntu.com/noble/video/ffmpeg)
and reports the executable fingerprint and installed package versions.
No speech engine or voice is newly bundled with XenTeck; no hosted
service or LLM selection is involved.
