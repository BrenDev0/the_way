import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from helpers import FakeBucketStore, make_tool_ports

from src.assistants.context import Credential, ToolContext
from src.background import config as background_config
from src.background import prompt as background_prompt
from src.conversations import prompt as conversation_prompt
from src.core.exceptions import NotFoundError, ValidationError
from src.video import overlay, sound, speech
from src.video import tools as video_tools
from src.video.tool_schemas import AddVoiceoverToVideo, GenerateVideo, RemoveVideoAudio

CLIP = b"fake mp4 bytes"


def probed(seconds=10.0, audio=True):
    streams = [{"codec_type": "video", "width": 480, "height": 848}]
    if audio:
        streams.append({"codec_type": "audio"})
    return json.dumps({"streams": streams, "format": {"duration": str(seconds)}}).encode()


@pytest.fixture
def ffmpeg(monkeypatch):
    state = SimpleNamespace(calls=[], clip=probed(), speech_seconds=[3.0, 3.0], code=0, spoken=0)

    async def fake(args, timeout):
        state.calls.append(args)
        if args[0] == "ffprobe":
            if "format=duration" in args:
                length = state.speech_seconds[state.spoken % len(state.speech_seconds)]
                state.spoken += 1
                return 0, f"{length}\n".encode(), b""
            return 0, state.clip, b""
        if state.code == 0:
            Path(args[-1]).write_bytes(b"result mp4")
        return state.code, b"", b"boom: bad filter"

    monkeypatch.setattr(overlay, "execute", fake)
    return state


@pytest.fixture
def said(monkeypatch):
    calls = []

    async def fake(client, text, voice, speed, delivery):
        calls.append({"text": text, "voice": voice, "speed": speed, "delivery": delivery})
        return b"mp3 bytes"

    monkeypatch.setattr(speech, "speak", fake)
    return calls


class FakeFiles:
    def __init__(self, existing=()):
        self.existing = set(existing)
        self.written = {}

    async def project(self, name):
        return SimpleNamespace(name=name)

    async def source(self, project, path):
        return project, path

    async def entry(self, project, path):
        if f"{project.name}/{path}" in self.existing:
            return video_tools.ProjectFile.__new__(video_tools.ProjectFile)
        raise NotFoundError("no such folder")

    async def read_bytes(self, project, path, limit):
        return SimpleNamespace(name=path), CLIP

    async def write(self, project, path, content, overwrite=False, content_type=None):
        self.written[f"{project.name}/{path}"] = (content, content_type)
        return SimpleNamespace(size_bytes=len(content))


def tools(files, credentials=None):
    ctx = ToolContext(
        should_stop=None, files=files, ports=make_tool_ports(), organization_id=uuid4(), user_id=uuid4(),  # type: ignore[arg-type]
        user_role="member", bucket_store=FakeBucketStore(),
        credentials={"openai": Credential(secret="sk-test")} if credentials is None else credentials,
        llm_factory=None,  # type: ignore[arg-type]
    )
    return video_tools.build_local(ctx)


def line(text="Hola, bienvenidos", **kwargs):
    return {"text": text, **kwargs}


async def test_removing_the_sound_copies_the_picture_and_drops_the_audio(ffmpeg):
    files = FakeFiles()

    result = await tools(files)["RemoveVideoAudio"].handler(project="Campana", video_path="clip.mp4")

    command = ffmpeg.calls[1]
    assert command[0] == "ffmpeg" and "-an" in command
    assert command[command.index("-c:v") + 1] == "copy" and "0:a" not in command
    assert files.written == {"Campana/clip-sin-audio.mp4": (b"result mp4", "video/mp4")}
    assert "Campana/clip-sin-audio.mp4" in result and "silent" in result and "10.0s" in result


async def test_a_clip_with_no_sound_is_said_to_have_had_none(ffmpeg):
    ffmpeg.clip = probed(audio=False)

    result = await tools(FakeFiles())["RemoveVideoAudio"].handler(project="Campana", video_path="clip.mp4")

    assert "no sound already" in result


