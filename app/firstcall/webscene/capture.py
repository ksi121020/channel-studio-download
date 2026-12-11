"""웹 장면을 브라우저(엣지·크롬)로 한 장씩 찍는다.

PC 에는 네이버 블로그 기능 때 설치한 playwright 가 있다. 브라우저는 PC 에 있는 엣지나 크롬을 그대로 쓴다
(크로미움을 새로 내려받지 않는다). 둘 다 없을 때만 playwright 의 크로미움을 쓴다.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

ENGINE = Path(__file__).with_name("engine.html")


class CaptureError(RuntimeError):
    pass


def installed() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def _launch_args() -> dict[str, Any]:
    args = ["--force-color-profile=srgb", "--hide-scrollbars", "--disable-gpu-vsync", "--mute-audio",
            "--autoplay-policy=no-user-gesture-required", "--allow-file-access-from-files"]
    if os.name != "nt":
        args.append("--no-sandbox")
    if os.name == "nt":
        try:
            from ..studio.naverblog import _edge_or_chrome
            ch = _edge_or_chrome()
        except Exception:
            ch = ""
        if ch:
            return {"channel": ch, "args": args}
        return {"args": args}
    exe = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    return {"executable_path": exe, "args": args} if exe else {"args": args}


class Page:
    """with Page(W, H) as pg: pg.load(comp); pg.shot(t) → JPEG 바이트."""

    def __init__(self, W: int, H: int, scale: float = 1.0, quality: int = 92):
        self.W, self.H, self.scale, self.quality = W, H, scale, quality
        self._pw = self._browser = self._page = None

    def __enter__(self) -> "Page":
        if not installed():
            raise CaptureError("웹 장면을 찍는 도구(playwright)가 이 PC에 없어요. 네이버 블로그 기능의 준비(설치)를 한 번 하면 같이 들어와요.")
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(headless=True, **_launch_args())
        except Exception as e:
            try:
                self._browser = self._pw.chromium.launch(headless=True, args=["--no-sandbox"] if os.name != "nt" else [])
            except Exception:
                self.close()
                raise CaptureError(f"브라우저를 열지 못했어요: {str(e)[:200]}")
        self._page = self._browser.new_page(viewport={"width": self.W, "height": self.H},
                                            device_scale_factor=self.scale)
        self._page.goto(ENGINE.resolve().as_uri())
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        for obj, meth in ((self._browser, "close"), (self._pw, "stop")):
            try:
                if obj is not None:
                    getattr(obj, meth)()
            except Exception:
                pass
        self._pw = self._browser = self._page = None

    def load(self, comp: dict[str, Any]) -> dict[str, Any]:
        info = self._page.evaluate("c => boot(c)", comp)
        # 글꼴과 그림이 다 들어올 때까지 기다린다(안 그러면 첫 틀이 빈 글꼴로 찍힌다)
        self._page.evaluate("""async () => {
            await document.fonts.ready;
            const urls = new Set();
            for (const el of document.querySelectorAll('*')) {
              const bg = getComputedStyle(el).backgroundImage;
              const m = bg && bg.match(/url\\("?([^")]+)"?\\)/);
              if (m) urls.add(m[1]);
            }
            for (const im of document.images) urls.add(im.src);
            await Promise.all([...urls].map(u => new Promise(r => { const i = new Image(); i.onload = i.onerror = r; i.src = u; })));
            const vids = [...document.querySelectorAll('video')];
            await Promise.all(vids.map(v => v.readyState >= 2 ? 1 : new Promise(r => { v.onloadeddata = r; v.onerror = r; setTimeout(r, 8000); })));
            return true;
        }""")
        return info

    def shot(self, t: float) -> bytes:
        self._page.evaluate("t => (window.seekAsync ? seekAsync(t) : seek(t))", float(t))
        return self._page.screenshot(type="jpeg", quality=self.quality)
