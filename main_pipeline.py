import json

from agent_2_scriptwriter import generate_comic_script
from agent_3_artist import generate_comic_images


def main() -> None:
	print("✨ 请输入你的漫画主题或一句话描述。")
	try:
		user_quote = input("📝 请输入内容: ").strip()
	except EOFError:
		user_quote = ""

	if not user_quote:
		print("⚠️ 未检测到输入内容，使用默认主题：关于森林探险的主题")
		user_quote = "关于森林探险的主题"

	print(f"✅ 已接收输入：{user_quote}")

	print("🎬 正在调用 Agent2 生成漫画分镜脚本...")
	script_output = generate_comic_script(user_quote)
	if script_output is None:
		print("❌ Agent2 生成失败，流程结束。")
		return

	if isinstance(script_output, str):
		try:
			comic_data = json.loads(script_output)
		except json.JSONDecodeError as exc:
			print(f"❌ Agent2 返回的字符串不是合法 JSON：{exc}")
			return
	elif isinstance(script_output, dict):
		comic_data = script_output
	else:
		print("❌ Agent2 返回格式异常，流程结束。")
		return

	print("\n🎯 Agent2 生成结果：")
	print(json.dumps(comic_data, indent=2, ensure_ascii=False))

	print("\n🎨 正在调用 Agent3 生成漫画...")
	generate_comic_images(comic_data)

	print("🎉 流程完成，请在 comic_output 文件夹查看 final_mega_comic.png")


if __name__ == "__main__":
	main()
