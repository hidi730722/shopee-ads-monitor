"""
全域伺服器狀態
儲存目前使用中的賣場 ID，在各個路由模組之間共享
"""

import json
import os

_SETTINGS_FILE = os.path.join(os.path.dirname(__file__), "settings.json")

# 目前使用中的賣場 ID（預設 1）
current_store_id: int = 1


def load_settings():
    """從 settings.json 讀取持久化設定"""
    global current_store_id
    if os.path.exists(_SETTINGS_FILE):
        try:
            with open(_SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                current_store_id = int(data.get("current_store_id", 1))
        except Exception:
            pass


def save_settings():
    """將目前設定寫入 settings.json"""
    try:
        with open(_SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump({"current_store_id": current_store_id}, f)
    except Exception:
        pass