async def test_a_file_already_there_is_not_replaced_unless_asked(ffmpeg):
    files = FakeFiles(existing={"Campana/clip-sin-audio.mp4"})
    handler = tools(files)["RemoveVideoAudio"].handler

    refused = await handler(project="Campana", video_path="clip.mp4")
    replaced = await handler(project="Campana", video_path="clip.mp4", overwrite=True)

    assert "already exists" in refused and "overwrite=true" in refused
    assert "Saved Campana/clip-sin-audio.mp4" in replaced


async def test_the_lines_are_spoken_then_each_laid_at_its_second(ffmpeg, said):
    files = FakeFiles()

    result = await tools(files)["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", voice="marin", speed=1.1, delivery="calm, neutral Spanish",
        lines=[line(), line("Escríbenos por WhatsApp", start_seconds=5)],
    )

    assert said == [
        {"text": "Hola, bienvenidos", "voice": "marin", "speed": 1.1, "delivery": "calm, neutral Spanish"},
        {"text": "Escríbenos por WhatsApp", "voice": "marin", "speed": 1.1, "delivery": "calm, neutral Spanish"},
    ]
    command = ffmpeg.calls[-1]
    graph = command[command.index("-filter_complex") + 1]
    assert "adelay=0|0" in graph and "adelay=5000|5000" in graph
    assert "[0:a]" not in graph and "amix=inputs=2" in graph
    assert command[command.index("-c:v") + 1] == "copy" and command[command.index("-t") + 1] == "10.000"
    assert files.written == {"Campana/clip-con-voz.mp4": (b"result mp4", "video/mp4")}
    assert "2 lines" in result and "replacing the clip's own sound" in result and "ends at 8.0s" in result


async def test_the_clips_own_sound_can_stay_underneath_at_a_low_volume(ffmpeg, said):
    await tools(FakeFiles())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line()], keep_original_sound=True, original_volume=0.2
    )

    graph = ffmpeg.calls[-1][ffmpeg.calls[-1].index("-filter_complex") + 1]
    assert "[0:a]volume=0.200" in graph and "amix=inputs=2" in graph


async def test_a_clip_with_no_sound_has_nothing_to_keep(ffmpeg, said):
    ffmpeg.clip = probed(audio=False)

    await tools(FakeFiles())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line()], keep_original_sound=True
    )

    graph = ffmpeg.calls[-1][ffmpeg.calls[-1].index("-filter_complex") + 1]
    assert "[0:a]" not in graph and "amix=inputs=1" in graph


async def test_a_script_longer_than_the_clip_is_refused_once_with_the_words_to_cut(ffmpeg, said):
    ffmpeg.speech_seconds = [4.0, 4.0]
    files = FakeFiles()

    result = await tools(files)["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4",
        lines=[line("uno dos tres cuatro cinco seis", start_seconds=2), line("siete ocho nueve diez once doce", start_seconds=7)],
    )

    assert "Could not add the voice" in result
    assert "to say, one after another" in result and "Cut about" in result and "of the 12 words in total" in result
    assert "do not remake" in result and "adjustment_reason" in result and "start seconds" not in result
    assert files.written == {}
    assert not any(call[0] == "ffmpeg" for call in ffmpeg.calls)


async def test_a_line_that_would_talk_over_the_previous_one_waits_for_it(ffmpeg, said):
    ffmpeg.speech_seconds = [4.0, 2.0]
    files = FakeFiles()

    result = await tools(files)["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line(), line("Segunda", start_seconds=2)]
    )

    graph = ffmpeg.calls[-1][ffmpeg.calls[-1].index("-filter_complex") + 1]
    assert "adelay=0|0" in graph and "adelay=4350|4350" in graph  # the second waits for the first, plus a short pause
    assert "Placed one after another: line 2 starts at 4.3s instead of 2s" in result
    assert list(files.written) == ["Campana/clip-con-voz.mp4"]


