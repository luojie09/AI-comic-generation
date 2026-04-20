import json
import os
import re

from dotenv import load_dotenv
from zhipuai import ZhipuAI

PROMPT_FILE = os.path.join(os.path.dirname(__file__), "quote_to_comic_prompt.md")

try:
    with open(PROMPT_FILE, "r", encoding="utf-8") as f:
        system_prompt = f.read()
except OSError as exc:
    print(f"Failed to load prompt file {PROMPT_FILE}: {exc}")
    system_prompt = ""


def get_glm_response(client: ZhipuAI, quote: str):
    return client.chat.completions.create(
        model="glm-4.7",
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": quote},
        ],
    )


def get_gemini_response(quote: str):
    try:
        from google import genai
    except ImportError:
        print("Error: google-genai is not installed. Please run: pip install google-genai")
        return None

    gemini_api_key = os.getenv("GEMINI_API_KEY")
    if not gemini_api_key:
        print("Error: Missing GEMINI_API_KEY in .env")
        return None

    model_name = os.getenv("GEMINI_MODEL", "google/gemini-3.1-pro-preview")
    client = genai.Client(
        api_key=gemini_api_key,
        http_options={
            "api_version": "v1beta",
            "base_url": "https://api.ofox.ai/gemini",
        },
    )

    gemini_input = (
        f"{system_prompt}\n\n"
        "请基于以上规则处理下面这句名言，并只输出一个合法 JSON 对象：\n"
        f"{quote}"
    )

    response = client.models.generate_content(
        model=model_name,
        contents=gemini_input,
    )

    return getattr(response, "text", None)


def _extract_first_json_object(text: str) -> str:
    start = text.find("{")
    if start == -1:
        return ""

    depth = 0
    in_string = False
    escaped = False

    for i in range(start, len(text)):
        ch = text[i]

        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]

    return ""


def _parse_model_json(content: str):
    cleaned = content.strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, re.IGNORECASE)
    if fence_match:
        fenced_json = fence_match.group(1).strip()
        try:
            return json.loads(fenced_json)
        except json.JSONDecodeError:
            pass

    inline_json = _extract_first_json_object(cleaned)
    if inline_json:
        return json.loads(inline_json)

    raise json.JSONDecodeError("No valid JSON object found in model output", cleaned, 0)


def generate_comic_script(quote: str):
    load_dotenv()
    provider = os.getenv("SCRIPTWRITER_PROVIDER", "zhipu").strip().lower()

    if not system_prompt.strip():
        print("Error: Prompt file is empty or failed to load.")
        return None

    client = None
    if provider == "zhipu":
        api_key = os.getenv("ZHIPU_API_KEY")
        if not api_key:
            print("Error: Missing ZHIPU_API_KEY in .env")
            return None
        client = ZhipuAI(api_key=api_key)
    elif provider != "gemini":
        print(f"Error: Unsupported SCRIPTWRITER_PROVIDER='{provider}'. Use 'zhipu' or 'gemini'.")
        return None

    max_retries = 3

    for attempt in range(1, max_retries + 1):
        try:
            if provider == "gemini":
                content = get_gemini_response(quote)
                if not content:
                    return None
            else:
                response = get_glm_response(client, quote)
                content = response.choices[0].message.content

            comic_json = _parse_model_json(content)
            print(json.dumps(comic_json, indent=2, ensure_ascii=False))
            return comic_json
        except json.JSONDecodeError:
            print("❌ JSON 解析失败，AI 返回的内容不是合法的 JSON。")
            if attempt < max_retries:
                print("JSON解析失败，正在重试...")
                continue
            print("JSON parsing failed after maximum retries.")
            print("Raw model output:")
            print(content)
            return None
        except Exception as exc:
            if attempt < max_retries:
                print(f"Model request failed (attempt {attempt}/{max_retries})，正在重试... Error: {exc}")
                continue
            print(f"Model request failed after maximum retries: {exc}")
            return None

    return None


if __name__ == "__main__":
    sample_quote = "关于森林探险的主题"
    generate_comic_script(sample_quote)
