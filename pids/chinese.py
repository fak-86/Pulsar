"""Local Traditional Chinese reading aids. English source text stays in the original field."""

import re
from functools import lru_cache

from opencc import OpenCC


@lru_cache(maxsize=1)
def converter():
    return OpenCC("s2twp")


def traditional(text: str) -> str:
    return converter().convert(text)


CJK = re.compile(r"[\u3400-\u9fff]")
ENGLISH_PROSE = re.compile(r"(?:\b[A-Za-z]+[ \t]+){7}[a-zA-Z]+")

# Ordered from specific to broad. Original terms stay searchable.
GLOSSARY = {
    "volleyball": "排球",
    "player tracking": "球員追蹤",
    "ball tracking": "球體追蹤",
    "multi-object tracking": "多目標追蹤",
    "dense": "密集場景",
    "occlusion": "遮擋",
    "re-identification": "重新辨識",
    "pose estimation": "姿態估計",
    "object detection": "物件偵測",
    "computer vision": "電腦視覺",
    "video understanding": "影片理解",
    "depth estimation": "深度估計",
    "vision-language-action": "視覺語言動作模型",
    "world model": "世界模型",
    "diagnostic": "診斷推理",
    "robotics": "機器人技術",
    "robot": "機器人",
    "humanoid": "人形機器人",
    "embodied": "具身智慧",
    "autonomous driving": "自動駕駛",
    "physical ai": "Physical AI",
    "multi-agent": "多代理協作",
    "agentic": "AI Agent",
    "agent": "AI Agent",
    "tool calling": "工具呼叫",
    "retrieval": "檢索",
    "evaluation": "評估",
    "reasoning": "推理",
    "learning": "機器學習",
    "vision": "視覺處理",
    "dataset": "資料集",
    "language model": "語言模型",
    "llm": "大型語言模型",
    "benchmark": "基準測試",
    "inference": "推論",
    "code review": "程式碼審查",
    "automation": "自動化",
    "translation": "翻譯",
    "memory": "記憶機制",
    "speech": "語音處理",
    "streaming": "串流處理",
    "compiler": "編譯器",
    "database": "資料庫",
    "model": "模型",
    "tracking": "追蹤技術",
    "open source": "開源軟體",
    "developer": "軟體開發",
    "testing": "測試",
    "deployment": "部署",
    "cli": "命令列工具",
}


def concepts(item):
    heading = item.get("title", "").casefold()
    body = " ".join([item.get("excerpt", ""), *item.get("tags", [])]).casefold()
    found = []
    for raw in (heading, body):
        for term, label in GLOSSARY.items():
            if term == "tracking" and any("追蹤" in earlier for earlier in found):
                continue
            if term == "vision" and "電腦視覺" in found:
                continue
            if term == "model" and any("模型" in earlier for earlier in found):
                continue
            if (
                term in raw
                and label not in found
                and re.search(r"(?<![a-z])" + re.escape(term) + r"s?(?![a-z])", raw)
            ):
                found.append(label)
                if len(found) == 3:
                    return found
    return found


def basic(item):
    kind = item.get("kind", "news")
    meta = item.get("meta") or {}
    tags = concepts(item)
    if meta.get("network") == "x":
        tags = item.get("topics") or tags
    subject = "、".join(tags)
    if kind == "paper":
        summary = f"論文涉及{subject}。" if subject else "已收錄論文摘要與原始連結。"
        summary += "實驗條件與成果仍須參閱原文。"
    elif kind == "repo":
        label = "此版本更新" if item.get("event_type") == "release" else "此專案"
        summary = label + (f"涉及{subject}。" if subject else "已收錄，可從原始連結查看說明。")
        if lang := meta.get("language"):
            summary += f"主要開發語言為 {lang}。"
        if license_id := meta.get("license"):
            summary += f"授權為 {license_id}。"
    elif kind == "discovery":
        network = "X " if meta.get("network") == "x" else "社群"
        summary = (
            f"{network}分享了"
            + (f"與{subject}相關的資訊。" if subject else "一則技術線索。")
            + "請開啟原始連結確認內容。"
        )
    else:
        summary = f"這則消息涉及{subject}。" if subject else "已收錄一則技術公告。"
        summary += "詳細變更與適用條件請參考原始來源。"
    return {
        "summary": summary,
        "basis": "依來源欄位整理，未生成中文摘要",
        "details": {},
        "display_title": "",
    }