async def test_lines_in_the_wrong_order_are_still_said_in_order_of_their_start(ffmpeg, said):
    ffmpeg.speech_seconds = [2.0, 2.0]

    await tools(FakeFiles())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line("Después", start_seconds=5), line("Primero", start_seconds=1)]
    )

    assert [said_line["text"] for said_line in said] == ["Después", "Primero"]
    graph = ffmpeg.calls[-1][ffmpeg.calls[-1].index("-filter_complex") + 1]
    assert "adelay=1000|1000" in graph and "adelay=5000|5000" in graph


async def test_a_retry_does_not_pay_again_for_a_line_it_did_not_change(ffmpeg, said):
    ffmpeg.speech_seconds = [9.0, 9.0, 2.0]
    tool = tools(FakeFiles())["AddVoiceoverToVideo"]

    await tool.handler(project="Campana", video_path="clip.mp4", lines=[line("Hola uno"), line("Hola dos", start_seconds=5)])
    await tool.handler(project="Campana", video_path="clip.mp4", lines=[line("Hola uno"), line("Hola", start_seconds=5)], overwrite=True)

    assert [said_line["text"] for said_line in said] == ["Hola uno", "Hola dos", "Hola"]


async def test_the_mix_is_levelled_to_a_normal_loudness(ffmpeg, said):
    await tools(FakeFiles())["AddVoiceoverToVideo"].handler(project="Campana", video_path="clip.mp4", lines=[line()])

    graph = ffmpeg.calls[-1][ffmpeg.calls[-1].index("-filter_complex") + 1]
    assert "loudnorm=I=-16" in graph and graph.endswith("aresample=44100[sound]")


async def test_an_output_path_with_a_project_prefix_is_saved_in_the_given_project(ffmpeg, said):
    files = FakeFiles()

    await tools(files)["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line()], output_path="project:Campana/final_test.mp4"
    )

    assert list(files.written) == ["Campana/final_test.mp4"]


async def test_an_output_path_the_project_refuses_is_explained_not_buried(ffmpeg, said):
    class Strict(FakeFiles):
        async def entry(self, project, path):
            raise ValidationError(message='A name cannot contain any of < > : " / \\ | ? *', code="project_name_invalid")

    result = await tools(Strict())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line()], output_path="a?b.mp4"
    )

    assert "output_path 'a?b.mp4' cannot be used" in result and "gre-final.mp4" in result and said == []


async def test_speech_is_calm_and_unhurried_unless_told_otherwise():
    sent = []

    class Speech:
        async def create(self, **kwargs):
            sent.append(kwargs)
            return SimpleNamespace(content=b"mp3")

    client = SimpleNamespace(audio=SimpleNamespace(speech=Speech()))

    await speech.speak(client, "Hola", "cedar", 1.0, None)  # type: ignore[arg-type]
    await speech.speak(client, "Hola", "cedar", 1.0, "warm")  # type: ignore[arg-type]

    assert "unhurried" in sent[0]["instructions"] and sent[1]["instructions"] == "warm"


async def test_an_openai_400_is_logged_with_its_body_but_not_the_words(caplog):
    import httpx
    import openai

    request = httpx.Request("POST", "https://api.openai.com/v1/audio/speech")
    body = {"message": "invalid voice", "type": "invalid_request_error", "param": "voice"}

    class Speech:
        async def create(self, **kwargs):
            raise openai.BadRequestError("invalid voice", response=httpx.Response(400, request=request), body=body)

    client = SimpleNamespace(audio=SimpleNamespace(speech=Speech()))

    with caplog.at_level("WARNING"), pytest.raises(speech.SpeechError):
        await speech.speak(client, "texto privado", "cedar", 1.0, None)  # type: ignore[arg-type]

    assert "status=400" in caplog.text and "param" in caplog.text and "voice=cedar" in caplog.text
    assert "texto privado" not in caplog.text


async def test_dead_air_between_lines_or_at_the_end_is_reported_back(ffmpeg, said):
    ffmpeg.speech_seconds = [2.0, 2.0]

    result = await tools(FakeFiles())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line(), line("Escríbenos", start_seconds=5)]
    )

    assert "3.0s of silence between line 1 and line 2" in result and "silence at the end" in result
    assert "one line" in result


