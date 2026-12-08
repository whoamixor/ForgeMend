import os, httpx, logging, asyncio
logger = logging.getLogger(__name__)

PROVIDERS = [
    {"name": "iFlow", "url": "https://api.iflow.ai/v1/chat/completions",
     "model": "qwen3-coder-plus", "key_env": "IFLOW_API_KEY"},
    {"name": "Qwen", "url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
     "model": "qwen3-coder-plus", "key_env": "QWEN_API_KEY"},
    {"name": "Kiro", "url": "https://api.kiro.dev/v1/chat/completions",
     "model": "claude-sonnet-4.5", "key_env": "KIRO_API_KEY"},
    {"name": "Groq", "url": "https://api.groq.com/openai/v1/chat/completions",
     "model": "llama-3.3-70b-versatile", "key_env": "GROQ_API_KEY"},
    {"name": "Gemini", "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
     "model": "gemini-2.5-flash", "key_env": "GEMINI_API_KEY"},
    {"name": "NVIDIA NIM", "url": "https://integrate.api.nvidia.com/v1/chat/completions",
     "model": "qwen/qwen2.5-coder-32b-instruct", "key_env": "NVIDIA_API_KEY"},
]

SYSTEM_PROMPT = """You are a senior full-stack developer. 
Write clean, production-ready, responsive code. 
Return ONLY the code block, no explanations."""

async def generate_code(prompt: str) -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}]

    for provider in PROVIDERS:
        api_key = os.getenv(provider["key_env"])
        if not api_key:
            continue
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    provider["url"],
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={"model": provider["model"], "messages": messages,
                          "temperature": 0.2, "max_tokens": 4096}
                )
                if resp.status_code == 429:
                    logger.warning(f"{provider['name']} rate-limited -> next")
                    continue
                resp.raise_for_status()
                code = resp.json()["choices"][0]["message"]["content"]
                for lang in ["html", "python", "javascript", "js", "css"]:
                    code = code.replace(f"```{lang}", "").replace("```", "")
                return code.strip()
        except Exception as e:
            logger.error(f"{provider['name']} failed: {e}")
            continue
    raise RuntimeError("All AI providers failed. Try again shortly.")
