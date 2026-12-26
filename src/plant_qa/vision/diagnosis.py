"""病虫害图片辅助诊断(CR-019):复用多模态大模型,不训练模型、不承诺准确率。"""

from .. import config as cfg
from ..llm import get_client
from .api import _image_to_data_url, _parse_json

DIAGNOSIS_SYSTEM = (
    "你是植物病虫害辅助诊断助手,严格按要求的 JSON 格式输出,不要输出其他内容。"
)
DIAGNOSIS_DISCLAIMER = (
    "以下为辅助参考,不能替代专业诊断;建议结合实物与植保人员确认。"
)
_PROMPT = (
    "观察这张植物照片{extra},判断可能的病虫害。只输出 JSON,不要输出其他内容:"
    '{{"suspected": ["疑似病虫害1", "疑似病虫害2"], '
    '"advice": "简要处置与养护建议", "confidence": 0到1之间的小数}}。'
    "无法判断时 suspected 为空数组、confidence 填 0。"
)


def _fail(raw, error):
    return {"ok": False, "suspected": [], "advice": "", "confidence": None,
            "raw": raw, "error": error, "disclaimer": DIAGNOSIS_DISCLAIMER}


def diagnose_plant(img_path, symptom_text=None):
    """上传病叶/病株照片(可选症状文字),返回辅助诊断结果。

    返回 {ok, suspected, advice, confidence, raw, error, disclaimer}。
    任何异常都转为 ok=False,不向界面抛异常。
    """
    try:
        data_url = _image_to_data_url(img_path)
        extra = ""
        if symptom_text and str(symptom_text).strip():
            extra = f";用户补充症状:{str(symptom_text).strip()}"
        resp = get_client().chat.completions.create(
            model=cfg.MODEL,
            messages=[
                {"role": "system", "content": DIAGNOSIS_SYSTEM},
                {"role": "user", "content": [
                    {"type": "text", "text": _PROMPT.format(extra=extra)},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ]},
            ],
            temperature=0.2,
        )
        raw = resp.choices[0].message.content or ""
        obj = _parse_json(raw)
        if not isinstance(obj, dict) or "suspected" not in obj or "advice" not in obj:
            return _fail(raw, "模型返回无法解析为诊断 JSON")
        suspected = obj.get("suspected") or []
        if isinstance(suspected, str):
            suspected = [suspected]
        conf = obj.get("confidence")
        try:
            conf = float(conf) if conf is not None else None
        except (TypeError, ValueError):
            conf = None
        return {
            "ok": True,
            "suspected": [str(s) for s in suspected],
            "advice": str(obj.get("advice") or ""),
            "confidence": conf,
            "raw": raw,
            "error": None,
            "disclaimer": DIAGNOSIS_DISCLAIMER,
        }
    except Exception as e:  # noqa: BLE001
        return _fail("", str(e))