async def test_a_voice_with_no_dead_air_reports_nothing_extra(ffmpeg, said):
    ffmpeg.speech_seconds = [9.5]

    result = await tools(FakeFiles())["AddVoiceoverToVideo"].handler(project="Campana", video_path="clip.mp4", lines=[line()])

    assert "Heads up" not in result


async def test_a_logo_file_is_laid_over_the_clip_for_the_seconds_asked(ffmpeg):
    import io

    from PIL import Image

    logo = io.BytesIO()
    Image.new("RGBA", (40, 20), (255, 0, 0, 255)).save(logo, "PNG")

    class Files(FakeFiles):
        async def read_bytes(self, project, path, limit):
            return SimpleNamespace(name=path), logo.getvalue() if path.startswith("logo") else CLIP

    files = Files()

    result = await tools(files)["AddLogoToVideo"].handler(
        project="Campana", video_path="clip.mp4", logo_path="logo.png", position="top-right", start_seconds=7
    )

    command = ffmpeg.calls[-1]
    graph = command[command.index("-filter_complex") + 1]
    assert "overlay=0:0" in graph and "between(t,7.000,10.000)" in graph
    assert command[command.index("-c:a") + 1] == "copy"
    assert files.written == {"Campana/clip-con-logo.mp4": (b"result mp4", "video/mp4")}
    assert "Saved Campana/clip-con-logo.mp4" in result


async def test_a_logo_that_is_not_an_image_is_a_message(ffmpeg):
    result = await tools(FakeFiles())["AddLogoToVideo"].handler(project="Campana", video_path="clip.mp4", logo_path="logo.png")

    assert result.startswith("Could not add the logo")


async def test_a_line_that_starts_after_the_clip_is_refused(ffmpeg, said):
    result = await tools(FakeFiles())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line(start_seconds=11)]
    )

    assert "starts at 11s but the clip is only 10.0s" in result


async def test_a_speech_the_provider_refuses_is_a_message(ffmpeg, monkeypatch):
    async def refuse(*args, **kwargs):
        raise speech.SpeechError("OpenAI refused the request: bad voice")

    monkeypatch.setattr(speech, "speak", refuse)

    result = await tools(FakeFiles())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line()]
    )

    assert result == "Could not add the voice: OpenAI refused the request: bad voice"


async def test_an_ffmpeg_failure_is_a_message_not_a_crash(ffmpeg, said):
    ffmpeg.code = 1

    result = await tools(FakeFiles())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[line()]
    )

    assert "ffmpeg could not add the voice" in result and "bad filter" in result


async def test_a_file_already_there_is_not_replaced_before_anything_is_paid_for(ffmpeg, said):
    files = FakeFiles(existing={"Campana/clip-con-voz.mp4"})

    result = await tools(files)["AddVoiceoverToVideo"].handler(project="Campana", video_path="clip.mp4", lines=[line()])

    assert "already exists" in result and said == []


def test_a_voiceover_asks_the_user_every_time_and_shows_the_words_first():
    tool = tools(FakeFiles())["AddVoiceoverToVideo"]

    preview = tool.preview(
        project="Campana", video_path="clip.mp4", voice="marin", delivery="calm",
        lines=[line(), line("Escríbenos", start_seconds=5.5)],
    )

    assert tool.requires_approval and tool.always_ask
    assert "0s  Hola, bienvenidos" in preview and "5.5s  Escríbenos" in preview
    assert "voz marin" in preview and "reemplazando el sonido original" in preview
    assert "clip.mp4" in tool.describe(project="Campana", video_path="clip.mp4")
    assert "REINTENTO" not in preview


