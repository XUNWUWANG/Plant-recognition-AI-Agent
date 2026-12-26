"""知识库文本解析(从 rag._parse_kb 抽出,行为不变;CR-022)。"""

import os
import re

_ALIAS_LINE = re.compile(r"^别名(?:/学名)?[:：]\s*(.+)$")
_ALIAS_SPLIT = re.compile(r"[、,，;；/]+")
_PUNCT_TRIM = "。.;； \t\r\n"


def parse_aliases(section, text):
    aliases = []
    for line in text.splitlines():
        m = _ALIAS_LINE.match(line.strip())
        if m:
            raw = m.group(1).split("。", 1)[0]
            for part in _ALIAS_SPLIT.split(raw):
                part = part.strip(_PUNCT_TRIM)
                if part and part not in aliases:
                    aliases.append(part)
        elif section == "别名":
            for part in _ALIAS_SPLIT.split(line):
                part = part.strip(_PUNCT_TRIM)
                if part and part not in aliases:
                    aliases.append(part)
    return aliases


def split_sections(text, pattern):
    """按标题正则切分,返回 [(标题, 正文)];无标题返回空列表。"""
    parts = re.split(pattern, text, flags=re.M)
    out = []
    i = 1
    while i < len(parts) - 1:
        title = parts[i].strip()
        body = parts[i + 1]
        if title:
            out.append((title, body))
        i += 2
    return out


def parse_text(content, source="", min_len=20, seen_plants=None, seen_ids=None,
               plant_order=None):
    """解析一份知识库文本,返回 chunks 列表。

    seen_plants/seen_ids 可传入已有集合以保持与原 _parse_kb 一致的跨文件去重;
    重复小节按 `#2/#3` 编号;同名植物默认保留第一条。
    """
    seen_plants = set() if seen_plants is None else seen_plants
    seen_ids = set() if seen_ids is None else seen_ids
    chunks = []
    for plant, body in split_sections(content, r"^##\s+(.+)$"):
        plant = plant.strip()
        if plant in seen_plants:
            continue
        seen_plants.add(plant)
        if plant_order is not None:
            plant_order.append(plant)
        sections = split_sections(body, r"^###\s+(.+)$") or [("正文", body)]
        for section, text in sections:
            text = text.strip()
            if len(text) < min_len:
                continue
            section = section.strip() or "正文"
            cid = f"{plant}#{section}"
            n = 2
            while cid in seen_ids:
                cid = f"{plant}#{section}#{n}"
                n += 1
            seen_ids.add(cid)
            chunks.append({
                "id": cid, "plant": plant, "section": section, "text": text,
                "source": source, "aliases": parse_aliases(section, text),
            })
    return chunks


def parse_kb_dir(kb_dir, min_len=20):
    """解析目录下全部 *.txt(等价于原 rag._parse_kb)。"""
    chunks, seen_plants, seen_ids = [], set(), set()
    for fn in sorted(os.listdir(kb_dir)):
        if not fn.endswith(".txt"):
            continue
        with open(os.path.join(kb_dir, fn), encoding="utf-8") as f:
            content = f.read()
        chunks.extend(parse_text(content, source=fn, min_len=min_len,
                                 seen_plants=seen_plants, seen_ids=seen_ids))
    return chunks
