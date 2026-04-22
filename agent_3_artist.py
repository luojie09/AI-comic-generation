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

    panel_sentences = []
    for panel_num, prompt, dialogue in parsed_panels:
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
                f"Panel {panel_num}: {prompt}. "
                f"Dialogue rendering instruction: create {len(dialogue_lines)} separate speech bubble(s), one bubble per line, and DO NOT merge them into one bubble. "
                "Never include speaker labels (such as 小八:, 吉伊:, Usagi:) inside bubble text; render only bubble_text. "
                f"Lines: {lines_text}"
            )
        else:
            panel_sentences.append(f"Panel {panel_num}: {prompt}")

    panels_text = "\n".join(panel_sentences)

    return (
        f"Total panels: {panel_count}\n"
        f"{panels_text}"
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


def _merge_template_with_storyboard(prompt_template: str, mega_prompt: str) -> str:
    template = (prompt_template or "").strip()
    if not template:
        return mega_prompt

    # Prefer injecting storyboard right after the dedicated marker in template.
    marker_pattern = re.compile(r"(?im)^\s*#\s*Storyboard Input\s*$")
    match = marker_pattern.search(template)
    if match:
        insert_at = match.end()
        head = template[:insert_at]
        tail = template[insert_at:]
        return f"{head}\n{mega_prompt}{tail}"

    return f"{template}\n\nStoryboard Input:\n{mega_prompt}"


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
    final_prompt = _merge_template_with_storyboard(prompt_template, mega_prompt)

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
