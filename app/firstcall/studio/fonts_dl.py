"""0.5.1 좋은 글꼴 받기: 프리텐다드(자막·본문), 페이퍼로지(제목), 블랙한산스(큰 글자).

모두 SIL 오픈 폰트 라이선스(OFL)라 영상에 써도 된다. 대표님 PC의 프로그램이 직접 받아서 assets/fonts 에 넣는다.
받은 파일은 지문(sha256)과 글꼴로 열리는지 확인한 뒤에만 넣는다.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any, Callable

import requests

FONTS: list[dict[str, Any]] = [
    {"name": "프리텐다드", "url": "https://github.com/orioncactus/pretendard/releases/download/v1.3.9/Pretendard-1.3.9.zip",
     "sha256": "04be351a74d6bf7d60c480a3087e51d185485d35a52023142af1df19eb8c428a",
     "files": ["Pretendard-Black.otf", "Pretendard-ExtraBold.otf", "Pretendard-Bold.otf", "Pretendard-SemiBold.otf"]},
    {"name": "페이퍼로지", "url": "https://github.com/Freesentation/paperlogy/raw/main/Paperlogy-1.001.zip",
     "sha256": "6ffa5c8fc7539c61f419dcd2c4dd714556412f2455d26399e83792968c7b23d6",
     "files": ["Paperlogy-9Black.ttf", "Paperlogy-8ExtraBold.ttf", "Paperlogy-7Bold.ttf"]},
    {"name": "블랙한산스", "url": "https://github.com/google/fonts/raw/main/ofl/blackhansans/BlackHanSans-Regular.ttf",
     "sha256": "", "files": ["BlackHanSans-Regular.ttf"]},
]


def installed(fonts_dir: Path) -> dict[str, bool]:
    return {f["name"]: all((fonts_dir / n).exists() for n in f["files"]) for f in FONTS}


def _usable(data: bytes) -> bool:
    from PIL import ImageFont

    try:
        f = ImageFont.truetype(io.BytesIO(data), 40)
        return f.getlength("가나다 ABC 123") > 0
    except Exception:
        return False


def install(fonts_dir: Path, step: Callable[[str], None] | None = None, http: Any = None) -> dict[str, Any]:
    http = http or requests
    fonts_dir.mkdir(parents=True, exist_ok=True)
    done, errors = [], []
    for f in FONTS:
        if all((fonts_dir / n).exists() for n in f["files"]):
            done.append(f["name"])
            continue
        if step:
            step(f"{f['name']} 글꼴을 받는 중이에요")
        try:
            r = http.get(f["url"], timeout=120, allow_redirects=True)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            data = r.content
            if f["sha256"] and hashlib.sha256(data).hexdigest() != f["sha256"]:
                raise RuntimeError("받은 파일의 지문이 달라요(내려받다 깨졌거나 바뀐 파일)")
            if f["url"].endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    names = z.namelist()
                    for want in f["files"]:
                        same = [n for n in names if n.replace("\\", "/").split("/")[-1] == want]
                        same.sort(key=lambda n: (0 if "/static/" in "/" + n.replace("\\", "/") else 1, len(n)))
                        member = same[0] if same else None
                        if not member:
                            raise RuntimeError(f"압축 안에 {want} 이 없어요")
                        blob = z.read(member)
                        if not _usable(blob):
                            raise RuntimeError(f"{want} 을 글꼴로 열 수 없어요")
                        (fonts_dir / want).write_bytes(blob)
            else:
                if not _usable(data):
                    raise RuntimeError("글꼴로 열 수 없어요")
                (fonts_dir / f["files"][0]).write_bytes(data)
            done.append(f["name"])
        except Exception as e:
            errors.append(f"{f['name']}: {str(e)[:160]}")
    note = fonts_dir / "받은_글꼴_라이선스.txt"
    note.write_text("프리텐다드·페이퍼로지·블랙한산스는 SIL 오픈 폰트 라이선스(OFL 1.1)예요. "
                    "영상·썸네일에 써도 되고, 글꼴 파일만 따로 파는 것은 안 돼요.\n", encoding="utf-8")
    return {"done": done, "errors": errors, "installed": installed(fonts_dir)}
