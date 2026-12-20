"""本机后端 API 客户端（仅 Qt 界面使用；服务仍是 app/server.py）。

线程安全：使用 requests.Session；调用方在后台线程调用同步方法，回调切回 Qt 主线程。
"""
from __future__ import annotations

import json
import os
import urllib.parse
from typing import Any

import requests

DEFAULT_BASE_URL = os.environ.get("ARTIST_COLLECTOR_API", "http://127.0.0.1:8788").rstrip("/")


class ApiError(RuntimeError):
    def __init__(self, message: str, status: int = 0, code: str = "", payload: dict | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.payload = payload or {}

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.message


class ApiClient:
    def __init__(self, base_url: str | None = None, timeout: float = 45.0):
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "ArtistCollector-Qt/2.0", "Accept": "application/json"})

    # -- low level -----------------------------------------------------------
    def request(self, method: str, path: str, body: Any = None, timeout: float | None = None,
                params: dict | None = None, headers: dict | None = None) -> Any:
        if not path.startswith("/"):
            path = "/" + path
        url = self.base_url + path
        try:
            resp = self.session.request(
                method.upper(), url, json=body, params=params,
                headers=headers or None,
                timeout=timeout if timeout is not None else self.timeout,
            )
        except requests.RequestException as exc:
            raise ApiError("无法连接本机服务：%s" % exc, 0, "connection_error") from exc
        payload: Any = None
        try:
            payload = resp.json()
        except Exception:
            payload = None
        if resp.status_code >= 400:
            msg = ""
            code = ""
            if isinstance(payload, dict):
                msg = str(payload.get("message") or payload.get("error") or "")
                code = str(payload.get("error") or "")
            if not msg:
                msg = "服务返回错误（HTTP %s）" % resp.status_code
            raise ApiError(msg, resp.status_code, code, payload if isinstance(payload, dict) else None)
        if payload is None:
            raise ApiError("服务返回了无法解析的内容。", resp.status_code, "bad_json")
        if isinstance(payload, dict) and payload.get("ok") is False:
            msg = str(payload.get("message") or payload.get("error") or "操作失败")
            raise ApiError(msg, resp.status_code, str(payload.get("error") or ""), payload)
        return payload

    def get(self, path: str, **kw: Any) -> Any:
        return self.request("GET", path, **kw)

    def post(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self.request("POST", path, body=body, **kw)

    def patch(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self.request("PATCH", path, body=body, **kw)

    def delete(self, path: str, **kw: Any) -> Any:
        return self.request("DELETE", path, **kw)

    def shutdown_app(self, timeout: float = 4.0) -> dict:
        """请求本机后端优雅退出（仅供托盘「退出画师收集器」使用）。"""
        return self.request(
            "POST", "/api/app/shutdown", body={"confirm": True}, timeout=timeout,
            headers={"X-Artist-Collector": "shutdown"},
        )

    # -- media ---------------------------------------------------------------
    def media_url(self, ref: str | None) -> str:
        """把数据库里的 images/... 相对路径转成后端 /media/ 地址。"""
        text = str(ref or "").strip()
        if not text:
            return ""
        if text.startswith("http://") or text.startswith("https://"):
            return text
        return self.base_url + "/media/" + urllib.parse.quote(text.lstrip("/"), safe="/")

    def artist_url(self, artist_id: str) -> str:
        return "/api/artists/" + urllib.parse.quote(str(artist_id), safe="")

    # -- convenience ---------------------------------------------------------
    def health(self) -> dict:
        return self.get("/api/health", timeout=6)

    def artists(self, **params: Any) -> dict:
        return self.get("/api/artists", params=params or None, timeout=30)

    def artist(self, artist_id: str) -> dict:
        return self.get(self.artist_url(artist_id), timeout=30)

    def patch_artist(self, artist_id: str, body: dict, *, timeout: float = 30.0) -> dict:
        """局部更新画师档案（只传后端白名单字段，例如 main_tag / sub_tags）。"""
        return self.patch(self.artist_url(artist_id), body=body, timeout=timeout)

    def folders(self) -> dict:
        return self.get("/api/folders", timeout=10)

    def following(self) -> dict:
        return self.get("/api/following", timeout=20)

    def crawler(self) -> dict:
        return self.get("/api/crawler", timeout=15)

    def crawler_status(self) -> dict:
        """全局抓取 + Eagle 同步进度；详情轮询用它显示阶段/计数，不再只看详情里的 running。"""
        return self.get("/api/crawler/status", timeout=10)

    def eagle_folders(self) -> dict:
        return self.get("/api/eagle/folders", timeout=20)

    def settings(self) -> dict:
        return self.get("/api/settings", timeout=10)

    def save_settings(self, body: dict) -> dict:
        return self.post("/api/settings", body=body, timeout=15)

    def categories(self) -> dict:
        return self.get("/api/categories", timeout=15)

    def crawler_auth(self) -> dict:
        return self.get("/api/crawler-auth", timeout=10)

    def set_crawler_auth(self, body: dict) -> dict:
        return self.post("/api/crawler-auth", body=body, timeout=15)

    def crawler_login(self) -> dict:
        return self.get("/api/crawler-auth/login", timeout=8)

    def start_crawler_login(self, platform: str) -> dict:
        return self.post("/api/crawler-auth/login", body={"platform": platform}, timeout=20)

    def cancel_crawler_login(self) -> dict:
        return self.post("/api/crawler-auth/login/cancel", body={}, timeout=10)

    def classify_status(self) -> dict:
        return self.get("/api/classify/status", timeout=10)

    def classify_run(self, mode: str = "unclassified", *, ids: list[str] | None = None,
                     limit: int | None = None, dry_run: bool = False,
                     timeout: float = 30.0) -> dict:
        """启动 DSH 自动分类任务。仅在用户明确点击后调用；默认处理 main_tag=未分类。"""
        body: dict[str, Any] = {"mode": str(mode or "unclassified")}
        if ids is not None:
            body["ids"] = [str(x) for x in ids]
        if limit is not None:
            body["limit"] = int(limit)
        # dry_run 默认不传 False，保持请求体与后端默认语义一致；只显式传 True。
        if dry_run:
            body["dry_run"] = True
        return self.post("/api/classify/run", body=body, timeout=timeout)

    def classify_cancel(self) -> dict:
        return self.post("/api/classify/cancel", body={}, timeout=15)

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass


__all__ = ["ApiClient", "ApiError", "DEFAULT_BASE_URL"]
