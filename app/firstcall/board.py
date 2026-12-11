"""승인함: 구글 시트 + 드라이브 미리보기.

대표님은 휴대폰의 구글 시트 앱에서 '승인함' 탭을 열고, 미리보기 링크로 영상을 본 뒤
'상태' 칸을 '대기' → '승인' 또는 '보류'로 바꾸면 된다. 프로그램이 한 시간마다 확인한다.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

FOLDER_NAME = "첫콜막콜 자동화"
SHEET_NAME = "첫콜막콜 승인함"
TAB_INBOX = "승인함"
TAB_STATS = "성과"
TAB_REPORT = "주간리포트"

HEADERS = ["영상번호", "상태", "만든 날", "제목", "위험도", "확인할 점", "미리보기", "장면 그림",
           "대본", "근거 자료", "게시 예정", "유튜브", "메모"]
COL = {h: i for i, h in enumerate(HEADERS)}
STATUS_CHOICES = ["대기", "승인", "보류", "예약됨", "오류"]
RISK_KO = {"low": "낮음", "medium": "보통", "high": "높음"}


def _col_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


class Board:
    def __init__(self, sheets: Any, drive: Any, meta: dict[str, Any]):
        self.sheets = sheets
        self.drive = drive
        self.meta = meta            # store.data["meta"] (sheet_id, folder_id 저장)

    # ------------------------------------------------------------------ 준비
    def ensure(self) -> dict[str, str]:
        if not self.meta.get("folder_id"):
            folder = self.drive.files().create(
                body={"name": FOLDER_NAME, "mimeType": "application/vnd.google-apps.folder"},
                fields="id",
            ).execute()
            self.meta["folder_id"] = folder["id"]
        if not self.meta.get("sheet_id"):
            sheet = self.sheets.spreadsheets().create(
                body={
                    "properties": {"title": SHEET_NAME, "locale": "ko_KR", "timeZone": "Asia/Seoul"},
                    "sheets": [
                        {"properties": {"title": TAB_INBOX, "gridProperties": {"frozenRowCount": 1}}},
                        {"properties": {"title": TAB_STATS, "gridProperties": {"frozenRowCount": 1}}},
                        {"properties": {"title": TAB_REPORT, "gridProperties": {"frozenRowCount": 1}}},
                    ],
                },
                fields="spreadsheetId,spreadsheetUrl,sheets.properties",
            ).execute()
            sid = sheet["spreadsheetId"]
            self.meta["sheet_id"] = sid
            self.meta["sheet_url"] = sheet.get("spreadsheetUrl", "")
            inbox_gid = next(s["properties"]["sheetId"] for s in sheet["sheets"]
                             if s["properties"]["title"] == TAB_INBOX)
            self.meta["inbox_gid"] = inbox_gid
            self._write(f"{TAB_INBOX}!A1", [HEADERS])
            self._write(f"{TAB_REPORT}!A1", [["날짜", "리포트"]])
            self.sheets.spreadsheets().batchUpdate(spreadsheetId=sid, body={"requests": [
                {"setDataValidation": {
                    "range": {"sheetId": inbox_gid, "startRowIndex": 1, "startColumnIndex": COL["상태"],
                              "endColumnIndex": COL["상태"] + 1},
                    "rule": {"condition": {"type": "ONE_OF_LIST",
                                           "values": [{"userEnteredValue": v} for v in STATUS_CHOICES]},
                             "strict": True, "showCustomUi": True},
                }},
                {"repeatCell": {
                    "range": {"sheetId": inbox_gid, "startRowIndex": 0, "endRowIndex": 1},
                    "cell": {"userEnteredFormat": {"textFormat": {"bold": True},
                                                   "backgroundColor": {"red": 1, "green": 0.85, "blue": 0.4}}},
                    "fields": "userEnteredFormat(textFormat,backgroundColor)",
                }},
            ]}).execute()
            # 시트를 자동화 폴더로 옮긴다
            info = self.drive.files().get(fileId=sid, fields="parents").execute()
            self.drive.files().update(
                fileId=sid, addParents=self.meta["folder_id"],
                removeParents=",".join(info.get("parents", [])), fields="id",
            ).execute()
        return {"sheet_id": self.meta["sheet_id"], "sheet_url": self.meta.get("sheet_url", "")}

    def _write(self, rng: str, values: list[list[Any]]) -> None:
        self.sheets.spreadsheets().values().update(
            spreadsheetId=self.meta["sheet_id"], range=rng,
            valueInputOption="USER_ENTERED", body={"values": values},
        ).execute()

    # ------------------------------------------------------------------ 미리보기 올리기
    def upload_preview(self, path: Path, mime: str) -> dict[str, str]:
        from googleapiclient.http import MediaFileUpload

        media = MediaFileUpload(str(path), mimetype=mime, resumable=True)
        f = self.drive.files().create(
            body={"name": path.name, "parents": [self.meta["folder_id"]]},
            media_body=media, fields="id,webViewLink",
        ).execute()
        return {"id": f["id"], "link": f.get("webViewLink", "")}

    # ------------------------------------------------------------------ 행 추가·읽기·고치기
    def add(self, item: dict[str, Any], status: str) -> None:
        script = item["script"]
        say = "\n".join(f"{i + 1}. {s['say']}" for i, s in enumerate(script.get("scenes", [])))
        sources = "\n".join(f"{s.get('publisher') or s.get('title')}: {s.get('url')}"
                            for s in script.get("sources", []))
        row = [""] * len(HEADERS)
        row[COL["영상번호"]] = item["id"]
        row[COL["상태"]] = status
        row[COL["만든 날"]] = item.get("created_at", "")[:16].replace("T", " ")
        row[COL["제목"]] = script.get("title", "")
        row[COL["위험도"]] = RISK_KO.get(item.get("risk", ""), item.get("risk", ""))
        row[COL["확인할 점"]] = "\n".join(item.get("check_points") or [])
        if item.get("preview_link"):
            row[COL["미리보기"]] = f'=HYPERLINK("{item["preview_link"]}","영상 보기")'
        if item.get("sheet_link"):
            row[COL["장면 그림"]] = f'=HYPERLINK("{item["sheet_link"]}","장면 보기")'
        row[COL["대본"]] = say[:4000]
        row[COL["근거 자료"]] = sources[:2000]
        self.sheets.spreadsheets().values().append(
            spreadsheetId=self.meta["sheet_id"], range=f"{TAB_INBOX}!A1",
            valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
            body={"values": [row]},
        ).execute()

    def read(self) -> dict[str, dict[str, Any]]:
        """영상번호 → {row(1부터), 상태, 메모}"""
        res = self.sheets.spreadsheets().values().get(
            spreadsheetId=self.meta["sheet_id"], range=f"{TAB_INBOX}!A2:{_col_letter(len(HEADERS) - 1)}",
        ).execute()
        out: dict[str, dict[str, Any]] = {}
        for i, row in enumerate(res.get("values", []) or []):
            if not row or not row[0]:
                continue
            row = row + [""] * (len(HEADERS) - len(row))
            out[row[0]] = {"row": i + 2, "status": row[COL["상태"]].strip(), "memo": row[COL["메모"]].strip()}
        return out

    def set(self, row: int, **values: str) -> None:
        data = []
        for name, value in values.items():
            col = _col_letter(COL[name])
            data.append({"range": f"{TAB_INBOX}!{col}{row}", "values": [[value]]})
        self.sheets.spreadsheets().values().batchUpdate(
            spreadsheetId=self.meta["sheet_id"],
            body={"valueInputOption": "USER_ENTERED", "data": data},
        ).execute()

    def write_stats(self, rows: list[list[Any]]) -> None:
        self.sheets.spreadsheets().values().clear(
            spreadsheetId=self.meta["sheet_id"], range=f"{TAB_STATS}!A:Z").execute()
        self._write(f"{TAB_STATS}!A1", rows)

    def add_report(self, day: str, text: str) -> None:
        self.sheets.spreadsheets().values().append(
            spreadsheetId=self.meta["sheet_id"], range=f"{TAB_REPORT}!A1",
            valueInputOption="RAW", insertDataOption="INSERT_ROWS",
            body={"values": [[day, text]]},
        ).execute()