async def test_the_retry_after_a_refusal_shows_the_user_the_refusal_and_every_change(ffmpeg, said):
    ffmpeg.speech_seconds = [4.0]
    built = tools(FakeFiles())
    tool = built["AddVoiceoverToVideo"]
    long_line = "Escríbenos hoy mismo y recibe tu asesoría gratis"
    await tool.handler(project="Campana", video_path="clip.mp4", lines=[line(long_line, start_seconds=7)])

    preview = tool.preview(
        project="Campana", video_path="clip.mp4", lines=[line("Escríbenos hoy", start_seconds=7)],
        adjustment_reason="La línea 1 se pasaba del final del clip, así que la acorté.",
    )

    assert preview.startswith("REINTENTO -- DISTINTO DE LO QUE APROBASTE")
    assert "las líneas juntas duran" in preview and "the lines take" not in preview
    assert "Por qué se cambió: La línea 1 se pasaba" in preview
    assert f'línea 1 (8 -> 2 palabras): "{long_line}" -> "Escríbenos hoy"' in preview
    assert preview.index("REINTENTO") < preview.index("7s  Escríbenos hoy")


async def test_a_retry_with_no_reason_still_lists_what_changed_including_the_clip_and_speed(ffmpeg, said):
    ffmpeg.speech_seconds = [4.0]
    tool = tools(FakeFiles())["AddVoiceoverToVideo"]
    await tool.handler(project="Campana", video_path="clip.mp4", lines=[line(start_seconds=7)])

    preview = tool.preview(
        project="Campana", video_path="clip-largo.mp4", speed=1.2, lines=[line(start_seconds=5)],
    )

    assert "el asistente no dio motivo" in preview
    assert "el clip: clip.mp4 -> clip-largo.mp4" in preview
    assert "la velocidad: 1.0 -> 1.2" in preview and "inicio de la línea 1: 7 s -> 5 s" in preview


async def test_after_a_voice_that_fits_the_next_call_is_not_shown_as_a_retry(ffmpeg, said):
    ffmpeg.speech_seconds = [4.0, 2.0]
    tool = tools(FakeFiles())["AddVoiceoverToVideo"]
    await tool.handler(project="Campana", video_path="clip.mp4", lines=[line(start_seconds=7)])
    await tool.handler(project="Campana", video_path="clip.mp4", lines=[line(start_seconds=1)], overwrite=True)

    preview = tool.preview(project="Campana", video_path="clip.mp4", lines=[line()])

    assert "REINTENTO" not in preview


def test_without_an_openai_key_there_is_no_voiceover_but_the_free_sound_tool_stays():
    built = tools(FakeFiles(), credentials={})

    assert "AddVoiceoverToVideo" not in built and "RemoveVideoAudio" in built
    assert not built["RemoveVideoAudio"].requires_approval and not built["RemoveVideoAudio"].always_ask


def test_the_sound_tools_stay_out_of_the_chat_and_a_task_may_use_them():
    assert {"RemoveVideoAudio", "AddVoiceoverToVideo"} <= set(video_tools.LOCAL_NAMES)
    assert {"RemoveVideoAudio", "AddVoiceoverToVideo"} <= background_config.TOOLS


def test_the_voiceover_schema_needs_a_line_and_keeps_the_speed_natural():
    properties = AddVoiceoverToVideo.model_json_schema()["properties"]

    assert properties["lines"]["minItems"] == 1
    assert properties["speed"]["minimum"] == 0.7 and properties["speed"]["maximum"] == 1.3
    assert RemoveVideoAudio.model_json_schema()["properties"]["overwrite"]["default"] is False


def test_every_prompt_that_makes_a_clip_forbids_invented_speech():
    assert "no speech, no dialogue, no voices" in GenerateVideo.model_fields["prompt"].description
    assert "no speech, no dialogue, no voices" in background_prompt.SYSTEM_PROMPT
    assert "AddVoiceoverToVideo" in background_prompt.SYSTEM_PROMPT and "RemoveVideoAudio" in background_prompt.SYSTEM_PROMPT
    for text in (conversation_prompt.SYSTEM,):
        assert "SPEECH IN A VIDEO IS NEVER LEFT TO CHANCE" in text
        assert "AddVoiceoverToVideo" in text and "RemoveVideoAudio" in text
        assert "draft the lines yourself" in text


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed here")
async def test_with_the_real_ffmpeg_a_voice_replaces_the_sound_and_a_silent_clip_has_none(tmp_path):
    source = tmp_path / "in.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=4:r=10",
         "-f", "lavfi", "-i", "sine=d=4", "-shortest", "-pix_fmt", "yuv420p", str(source)],
        check=True,
    )
    voice = tmp_path / "voice.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=300:d=1.5", str(voice)], check=True)

    made, info, voiced = await sound.lay_voice(source.read_bytes(), [sound.Spoken(voice.read_bytes(), 1.0)], False, 0.25)
    silent, _ = await sound.drop_audio(source.read_bytes())

    def streams(data):
        path = tmp_path / "check.mp4"
        path.write_bytes(data)
        found = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
            capture_output=True, check=True,
        )
        return found.stdout.decode().split()

    assert (info.width, info.height) == (320, 240) and round(voiced.ends[0], 1) == 2.5
    assert sorted(streams(made)) == ["audio", "video"]
    assert streams(silent) == ["video"]


