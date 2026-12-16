"""The image tools on fal's Nano Banana models: offered only with a fal key, the request
shaped for fal, and the result saved into the project."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from helpers import FakeBucketStore, make_tool_ports

from src.assistants.context import Credential, ToolContext
from src.images import config
from src.images import tools as image_tools


class FakeFiles:
    def __init__(self) -> None:
        self.stored = {("Campana", "fotos/casa.jpg"): (b"jpg-bytes", "image/jpeg")}
        self.written: dict[str, tuple[bytes, str]] = {}

    async def project(self, name: str):
        if name != "Campana":
            raise LookupError(f"No project named '{name}'")
        return SimpleNamespace(name=name)

    async def source(self, project, path: str):
        return project, path

    async def read_bytes(self, project, path: str, limit: int):
        data, content_type = self.stored[(project.name, path)]
        return SimpleNamespace(name=path, content_type=content_type), data

    async def write(self, project, path: str, content: bytes, overwrite: bool = False, content_type=None):
        self.written[f"{project.name}/{path}"] = (content, content_type)
        return SimpleNamespace(size_bytes=len(content))


class FakeFal:
    runs: list[tuple[str, dict]] = []
    uploads: list[str] = []

    def __init__(self, key: str) -> None:
        assert key == "fal-test"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def upload(self, name: str, data: bytes, content_type: str) -> str:
        FakeFal.uploads.append(name)
        return f"https://files.fal/{name}"

    async def run(self, endpoint: str, body: dict, timeout_seconds: float) -> dict:
        FakeFal.runs.append((endpoint, body))
        return {"images": [{"url": f"https://cdn.fal/{number}.png"} for number in range(body["num_images"])]}

    async def download(self, url: str) -> bytes:
        return f"image from {url}".encode()


@pytest.fixture(autouse=True)
def fal(monkeypatch):
    FakeFal.runs, FakeFal.uploads = [], []
    monkeypatch.setattr(image_tools, "FalClient", FakeFal)


def context(files, credentials) -> ToolContext:
    return ToolContext(
        files=files,  # type: ignore[arg-type]
        ports=make_tool_ports(),
        organization_id=uuid4(),
        user_id=uuid4(),
        user_role="member",
        bucket_store=FakeBucketStore(),
        credentials=credentials,
        llm_factory=None,  # type: ignore[arg-type]
    )


FAL_ONLY = {"fal": Credential(secret="fal-test")}
BOTH = {"fal": Credential(secret="fal-test"), "openai": Credential(secret="sk-test")}


def test_the_models_offered_are_those_the_organization_has_a_key_for():
    files = FakeFiles()
    assert not image_tools.available(context(files, {}))

    only_fal = image_tools.build(context(files, FAL_ONLY))
    assert only_fal["GenerateImages"].choices == {"model": config.FAL_MODELS}
    # 2.1 makes images from text only
    assert only_fal["EditImage"].choices == {"model": (config.NANO_BANANA_PRO, config.NANO_BANANA)}

    both = image_tools.build(context(files, BOTH))
    assert both["GenerateImages"].choices == {"model": config.MODELS}
    assert both["GenerateImages"].choices["model"][0] == config.FLARE


async def test_generating_on_fal_shapes_the_request_and_saves_each_image():
    files = FakeFiles()
    tools = image_tools.build(context(files, FAL_ONLY))

    reply = await tools["GenerateImages"].handler(
        project="Campana",
        images=[
            {"prompt": "una casa", "output_path": "gen/casa.png", "size": "1536x1024", "quality": "high"},
            {"prompt": "un logo", "output_path": "gen/logo.webp", "background": "transparent"},
        ],
        model=config.NANO_BANANA_PRO,
    )

    assert "Generated with Nano Banana Pro" in reply
    assert ("fal-ai/nano-banana-pro", {"prompt": "una casa", "num_images": 1, "output_format": "png",
                                       "aspect_ratio": "3:2", "resolution": "2K"}) in FakeFal.runs
    assert files.written["Campana/gen/casa.png"][0] == b"image from https://cdn.fal/0.png"
    assert files.written["Campana/gen/logo.webp"][1] == "image/webp"
    assert "cannot make a transparent background" in reply


async def test_a_model_without_a_key_falls_back_to_one_with_it():
    files = FakeFiles()
    tools = image_tools.build(context(files, FAL_ONLY))

    reply = await tools["GenerateImages"].handler(
        project="Campana", images=[{"prompt": "x", "output_path": "a.png"}], model=config.FLARE
    )

    assert "Nano Banana Pro" in reply and FakeFal.runs[0][0] == "fal-ai/nano-banana-pro"


async def test_editing_on_fal_uploads_the_sources_and_makes_each_variation():
    files = FakeFiles()
    tools = image_tools.build(context(files, FAL_ONLY))

    reply = await tools["EditImage"].handler(
        project="Campana", source_paths=["fotos/casa.jpg"], prompt="de noche",
        output_paths=["ed/1.png", "ed/2.png"], model=config.NANO_BANANA_21,
    )

    # 2.1 cannot edit: Nano Banana Pro does it
    endpoint, body = FakeFal.runs[0]
    assert endpoint == "fal-ai/nano-banana-pro/edit"
    assert body["image_urls"] == ["https://files.fal/casa.jpg"] and body["num_images"] == 2
    assert set(files.written) == {"Campana/ed/1.png", "Campana/ed/2.png"}
    assert "Edited with Nano Banana Pro" in reply


async def test_a_mask_needs_a_gpt_image_model():
    tools = image_tools.build(context(FakeFiles(), FAL_ONLY))

    reply = await tools["EditImage"].handler(
        project="Campana", source_paths=["fotos/casa.jpg"], prompt="x", output_paths=["a.png"],
        mask_path="fotos/casa.jpg", model=config.NANO_BANANA_PRO,
    )

    assert reply == image_tools.NO_MASK and not FakeFal.runs
