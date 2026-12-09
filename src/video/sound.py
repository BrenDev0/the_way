"""Sound on a finished clip: its audio track dropped, or exact spoken lines laid over it.

Video models invent speech whenever a person is on screen, and it comes out as gibberish or
in the wrong language, so the words are spoken here instead and the clip's own voices are
replaced.
"""

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import config, overlay


class SoundError(ValueError):
    def __init__(self, message: str, user: str | None = None) -> None:
        super().__init__(message)
        # the same thing in the user's own words, for the approval of a retry
        self.user = user


# When the whole script is longer than the clip, the fix is to say less. Moving the clip around it,
# remaking it or rushing the voice changes what the user approved without them seeing why.
FIX_BY_SHORTENING = (
    " Keep the clip, the voice and the speed as approved: do not remake, extend or re-edit the clip "
    "and do not speed the voice up. The retry is shown to the user for approval, so put in "
    "adjustment_reason which words you cut and why."
)


def _too_long(words: int, needed: float, room: float, seconds: float, first: float) -> str:
    """One message for the whole script: how much of it fits in the clip, so a single retry fixes it
    instead of one line at a time."""
    cut = max(1, words - int(words * room / needed)) if needed > 0 else 1
    return (
        f"the lines take {needed:.1f}s to say, one after another, but only {room:.1f}s are left in the "
        f"{seconds:.1f}s clip after the first line starts at {first:g}s. Cut about {cut} of the {words} "
        f"words in total, spread over the lines, keeping what each one means."
    )


@dataclass(frozen=True)
class Spoken:
    audio: bytes
    start: float = 0.0
    text: str = ""


@dataclass(frozen=True)
class Voiced:
    seconds: float
    ends: list[float]
    # where each line really starts: the second asked for, or later when the line before was still
    # being said
    starts: list[float]


