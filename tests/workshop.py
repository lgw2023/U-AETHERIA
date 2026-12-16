"""Live browser smoke test for the loopback workshop."""
import argparse
import hashlib
from pathlib import Path
import tempfile
import zipfile

from PIL import Image, ImageOps
from playwright.sync_api import sync_playwright, expect


def run(base, output, chrome):
    source = Path("fixtures/tall")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as directory, sync_playwright() as pw:
        bundle = Path(directory) / "tall.zip"
        with zipfile.ZipFile(bundle, "w") as archive:
            for file in sorted(source.iterdir()):
                archive.write(file, file.name)
        malformed = Path(directory) / "missing-recipe.zip"
        with zipfile.ZipFile(malformed, "w") as archive:
            archive.writestr("example.png", b"test")
        browser = pw.chromium.launch(executable_path=chrome, args=["--disable-background-networking"])
        page = browser.new_page(viewport={"width": 1400, "height": 950}, accept_downloads=True)
        external = []
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        def route(request):
            if request.request.url.startswith(base + "/"):
                request.continue_()
            else:
                external.append(request.request.url)
                request.abort()
        page.route("**/*", route)
        page.goto(base + "/")
        page.locator("#model").select_option(label="wide-fixture.broad-chibi")
        expect(page.locator("#resolution")).to_have_text("216 × 96 px")
        page.get_by_role("button", name="像素差分").click()
        expect(page.locator("#mode-label")).to_have_text("像素差分")
        page.locator("#upload").set_input_files(bundle)
        expect(page.locator("#resolution")).to_have_text("132 × 316 px")
        expect(page.get_by_text("物理响应 · 样例通过")).to_be_visible()
        page.locator("#pose").select_option("blink")
        expect(page.locator("#mode-label")).to_have_text("blink")
        drawing = page.locator("canvas")
        blink = drawing.evaluate("canvas => canvas.toDataURL()")
        page.get_by_role("button", name="停止").click()
        expect(page.locator("#mode-label")).to_have_text("中性重建")
        assert drawing.evaluate("canvas => canvas.toDataURL()") != blink
        page.locator("#surface").select_option("light")
        expect(page.locator("#stage")).to_have_class("light")
        page.get_by_role("button", name="iris-l z5").click()
        expect(page.locator("#part")).to_contain_text("iris / left")
        page.locator("#upload").set_input_files(malformed)
        expect(page.locator("#status")).to_contain_text("recipe.json")
        expect(page.locator("#resolution")).to_have_text("132 × 316 px")
        for label, filename in (("导出 Recipe", "recipe.json"), ("导出报告", "report.json")):
            with page.expect_download() as event:
                page.get_by_role("link", name=label).click()
            download = event.value
            download.save_as(output / filename)
            assert (output / filename).stat().st_size > 0
        assert hashlib.sha256((output / "recipe.json").read_bytes()).digest() == hashlib.sha256(
            (source / "recipe.json").read_bytes()).digest()
        page.screenshot(path=output / "workshop.png")
        page.set_viewport_size({"width": 390, "height": 820})
        assert page.evaluate("document.documentElement.scrollWidth") == 390
        page.screenshot(path=output / "workshop-mobile.png")
        editor = page.locator("#editor").get_attribute("href")
        page.locator("#registration").click()
        expect(page.locator("#size")).to_have_text("132 × 316")
        expect(page.locator("#changed")).to_have_text("0 px 变化")
        page.locator("#x").fill("50")
        page.locator("#x").press("Enter")
        expect(page.locator("#changed")).not_to_have_text("0 px 变化")
        page.locator("#undo").click()
        expect(page.locator("#changed")).to_have_text("0 px 变化")
        assert page.evaluate("document.documentElement.scrollWidth") == 390
        page.screenshot(path=output / "registration-mobile.png", full_page=True)
        # Edit the imported fixture, exercising the real GL cache even when paused.
        page.goto(base + editor)
        expect(page.locator("#stage")).to_have_attribute("data-ready", "true", timeout=15000)
        expect(page.locator("#part")).to_have_text("iris-l")
        def export(button, name):
            with page.expect_download() as event:
                page.locator("#" + button).click()
            path = output / (name + ".png")
            event.value.save_as(path)
            return Image.open(path).convert("RGBA")
        original = export("capture", "original")
        assert original.getbbox() and original.size == (132, 316)
        tile = export("source", "iris")
        alpha = tile.getchannel("A")
        tile = ImageOps.invert(tile.convert("RGB"))
        tile.putalpha(alpha)
        replacement = Path(directory) / "replacement.png"
        tile.save(replacement)
        page.locator("#png").set_input_files(replacement)
        expect(page.locator("#difference")).to_have_text("1 处替换")
        edited = export("capture", "edited")
        assert edited.tobytes() != original.tobytes()
        assert edited.getchannel("A").tobytes() == original.getchannel("A").tobytes()
        page.locator("#undo").click()
        expect(page.locator("#difference")).to_have_text("0 处替换")
        assert original.tobytes() == export("capture", "restored").tobytes()
        assert not external and not errors, (external, errors)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:18960")
    parser.add_argument("--output", type=Path, default=Path("evidence/workshop"))
    parser.add_argument("--chrome", default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    args = parser.parse_args()
    run(args.url, args.output, args.chrome)
    print("Workshop browser checks passed")
