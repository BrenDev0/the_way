from types import SimpleNamespace

import pytest

from src.video import captions, overlay, reframe


def test_a_sentence_is_split_into_groups_that_fit_the_screen():
    groups = captions.split("Ahora abrimos los sábados. Agenda tu cita hoy mismo con nosotros")

    assert groups[0] == "Ahora abrimos los sábados."
    assert all(len(group.split()) <= captions.MAX_WORDS and len(group) <= captions.MAX_CHARS + 12 for group in groups)
    assert " ".join(groups) == "Ahora abrimos los sábados. Agenda tu cita hoy mismo con nosotros"


def test_a_long_run_of_words_is_cut_in_even_parts_never_a_lonely_word():
    assert captions.split("uno dos tres cuatro cinco seis siete") == ["uno dos tres cuatro", "cinco seis siete"]
    assert captions.split("Sí. Claro que sí") == ["Sí.", "Claro que sí"]


def test_the_groups_of_a_line_share_its_seconds_and_follow_each_other():
    made = captions.cards([("Ahora abrimos los sábados. Agenda tu cita hoy", 1.0, 5.0)])

    assert made[0].start == 1.0 and made[-1].end == 5.0
    assert all(a.end == b.start for a, b in zip(made, made[1:], strict=False))
    assert len(made) >= 2


def test_a_line_that_ends_before_it_starts_is_skipped():
    assert captions.cards([("Hola", 3.0, 2.0), ("", 0.0, 2.0)]) == []


def test_the_words_sit_above_the_app_buttons_in_a_vertical_video_only():
    vertical = captions.style_for(overlay.VideoInfo(720, 1280, 10.0))
    wide = captions.style_for(overlay.VideoInfo(1280, 720, 10.0))

    assert vertical.lift == round(1280 * captions.VERTICAL_LIFT)
    assert wide.lift == round(720 * captions.WIDE_LIFT)
    assert vertical.size == wide.size == round(720 * 0.052)


def test_a_new_shape_keeps_the_longer_side_and_a_square_the_shorter():
    wide = overlay.VideoInfo(1280, 720, 10.0)
    tall = overlay.VideoInfo(720, 1280, 10.0)

    assert reframe.size_for(wide, "9:16") == (720, 1280)
    assert reframe.size_for(tall, "16:9") == (1280, 720)
    assert reframe.size_for(wide, "1:1") == (720, 720)
    assert reframe.size_for(wide, "4:5") == (1024, 1280)


def test_a_fitted_version_blurs_a_copy_behind_the_whole_picture():
    fit = reframe.command(SimpleNamespace(), SimpleNamespace(), 720, 1280, "fit")
    crop = reframe.command(SimpleNamespace(), SimpleNamespace(), 720, 1280, "crop")

    assert "boxblur" in fit[fit.index("-filter_complex") + 1] and "decrease" in fit[fit.index("-filter_complex") + 1]
    assert "boxblur" not in crop[crop.index("-filter_complex") + 1] and "crop=720:1280" in crop[crop.index("-filter_complex") + 1]
    assert fit[fit.index("-c:a") + 1] == "copy"


@pytest.mark.parametrize("shape", ["2:3", "3:4"])
async def test_a_shape_the_tool_does_not_make_is_refused(shape):
    with pytest.raises(overlay.OverlayError):
        await reframe.make(b"x", shape, "fit")
