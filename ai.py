
import json
import logging
import os
import time

import requests

logger = logging.getLogger("telegram-content-bot.ai")

DEFAULT_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODEL = "z-ai/glm-5.3-flash"


class AIServiceError(RuntimeError):
    """خطای مربوط به سرویس هوش مصنوعی."""


class AIService:
    def __init__(
        self,
        key: str = "",
        text_model: str = "",
        base_url: str = DEFAULT_BASE_URL,
    ):
        self.key = ""
        self.text_model = ""
        self.base_url = ""
        self.reconfigure(
            key=key,
            text_model=text_model,
            base_url=base_url,
        )

    def reconfigure(
        self,
        key: str,
        text_model: str = "",
        base_url: str = "",
    ):
        key = (
            key
            or os.getenv("NVIDIA_API_KEY", "")
            or os.getenv("AI_API_KEY", "")
        ).strip()

        base_url = (
            base_url
            or os.getenv("AI_BASE_URL", "")
            or DEFAULT_BASE_URL
        ).strip().rstrip("/")

        while base_url.endswith("/chat/completions"):
            base_url = base_url[:-len("/chat/completions")].rstrip("/")

        text_model = (
            text_model
            or os.getenv("AI_MODEL", "")
            or DEFAULT_MODEL
        ).strip()

        if not base_url.startswith(("https://", "http://")):
            raise AIServiceError("آدرس AI_BASE_URL معتبر نیست.")

        if not text_model:
            raise AIServiceError("شناسه مدل مشخص نشده است.")

        self.key = key
        self.base_url = base_url
        self.text_model = text_model

        logger.info(
            "AI configured | base_url=%s | model=%s | key_configured=%s",
            self.base_url,
            self.text_model,
            bool(self.key),
        )

    @property
    def endpoint(self):
        return f"{self.base_url}/chat/completions"

    def _headers(self):
        if not self.key:
            raise AIServiceError(
                "کلید NVIDIA_API_KEY تنظیم نشده است."
            )

        return {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

    def _stream_request(
        self,
        messages,
        temperature,
        max_output_tokens,
    ):
        payload = {
            "model": self.text_model,
            "max_tokens": max_output_tokens,
            "stream": True,
            "temperature": temperature,
            "top_p": 0.7,
            "frequency_penalty": 0,
            "presence_penalty": 0,
            "seed": 42,
            "messages": messages,
        }

        try:
            with requests.post(
                self.endpoint,
                headers=self._headers(),
                json=payload,
                stream=True,
                timeout=(15, 180),
            ) as response:

                if not response.ok:
                    raise AIServiceError(
                        f"NVIDIA HTTP {response.status_code}: "
                        f"{response.text[:3000]}"
                    )

                chunks = []

                for raw_line in response.iter_lines():
                    if not raw_line:
                        continue

                    if isinstance(raw_line, bytes):
                        line = raw_line.decode(
                            "utf-8",
                            errors="replace",
                        ).strip()
                    else:
                        line = str(raw_line).strip()

                    if not line or line.startswith(":"):
                        continue

                    if line.startswith("data:"):
                        data = line[5:].strip()
                    else:
                        data = line

                    if data == "[DONE]":
                        break

                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        logger.warning(
                            "Invalid JSON in NVIDIA stream."
                        )
                        continue

                    if event.get("error"):
                        raise AIServiceError(
                            f"NVIDIA stream error: {event['error']}"
                        )

                    choices = event.get("choices") or []

                    if not choices:
                        continue

                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")

                    if isinstance(content, str):
                        chunks.append(content)

                result = "".join(chunks).strip()

                if not result:
                    raise AIServiceError(
                        "NVIDIA پاسخ متنی خالی برگرداند."
                    )

                return result

        except AIServiceError:
            raise

        except requests.RequestException as exc:
            raise AIServiceError(
                f"ارتباط با NVIDIA ناموفق بود: {exc}"
            ) from exc

    def _call(
        self,
        prompt,
        temperature=0.8,
        max_output_tokens=2048,
        retries=3,
    ):
        if not self.key:
            raise AIServiceError(
                "کلید NVIDIA_API_KEY تنظیم نشده است."
            )

        if not self.text_model:
            raise AIServiceError(
                "مدل هوش مصنوعی مشخص نشده است."
            )

        if not prompt or not prompt.strip():
            raise AIServiceError("Prompt خالی است.")

        messages = [
            {
                "role": "system",
                "content": "You are a helpful assistant.",
            },
            {
                "role": "user",
                "content": prompt,
            },
        ]

        retries = max(1, retries)
        last_error = None

        for attempt in range(1, retries + 1):
            try:
                logger.info(
                    "NVIDIA request | model=%s | attempt=%s/%s",
                    self.text_model,
                    attempt,
                    retries,
                )

                return self._stream_request(
                    messages=messages,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                )

            except Exception as exc:
                last_error = exc

                logger.exception(
                    "NVIDIA request failed | model=%s | attempt=%s/%s",
                    self.text_model,
                    attempt,
                    retries,
                )

                error_text = str(exc).lower()

                retryable = any(
                    marker in error_text
                    for marker in (
                        "http 429",
                        "http 500",
                        "http 502",
                        "http 503",
                        "http 504",
                        "timeout",
                        "timed out",
                        "connection",
                        "temporarily unavailable",
                    )
                )

                if not retryable:
                    break

                if attempt < retries:
                    time.sleep(2 ** (attempt - 1))

        raise AIServiceError(
            "درخواست NVIDIA ناموفق بود. "
            f"مدل: {self.text_model} | "
            f"آدرس: {self.endpoint} | "
            f"جزئیات: {last_error}"
        ) from last_error

    def test_connection(self):
        result = self._call(
            "Reply with exactly one short word: OK",
            temperature=0,
            max_output_tokens=20,
            retries=1,
        )

        if not result:
            raise AIServiceError("پاسخ API خالی است.")

        return result

    def generate_text(
        self,
        topic,
        previous_text=None,
        research=None,
        style_instruction=None,
    ):
        if not topic or not topic.strip():
            raise AIServiceError("موضوع محتوا خالی است.")

        parts = [
            "تو یک نویسنده حرفه‌ای فارسی برای کانال تلگرام هستی.",
            "برای موضوع زیر یک پست باکیفیت و طبیعی تولید کن.",
            "",
            f"موضوع:\n{topic.strip()}",
        ]

        if style_instruction:
            parts.extend([
                "",
                f"دستور سبک:\n{style_instruction.strip()}",
            ])

        if research:
            parts.extend([
                "",
                f"اطلاعات تحقیقاتی:\n{research.strip()}",
            ])

        if previous_text:
            parts.extend([
                "",
                "پست قبلی برای جلوگیری از تکرار:",
                previous_text.strip(),
            ])

        parts.extend([
            "",
            "قوانین:",
            "- فارسی روان و طبیعی بنویس.",
            "- از تکرار و کلیشه پرهیز کن.",
            "- اطلاعات و آمار جعلی نساز.",
            "- متن برای انتشار مستقیم در تلگرام مناسب باشد.",
            "- از هشتگ زیاد استفاده نکن.",
            "",
            "فقط متن نهایی را خروجی بده.",
        ])

        return self._call(
            "\n".join(parts),
            temperature=0.8,
            max_output_tokens=2048,
        )

    def regenerate(
        self,
        topic,
        old_text,
        instruction=None,
        previous_text=None,
    ):
        if not old_text:
            raise AIServiceError("متن قبلی وجود ندارد.")

        parts = [
            "متن زیر را به فارسی و با کیفیت بالاتر بازنویسی کن.",
            f"موضوع: {topic}",
            "",
            "متن قبلی:",
            old_text,
        ]

        if instruction:
            parts.extend([
                "",
                f"دستور کاربر:\n{instruction}",
            ])

        if previous_text:
            parts.extend([
                "",
                f"پست قبلی:\n{previous_text}",
            ])

        parts.append("\nفقط نسخه نهایی را خروجی بده.")

        return self._call(
            "\n".join(parts),
            temperature=0.85,
            max_output_tokens=2048,
        )

    def edit_text(self, topic, old_text, instruction):
        if not old_text:
            raise AIServiceError("متن فعلی وجود ندارد.")

        if not instruction:
            raise AIServiceError("دستور ویرایش خالی است.")

        prompt = (
            "تو ویراستار حرفه‌ای محتوای فارسی هستی.\n\n"
            f"موضوع:\n{topic}\n\n"
            f"متن فعلی:\n{old_text}\n\n"
            f"دستور ویرایش:\n{instruction}\n\n"
            "معنی اصلی را حفظ کن مگر کاربر خلاف آن را خواسته باشد. "
            "فقط متن نهایی ویرایش‌شده را خروجی بده."
        )

        return self._call(
            prompt,
            temperature=0.7,
            max_output_tokens=2048,
        )

    def extract_topics(self, topic, text, count=6):
        if not text:
            return []

        prompt = (
            "از متن فارسی زیر موضوعات فرعی مستقل استخراج کن.\n\n"
            f"موضوع اصلی:\n{topic}\n\n"
            f"متن:\n{text}\n\n"
            f"تعداد: {count}\n\n"
            "هر موضوع در یک خط باشد. شماره‌گذاری نکن. "
            "موضوع تکراری نساز. فقط فهرست موضوعات را بده."
        )

        result = self._call(
            prompt,
            temperature=0.7,
            max_output_tokens=800,
        )

        topics = []

        for line in result.splitlines():
            cleaned = line.strip().lstrip(
                "-•*0123456789. )("
            ).strip()

            if cleaned and cleaned not in topics:
                topics.append(cleaned)

        return topics[:count]

    def create_image_prompt(self, topic, text):
        prompt = (
            "برای تولید تصویر حرفه‌ای مرتبط با متن زیر "
            "یک prompt انگلیسی بنویس.\n\n"
            f"موضوع:\n{topic}\n\n"
            f"محتوا:\n{text}\n\n"
            "تصویر مدرن، حرفه‌ای و مینیمال باشد. "
            "هیچ نوشته‌ای داخل تصویر نباشد. فقط prompt انگلیسی را بده."
        )

        return self._call(
            prompt,
            temperature=0.8,
            max_output_tokens=500,
        )

    def research_summary(self, topic, sources=None):
        source_text = "\n\n".join(sources) if sources else ""

        prompt = (
            "تو دستیار تحقیقاتی تولید محتوای فارسی هستی.\n\n"
            f"موضوع:\n{topic}\n\n"
            f"منابع موجود:\n{source_text or 'منبعی ارائه نشده است.'}\n\n"
            "خلاصه‌ای دقیق و کاربردی تهیه کن. "
            "اگر اطلاعات کافی نیست صریح بگو و منبع جعلی نساز."
        )

        return self._call(
            prompt,
            temperature=0.4,
            max_output_tokens=1500,
        )