async def test_subtitles_are_laid_on_a_clip_in_groups_timed_to_the_lines(ffmpeg):
    files = FakeFiles()

    result = await tools(files)["AddSubtitlesToVideo"].handler(
        project="Campana", video_path="clip.mp4",
        lines=[{"text": "Ahora abrimos los sábados. Agenda tu cita", "start_seconds": 0.5, "end_seconds": 6.0}],
    )

    command = ffmpeg.calls[-1]
    graph = command[command.index("-filter_complex") + 1]
    assert graph.count("overlay=0:0") >= 2 and "between(t,0.500," in graph
    assert command[command.index("-c:a") + 1] == "copy"
    assert files.written == {"Campana/clip-con-subtitulos.mp4": (b"result mp4", "video/mp4")}
    assert "Saved Campana/clip-con-subtitulos.mp4" in result


async def test_subtitles_with_no_words_to_write_are_a_message(ffmpeg):
    result = await tools(FakeFiles())["AddSubtitlesToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[{"text": "Hola", "start_seconds": 2, "end_seconds": 1}]
    )

    assert result.startswith("Could not add the subtitles")


async def test_a_voice_can_carry_its_words_timed_to_the_real_speech(ffmpeg, said):
    ffmpeg.speech_seconds = [3.0, 3.0]
    files = FakeFiles()

    result = await tools(files)["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", captions=True,
        lines=[{"text": "Ahora abrimos los sábados", "start_seconds": 0}, {"text": "Agenda tu cita hoy", "start_seconds": 4}],
    )

    command = ffmpeg.calls[-1]
    graph = command[command.index("-filter_complex") + 1]
    assert "between(t,4.000," in graph
    assert "subtitles written" in result
    assert "Saved Campana/clip-con-voz.mp4" in result


async def test_a_voice_without_captions_writes_none(ffmpeg, said):
    result = await tools(FakeFiles())["AddVoiceoverToVideo"].handler(
        project="Campana", video_path="clip.mp4", lines=[{"text": "Hola, bienvenidos"}]
    )

    assert "subtitles" not in result


async def test_each_shape_is_saved_under_the_clips_name_and_the_shape(ffmpeg):
    files = FakeFiles()

    result = await tools(files)["ReframeVideo"].handler(
        project="Campana", video_path="clip.mp4", shapes=["16:9", "1:1"]
    )

    assert set(files.written) == {"Campana/clip-16x9.mp4", "Campana/clip-1x1.mp4"}
    assert "Campana/clip-16x9.mp4" in result and "848x476" in result


async def test_a_shape_the_clip_already_has_is_not_made_again(ffmpeg):
    files = FakeFiles()
    ffmpeg.clip = probed()  # 480x848: already 9:16

    result = await tools(files)["ReframeVideo"].handler(project="Campana", video_path="clip.mp4", shapes=["9:16", "1:1"])

    assert set(files.written) == {"Campana/clip-1x1.mp4"}
    assert "9:16: the video is already 9:16" in result


async def test_nothing_made_says_why(ffmpeg):
    result = await tools(FakeFiles())["ReframeVideo"].handler(project="Campana", video_path="clip.mp4", shapes=["9:16"])

    assert result.startswith("No version was made") and "already 9:16" in result
