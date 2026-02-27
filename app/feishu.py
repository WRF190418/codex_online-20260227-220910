from __future__ import annotations

import json
from pathlib import Path
import time

import requests

from .config import Settings


FEISHU_BASE_URL = "https://open.feishu.cn/open-apis"


class FeishuError(RuntimeError):
    pass


class FeishuClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._session = requests.Session()
        self._tenant_access_token: str | None = None
        self._token_expire_at: float = 0

    def _ensure_credentials(self) -> None:
        if not self.settings.feishu_app_id or not self.settings.feishu_app_secret:
            raise FeishuError("FEISHU_APP_ID / FEISHU_APP_SECRET is not configured")

    def _get_access_token(self) -> str:
        self._ensure_credentials()
        now = time.time()
        if self._tenant_access_token and now < self._token_expire_at - 60:
            return self._tenant_access_token

        resp = self._session.post(
            f"{FEISHU_BASE_URL}/auth/v3/tenant_access_token/internal",
            json={
                "app_id": self.settings.feishu_app_id,
                "app_secret": self.settings.feishu_app_secret,
            },
            timeout=15,
        )
        data = resp.json()
        if resp.status_code != 200 or data.get("code") != 0:
            raise FeishuError(f"failed to get tenant_access_token: {data}")

        self._tenant_access_token = str(data["tenant_access_token"])
        self._token_expire_at = now + int(data.get("expire", 7200))
        return self._tenant_access_token

    def _auth_header(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._get_access_token()}"}

    @staticmethod
    def _raise_if_failed(response: requests.Response) -> dict:
        data = response.json()
        if response.status_code != 200 or data.get("code") != 0:
            raise FeishuError(f"feishu api error: {data}")
        return data

    def send_message(
        self,
        *,
        receive_id_type: str,
        receive_id: str,
        msg_type: str,
        content: dict[str, str],
    ) -> dict:
        payload = {
            "receive_id": receive_id,
            "msg_type": msg_type,
            "content": json.dumps(content, ensure_ascii=False),
        }
        headers = {
            **self._auth_header(),
            "Content-Type": "application/json; charset=utf-8",
        }
        resp = self._session.post(
            f"{FEISHU_BASE_URL}/im/v1/messages?receive_id_type={receive_id_type}",
            headers=headers,
            json=payload,
            timeout=20,
        )
        return self._raise_if_failed(resp)

    def send_text_to_chat(self, chat_id: str, text: str) -> dict:
        return self.send_message(
            receive_id_type="chat_id",
            receive_id=chat_id,
            msg_type="text",
            content={"text": text},
        )

    def upload_image(self, image_path: Path) -> str:
        with image_path.open("rb") as fp:
            resp = self._session.post(
                f"{FEISHU_BASE_URL}/im/v1/images",
                headers=self._auth_header(),
                data={"image_type": "message"},
                files={"image": (image_path.name, fp)},
                timeout=60,
            )
        data = self._raise_if_failed(resp)
        return str(data["data"]["image_key"])

    def upload_file(self, file_path: Path) -> str:
        with file_path.open("rb") as fp:
            resp = self._session.post(
                f"{FEISHU_BASE_URL}/im/v1/files",
                headers=self._auth_header(),
                data={"file_type": "stream", "file_name": file_path.name},
                files={"file": (file_path.name, fp)},
                timeout=60,
            )
        data = self._raise_if_failed(resp)
        return str(data["data"]["file_key"])

    def send_image_to_chat(self, chat_id: str, image_path: Path) -> dict:
        image_key = self.upload_image(image_path)
        return self.send_message(
            receive_id_type="chat_id",
            receive_id=chat_id,
            msg_type="image",
            content={"image_key": image_key},
        )

    def send_file_to_chat(self, chat_id: str, file_path: Path) -> dict:
        file_key = self.upload_file(file_path)
        return self.send_message(
            receive_id_type="chat_id",
            receive_id=chat_id,
            msg_type="file",
            content={"file_key": file_key},
        )
