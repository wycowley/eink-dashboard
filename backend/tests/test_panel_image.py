import io

import pytest
from PIL import Image, ImageDraw

from app.tools.builtin.panel_image import PanelImageError, PanelImageTool
from app.tools.images import data_url, hide_images, parse_data_url


def _png(image: Image.Image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return data_url("image/png", buf.getvalue())


def _decode(output: dict) -> Image.Image:
    _, raw = parse_data_url(output["image"])
    return Image.open(io.BytesIO(raw))


def _diagram() -> Image.Image:
    """A dark box on a big white margin, with a light-yellow sticky note."""
    image = Image.new("RGB", (1000, 1000), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((400, 450, 600, 550), fill=(30, 30, 120))
    draw.rectangle((620, 450, 700, 550), fill=(255, 240, 150))
    return image


async def test_drawing_is_black_and_white_at_the_box_size():
    out = await PanelImageTool().run({"image": _png(_diagram()), "width": 400, "height": 200}, {})
    picture = _decode(out)
    assert picture.size == (400, 200) and (out["width"], out["height"]) == (400, 200)
    assert set(picture.convert("L").get_flattened_data()) == {0, 255}


async def test_trim_makes_the_content_fill_the_box():
    image = _png(_diagram())
    trimmed = _decode(await PanelImageTool().run({"image": image, "width": 300, "height": 150}, {}))
    untrimmed = _decode(
        await PanelImageTool().run({"image": image, "width": 300, "height": 150, "trim": False}, {})
    )
    black = lambda p: sum(1 for v in p.convert("L").get_flattened_data() if v == 0)
    assert black(trimmed) > 4 * black(untrimmed)


async def test_photo_is_dithered():
    gradient = Image.linear_gradient("L").resize((200, 200)).convert("RGB")
    out = await PanelImageTool().run({"image": _png(gradient), "width": 200, "height": 200, "style": "photo", "trim": False}, {})
    middle = _decode(out).convert("L").crop((0, 90, 200, 110))
    assert set(middle.get_flattened_data()) == {0, 255}


async def test_transparent_becomes_white():
    clear = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
    out = await PanelImageTool().run({"image": _png(clear), "width": 50, "height": 50, "trim": False}, {})
    assert set(_decode(out).convert("L").get_flattened_data()) == {255}


async def test_picks_the_first_image_of_a_tool_output():
    out = await PanelImageTool().run(
        {"image": {"text": "", "images": [_png(_diagram())]}, "width": 80, "height": 40}, {}
    )
    assert _decode(out).size == (80, 40)


async def test_bad_images_are_refused():
    with pytest.raises(PanelImageError):
        await PanelImageTool().run({"image": "data:image/png;base64,bm90IGFuIGltYWdl"}, {})
    with pytest.raises(PanelImageError):
        await PanelImageTool().run({"image": {"text": "no pictures"}}, {})


def test_hide_images_keeps_everything_else():
    value = {"text": "hi", "images": [data_url("image/png", b"x" * 3000)], "n": 1}
    hidden = hide_images(value)
    assert hidden["text"] == "hi" and hidden["n"] == 1
    assert hidden["images"][0].startswith("[image/png, about 3 KB")


async def test_the_note_for_a_hidden_image_is_explained():
    note = hide_images(data_url("image/png", b"x" * 3000))
    with pytest.raises(PanelImageError, match="automation"):
        await PanelImageTool().run({"image": {"images": [note]}}, {})