async def _seconds_of(path: Path) -> float:
    code, out, err = await overlay.execute(
        [config.FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        config.PROBE_TIMEOUT_SECONDS,
    )
    try:
        return float(out.decode().strip())
    except ValueError as exc:
        raise SoundError(f"the speech could not be read: {err.decode(errors='replace').strip()[-200:]}") from exc


def silent_command(source: Path, target: Path) -> list[str]:
    return [
        config.FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
        "-map", "0:v", "-c:v", "copy", "-an", "-movflags", "+faststart", str(target),
    ]


def voice_command(
    source: Path, speeches: list[Path], starts: list[float], seconds: float,
    keep_original: bool, original_volume: float, target: Path,
) -> list[str]:
    args = [config.FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    for speech in speeches:
        args += ["-i", str(speech)]

    steps: list[str] = []
    mixed: list[str] = []
    if keep_original:
        steps.append(f"[0:a]volume={original_volume:.3f},aresample=44100,aformat=channel_layouts=stereo[original]")
        mixed.append("[original]")
    for index, start in enumerate(starts, start=1):
        delay = int(round(start * 1000))
        steps.append(f"[{index}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={delay}|{delay}[voice{index}]")
        mixed.append(f"[voice{index}]")
    steps.append(f"{''.join(mixed)}amix=inputs={len(mixed)}:duration=longest:normalize=0[mix]")
    steps.append(f"[mix]loudnorm=I={config.VOICEOVER_LOUDNESS_LUFS}:TP=-1.5:LRA=11,aresample=44100[sound]")

    return [
        *args, "-filter_complex", ";".join(steps), "-map", "0:v", "-map", "[sound]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{seconds:.3f}",
        "-movflags", "+faststart", str(target),
    ]


async def drop_audio(data: bytes) -> tuple[bytes, overlay.VideoInfo]:
    with tempfile.TemporaryDirectory(prefix="video-sound-") as folder:
        root = Path(folder)
        source, target = root / "source", root / "result.mp4"
        source.write_bytes(data)
        info = await overlay.probe(source)
        code, _, err = await overlay.execute(silent_command(source, target), config.SOUND_TIMEOUT_SECONDS)
        if code != 0 or not target.exists():
            raise SoundError(f"ffmpeg could not remove the sound: {err.decode(errors='replace').strip()[-300:]}")
        return target.read_bytes(), info


async def lay_voice(
    data: bytes, lines: list[Spoken], keep_original: bool, original_volume: float
) -> tuple[bytes, overlay.VideoInfo, Voiced]:
    with tempfile.TemporaryDirectory(prefix="video-voice-") as folder:
        root = Path(folder)
        source, target = root / "source", root / "result.mp4"
        source.write_bytes(data)
        info = await overlay.probe(source)

        # The lines are said one after another, in order of their start: a line asked to start
        # while the one before is still talking waits for it. Where a line begins is the second
        # asked for or later, never earlier -- so no retry is needed for lines that merely collide.
        ordered = sorted(lines, key=lambda line: line.start)
        speeches: list[Path] = []
        starts: list[float] = []
        ends: list[float] = []
        lengths: list[float] = []
        for number, line in enumerate(ordered, start=1):
            if line.start >= info.seconds:
                raise SoundError(f"line {number} starts at {line.start:g}s but the clip is only {info.seconds:.1f}s long")
            speech = root / f"speech{number}.mp3"
            speech.write_bytes(line.audio)
            length = await _seconds_of(speech)
            start = max(line.start, ends[-1] + config.VOICEOVER_LINE_GAP_SECONDS) if ends else line.start
            speeches.append(speech)
            starts.append(start)
            ends.append(start + length)
            lengths.append(length)

        if ends[-1] > info.seconds + config.VOICEOVER_SLACK_SECONDS:
            needed = sum(lengths) + config.VOICEOVER_LINE_GAP_SECONDS * (len(lengths) - 1)
            room = info.seconds + config.VOICEOVER_SLACK_SECONDS - ordered[0].start
            words = sum(len(line.text.split()) for line in ordered)
            raise SoundError(
                _too_long(words, needed, room, info.seconds, ordered[0].start) + FIX_BY_SHORTENING,
                user=f"las líneas juntas duran {needed:.1f} s al hablar y al clip solo le caben {room:.1f} s",
            )

        command = voice_command(
            source, speeches, starts, info.seconds,
            keep_original and info.audio, original_volume, target,
        )
        code, _, err = await overlay.execute(command, config.SOUND_TIMEOUT_SECONDS)
        if code != 0 or not target.exists():
            raise SoundError(f"ffmpeg could not add the voice: {err.decode(errors='replace').strip()[-300:]}")
        return target.read_bytes(), info, Voiced(info.seconds, ends, starts)


async def voice_track(data: bytes) -> tuple[bytes, overlay.VideoInfo]:
    """A clip's sound as a WAV, for a lip-sync model to move the lips to. Mono at 22.05 kHz so
    a minute stays under the 5 MB some of them take; the clip's own track goes back on after."""
    with tempfile.TemporaryDirectory(prefix="video-track-") as folder:
        root = Path(folder)
        source, target = root / "source", root / "voice.wav"
        source.write_bytes(data)
        info = await overlay.probe(source)
        if not info.audio:
            raise SoundError(
                "the clip has no sound to move the lips to. Lay the exact words on it first with "
                "AddVoiceoverToVideo, then lip-sync the clip that call saves."
            )
        command = [
            config.FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
            "-vn", "-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le", str(target),
        ]
        code, _, err = await overlay.execute(command, config.SOUND_TIMEOUT_SECONDS)
        if code != 0 or not target.exists():
            raise SoundError(f"the sound could not be taken from the clip: {err.decode(errors='replace').strip()[-300:]}")
        return target.read_bytes(), info


async def restore_track(synced: bytes, original: bytes) -> bytes:
    """The lip-synced picture with the original clip's own sound track, untouched: the words
    stay exactly as approved, at full quality, whatever the lip-sync model did to the audio."""
    with tempfile.TemporaryDirectory(prefix="video-restore-") as folder:
        root = Path(folder)
        picture, sound_from, target = root / "synced", root / "original", root / "result.mp4"
        picture.write_bytes(synced)
        sound_from.write_bytes(original)
        command = [
            config.FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(picture), "-i", str(sound_from),
            "-map", "0:v", "-map", "1:a", "-c", "copy", "-shortest", "-movflags", "+faststart", str(target),
        ]
        code, _, err = await overlay.execute(command, config.SOUND_TIMEOUT_SECONDS)
        if code != 0 or not target.exists():
            raise SoundError(f"the voice could not be put back: {err.decode(errors='replace').strip()[-300:]}")
        return target.read_bytes()


# Under a voice the music dips while anyone speaks (sidechain compression keyed on the voice) and
# comes back up between lines; on its own it plays at a normal level. It fades in and out with the
# clip, loops when it is shorter, and is cut to the clip's length.
MUSIC_FADE_IN_SECONDS = 0.6
MUSIC_FADE_OUT_SECONDS = 1.5


def music_command(
    source: Path, music: Path, seconds: float, has_voice: bool, volume: float, target: Path
) -> list[str]:
    fade_out = min(MUSIC_FADE_OUT_SECONDS, seconds / 3)
    shaped = (
        f"[1:a]aresample=44100,aformat=channel_layouts=stereo,atrim=0:{seconds:.3f},asetpts=N/SR/TB,"
        f"afade=t=in:st=0:d={min(MUSIC_FADE_IN_SECONDS, seconds / 4):.3f},"
        f"afade=t=out:st={max(0.0, seconds - fade_out):.3f}:d={fade_out:.3f}"
    )
    if has_voice:
        steps = [
            f"{shaped},volume={volume:.3f}[music]",
            "[0:a]aresample=44100,aformat=channel_layouts=stereo,asplit=2[voice][key]",
            "[music][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350[ducked]",
            "[voice][ducked]amix=inputs=2:duration=first:normalize=0[mix]",
            f"[mix]loudnorm=I={config.VOICEOVER_LOUDNESS_LUFS}:TP=-1.5:LRA=11,aresample=44100[sound]",
        ]
    else:
        steps = [f"{shaped},loudnorm=I={config.MUSIC_LOUDNESS_LUFS}:TP=-1.5:LRA=11,aresample=44100[sound]"]
    return [
        config.FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
        "-stream_loop", "-1", "-i", str(music),
        "-filter_complex", ";".join(steps), "-map", "0:v", "-map", "[sound]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{seconds:.3f}",
        "-movflags", "+faststart", str(target),
    ]


def zero_crossings(report: str) -> float | None:
    """The overall zero-crossing rate from ffmpeg's astats report (the last one it prints)."""
    found = re.findall(r"Zero crossings rate:\s*([0-9.]+)", report)
    return float(found[-1]) if found else None


async def sounds_like_noise(track: Path) -> bool:
    """A track that is hiss rather than music -- what a music model sometimes hands back."""
    code, _, err = await overlay.execute(
        [config.FFMPEG, "-hide_banner", "-i", str(track), "-t", "30", "-vn", "-af", "astats", "-f", "null", "-"],
        config.PROBE_TIMEOUT_SECONDS,
    )
    rate = zero_crossings(err.decode(errors="replace")) if code == 0 else None
    return rate is not None and rate > config.MUSIC_MAX_ZERO_CROSSINGS


async def lay_music(data: bytes, music: bytes, volume: float) -> tuple[bytes, overlay.VideoInfo]:
    """The clip with music under it: under its voice when it has one, on its own otherwise."""
    with tempfile.TemporaryDirectory(prefix="video-music-") as folder:
        root = Path(folder)
        source, track, target = root / "source", root / "music", root / "result.mp4"
        source.write_bytes(data)
        track.write_bytes(music)
        info = await overlay.probe(source)
        try:
            await _seconds_of(track)
        except SoundError as exc:
            raise SoundError("the music file could not be read as audio (use .mp3, .wav or .m4a)") from exc
        if await sounds_like_noise(track):
            raise SoundError(
                "the music track is noise (hiss or static), not music, so it was not laid on the video. "
                "Nothing was added; tell the user, and do not deliver the video as having music"
            )
        command = music_command(source, track, info.seconds, info.audio, volume, target)
        code, _, err = await overlay.execute(command, config.SOUND_TIMEOUT_SECONDS)
        if code != 0 or not target.exists():
            raise SoundError(f"ffmpeg could not add the music: {err.decode(errors='replace').strip()[-300:]}")
        return target.read_bytes(), info
