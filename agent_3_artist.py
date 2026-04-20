import base64
import os
import re
from datetime import datetime

PROMPT_FILE = os.path.join(os.path.dirname(__file__), "agent_3_image_prompt.md")


def _load_image_prompt_template() -> str:
    if not os.path.exists(PROMPT_FILE):
        return ""

    try:
        with open(PROMPT_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError as exc:
        print(f"⚠️ 读取 Agent3 提示词文件失败: {exc}")
        return ""


def _create_gemini_client():
    try:
        from google import genai
    except ImportError:
        print("❌ 未安装 google-genai，请先执行: pip install google-genai")
        return None

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("❌ 未找到 GEMINI_API_KEY，请在 .env 中配置后重试。")
        return None

    return genai.Client(
        api_key=api_key,
        http_options={
            "api_version": "v1beta",
            "base_url": "https://api.ofox.ai/gemini",
        },
    )


def _extract_image_bytes(response) -> bytes:
    candidates = getattr(response, "candidates", None)
    if not candidates and isinstance(response, dict):
        candidates = response.get("candidates")

    if not candidates:
        return b""

    for candidate in candidates:
        content = getattr(candidate, "content", None)
        if content is None and isinstance(candidate, dict):
            content = candidate.get("content")
        if content is None:
            continue

        parts = getattr(content, "parts", None)
        if parts is None and isinstance(content, dict):
            parts = content.get("parts")
        if not parts:
            continue

        for part in parts:
            inline_data = getattr(part, "inline_data", None)
            if inline_data is None and isinstance(part, dict):
                inline_data = part.get("inline_data")
            if not inline_data:
                continue

            data = getattr(inline_data, "data", None)
            if data is None and isinstance(inline_data, dict):
                data = inline_data.get("data")
            if not data:
                continue

            if isinstance(data, bytes):
                return data

            if isinstance(data, str):
                try:
                    return base64.b64decode(data)
                except Exception:
                    continue

    return b""


def _layout_description(panel_count: int) -> str:
    if panel_count == 1:
        return "a single square panel"
    if panel_count == 2:
        return "a 1x2 horizontal strip with two clear square grids"
    if panel_count == 3:
        return "a 1x3 vertical strip with three clear square grids"
    if panel_count == 4:
        return "a 2x2 grid with four clear square grids"
    if panel_count == 5:
        return "a 2x3 grid with five active square grids"
    if panel_count == 6:
        return "a 2x3 grid with six clear square grids"

    cols = 3
    rows = (panel_count + cols - 1) // cols
    return f"a {rows}x{cols} grid with {panel_count} active square grids"


def _panel_position_label(order_index: int, panel_count: int) -> str:
    if panel_count == 1:
        return "center"
    if panel_count == 2:
        labels = ["left", "right"]
        return labels[order_index - 1]
    if panel_count == 3:
        labels = ["top", "middle", "bottom"]
        return labels[order_index - 1]
    if panel_count == 4:
        labels = ["top left", "top right", "bottom left", "bottom right"]
        return labels[order_index - 1]
    if panel_count == 5:
        labels = ["top left", "top center", "top right", "bottom left", "bottom center"]
        return labels[order_index - 1]
    if panel_count == 6:
        labels = ["top left", "top center", "top right", "bottom left", "bottom center", "bottom right"]
        return labels[order_index - 1]
    return f"position {order_index}"


def _split_dialogue_lines(dialogue: str) -> list[tuple[str, str]]:
    if not dialogue:
        return []

    normalized = dialogue.replace("／", "/").replace("\n", " / ")
    parts = [p.strip() for p in re.split(r"\s*/\s*|\s*\|\s*", normalized) if p.strip()]

    parsed: list[tuple[str, str]] = []
    for part in parts:
        speaker = ""
        text = part.strip().strip("\"'").strip("“”")

        for sep in ("：", ":"):
            if sep in text:
                left, right = text.split(sep, 1)
                if left.strip() and right.strip():
                    speaker = left.strip().strip("\"'").strip("“”")
                    text = right.strip().strip("\"'").strip("“”")
                break

        if text:
            parsed.append((speaker, text))

    return parsed


def _build_mega_prompt(script_items: list[dict]) -> str:
    parsed_panels = []

    for item in script_items:
        if not isinstance(item, dict):
            continue

        prompt = str(item.get("image_prompt", "")).strip()
        dialogue = str(item.get("dialogue", "")).strip()
        panel = item.get("panel")

        if not prompt:
            continue

        try:
            panel_num = int(panel)
        except (TypeError, ValueError):
            continue

        parsed_panels.append((panel_num, prompt, dialogue))

    if not parsed_panels:
        return ""

    parsed_panels.sort(key=lambda x: x[0])
    panel_count = len(parsed_panels)
    layout_desc = _layout_description(panel_count)

    # 🌟【新增核心逻辑】：根据分镜数量自动决定画幅比例
    if panel_count >= 5:
        aspect_ratio_cue = "9:16 (tall vertical strip canvas)"
    else:
        aspect_ratio_cue = "2:3 (standard comic page canvas)"

    panel_sentences = []
    for idx, (panel_num, prompt, dialogue) in enumerate(parsed_panels, start=1):
        pos = _panel_position_label(idx, panel_count)
        dialogue_lines = _split_dialogue_lines(dialogue)
        if dialogue_lines:
            line_items = []
            for line_idx, (speaker, text) in enumerate(dialogue_lines, start=1):
                if speaker:
                    line_items.append(f"{line_idx}) speaker={speaker}; bubble_text={text}")
                else:
                    line_items.append(f"{line_idx}) bubble_text={text}")

            lines_text = " | ".join(line_items)
            panel_sentences.append(
                f"Panel {panel_num} ({pos}): {prompt}. "
                f"Dialogue rendering instruction: create {len(dialogue_lines)} separate speech bubble(s), one bubble per line, and DO NOT merge them into one bubble. "
                "Never include speaker labels (such as 小八:, 吉伊:, Usagi:) inside bubble text; render only bubble_text. "
                f"Lines: {lines_text}"
            )
        else:
            panel_sentences.append(f"Panel {panel_num} ({pos}): {prompt}")

    panels_text = "\n".join(panel_sentences)

    # 将比例强制写入最终的提示词头部
    return (
        f"A single image containing a complete {panel_count}-panel comic strip.\n"
        f"Required Canvas Aspect Ratio: {aspect_ratio_cue}\n"
        f"Layout Arrangement: {layout_desc}.\n\n"
        f"{panels_text}\n\n"
        "Overall style: Chiikawa anime style, simple lines, muted watercolor colors. "
        "Make sure to include the exact text inside speech bubbles as instructed. "
        "When multiple dialogue lines exist in one panel, render multiple bubbles and keep each line independent. "
        "Hard negative constraints: no watermark, no logo, no platform branding, no app name, no signature, no subtitle strip, no UI overlay, "
        "and especially no 'bilibili' text in any corner. "
        "Only dialogue bubble_text may appear as text in the image."
    )


def _build_unique_output_path(output_dir: str) -> str:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_name = f"final_mega_comic_{timestamp}"
    candidate = os.path.join(output_dir, f"{base_name}.png")

    index = 1
    while os.path.exists(candidate):
        candidate = os.path.join(output_dir, f"{base_name}_{index}.png")
        index += 1

    return candidate


def generate_comic_images(comic_data: dict) -> None:
    if not isinstance(comic_data, dict):
        print("❌ comic_data 必须是字典。")
        return

    if "script" not in comic_data or not isinstance(comic_data["script"], list) or not comic_data["script"]:
        print("❌ comic_data['script'] 必须是非空列表。")
        return

    client = _create_gemini_client()
    if client is None:
        return

    model_name = os.getenv("GEMINI_IMAGE_MODEL", "google/gemini-3-pro-image-preview")

    output_dir = os.path.join(os.getcwd(), "comic_output")
    os.makedirs(output_dir, exist_ok=True)

    mega_prompt = _build_mega_prompt(comic_data["script"])
    if not mega_prompt:
        print("❌ 未能从 script 中提取有效的 image_prompt/panel 数据。")
        return

    prompt_template = _load_image_prompt_template()
    final_prompt = (
        f"{prompt_template}\n\nStoryboard Input:\n{mega_prompt}"
        if prompt_template
        else mega_prompt
    )

    try:
        image_resp = client.models.generate_content(
            model=model_name,
            contents=final_prompt,
        )
        image_bytes = _extract_image_bytes(image_resp)
        if not image_bytes:
            raise ValueError("Gemini 图片返回为空，请检查网关或模型可用性")

        save_path = _build_unique_output_path(output_dir)
        with open(save_path, "wb") as f:
            f.write(image_bytes)

        latest_path = os.path.join(output_dir, "final_mega_comic_latest.png")
        with open(latest_path, "wb") as f:
            f.write(image_bytes)

        print(f"✅ 整张无声漫画已保存: {save_path}")
        print(f"🆕 最新预览文件已更新: {latest_path}")
    except Exception as exc:
        print(f"❌ 整图生成或下载失败: {exc}")


def generate_images_from_script(script_json: dict) -> None:
    if not isinstance(script_json, dict):
        print("❌ script_json 必须是字典。")
        return

    if "script" in script_json:
        generate_comic_images(script_json)
        return

    candidates = [
        comic_data
        for comic_data in script_json.values()
        if isinstance(comic_data, dict) and isinstance(comic_data.get("script"), list)
    ]

    if not candidates:
        print("❌ script_json 中未找到可用的 script 列表。")
        return

    if len(candidates) > 1:
        print("⚠️ 检测到多个漫画脚本，本次仅处理第一个以保持单次画图请求。")

    generate_comic_images(candidates[0])


if __name__ == "__main__":
    mock_data = {
        "interpretation": "爱意味着接纳一个人的四季。",
        "script": [
            {
                "panel": 1,
                "image_prompt": "A young woman watches a man smiling under warm summer sunlight in a park. Aesthetic indie comic style, muted watercolor colors, moody lighting, emotional atmosphere, subtle character design, no text in image.",
            },
            {
                "panel": 2,
                "image_prompt": "The same couple walks through autumn leaves, wind lifting their coats as they stay close. Aesthetic indie comic style, muted watercolor colors, moody lighting, emotional atmosphere, subtle character design, no text in image.",
            },
        ],
    }
    generate_comic_images(mock_data)
