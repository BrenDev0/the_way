"""A worker that says it is done is held to the storyboard the user approved."""

import json
from types import SimpleNamespace

from src.projects.domain import Folder, ProjectFile
from src.video import finish, overlay

FOLDER = "tasks/printer-1a2b"


def stored_file():
    return ProjectFile.__new__(ProjectFile)


class Workspace:
    def __init__(self, files):
        self.files = files

    async def workspace(self):
        return SimpleNamespace(name=".the_way")

    async def tree(self, project):
        return [(f"{FOLDER}", Folder.__new__(Folder)), *((path, stored_file()) for path in self.files)]

    async def read_bytes(self, project, path, limit=None):
        return None, self.files[path]


def board(**more):
    return json.dumps({"approved_by_user": True, "shots": [{"start_seconds": 0, "end_seconds": 10}], **more}).encode()


def sound(monkeypatch, has_audio):
    async def probe(data):
        return overlay.VideoInfo(1280, 720, 10.0, has_audio)

    monkeypatch.setattr(overlay, "probe_bytes", probe)


async def test_a_silent_video_whose_storyboard_has_music_sends_the_worker_back(monkeypatch):
    sound(monkeypatch, False)
    files = Workspace({f"{FOLDER}/printer-storyboard.json": board(music="classical"), f"{FOLDER}/printer.mp4": b"mp4"})

    left = await finish.missing_sound(files, FOLDER)

    assert left.startswith("NOT FINISHED") and "'classical'" in left and "AddMusicToVideo" in left


async def test_nothing_is_missing_once_a_video_has_sound_or_the_storyboard_asks_for_none(monkeypatch):
    sound(monkeypatch, True)
    with_music = Workspace({f"{FOLDER}/s.json": board(music="jazz"), f"{FOLDER}/v.mp4": b"mp4"})
    assert await finish.missing_sound(with_music, FOLDER) is None

    sound(monkeypatch, False)
    silent_by_plan = Workspace({f"{FOLDER}/s.json": board(), f"{FOLDER}/v.mp4": b"mp4"})
    unapproved = Workspace({f"{FOLDER}/s.json": json.dumps({"music": "jazz"}).encode(), f"{FOLDER}/v.mp4": b"mp4"})
    no_video = Workspace({f"{FOLDER}/s.json": board(music="jazz")})
    assert await finish.missing_sound(silent_by_plan, FOLDER) is None
    assert await finish.missing_sound(unapproved, FOLDER) is None
    assert await finish.missing_sound(no_video, FOLDER) is None


async def test_a_voiceover_in_the_storyboard_counts_too(monkeypatch):
    sound(monkeypatch, False)
    files = Workspace({f"{FOLDER}/s.json": board(voiceover=["Hola"]), f"{FOLDER}/v.mp4": b"mp4"})

    assert "AddVoiceoverToVideo" in await finish.missing_sound(files, FOLDER)
