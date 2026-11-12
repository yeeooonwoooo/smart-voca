#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-12 - 스마트보카 - 서버 시작 시 브라우저 열기 테스트 (Chrome 우선, 없으면 기본 브라우저)
# 파일 위치: tests/test_open_browser.py
# 실행 방법: 프로젝트 루트에서 `python -m unittest discover -s tests -v`

import unittest
from unittest import mock

import helpers  # noqa: F401  (src 경로 설정)
import web_app

URL = "http://127.0.0.1:5000"


class OpenBrowserTest(unittest.TestCase):
    def test_uses_chrome_when_found(self) -> None:
        with mock.patch.object(web_app, "find_chrome", return_value="C:/Chrome/chrome.exe"), \
                mock.patch.object(web_app.webbrowser, "BackgroundBrowser") as chrome_cls, \
                mock.patch.object(web_app.webbrowser, "open") as default_open:
            chrome_cls.return_value.open.return_value = True
            web_app.open_browser(URL)
        chrome_cls.assert_called_once_with("C:/Chrome/chrome.exe")
        chrome_cls.return_value.open.assert_called_once_with(URL)
        default_open.assert_not_called()

    def test_falls_back_when_chrome_missing(self) -> None:
        with mock.patch.object(web_app, "find_chrome", return_value=None), \
                mock.patch.object(web_app.webbrowser, "open") as default_open:
            web_app.open_browser(URL)
        default_open.assert_called_once_with(URL)

    def test_falls_back_when_chrome_fails(self) -> None:
        with mock.patch.object(web_app, "find_chrome", return_value="C:/Chrome/chrome.exe"), \
                mock.patch.object(web_app.webbrowser, "BackgroundBrowser") as chrome_cls, \
                mock.patch.object(web_app.webbrowser, "open") as default_open:
            chrome_cls.return_value.open.side_effect = OSError("실행 실패")
            web_app.open_browser(URL)
        default_open.assert_called_once_with(URL)


if __name__ == "__main__":
    unittest.main()
