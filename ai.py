import logging
import os
import time

from openai import OpenAI

logger = logging.getLogger("telegram-content-bot.ai")


class AIServiceError(RuntimeError):
    """خطای مربوط به سرویس هوش مصنوعی."""


class AIService:
    def __init__(
        self,
        key: str = "",
        text_model: str = "",
        base_url: str = "https://integrate.api.nvidia.com/v1",
    ):
        self.key = ""
        self.text_model = ""
        self.base_url = ""
        self.client = None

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
        """تغییر سرویس و مدل بدون ساخت مجدد ربات."""

        # اگر کلید از پنل ارسال نشده باشد، متغیر محیطی خوانده می‌شود.
        key = (key or os.getenv("NVIDIA_API_KEY", "")).strip()
        base_url = (base_url or "https://integrate.api.nvidia.com/v1").strip().rstrip("/")
        text_model = (text_model or "z-ai/glm-5.3-flash").strip()

        # OpenAI SDK خودش /chat/completions را به base_url اضافه می‌کند.
        # بنابراین اگر در تنظیمات قدیمی این مسیر آمده باشد، حذفش می‌کنیم.
        suffix = "/chat/completions"
        while base_url.endswith(suffix):
            base_url = base_url[:-len(suffix)].rstrip("/")

        if not base_url:
            raise AIServiceError("آدرس AI_BASE_URL خالی است.")

        # اجازه می‌دهیم ربات بدون کلید هم بالا بیاید تا ادمین
        # بتواند از داخل پنل کلید را تنظیم کند.
        client_key = key or "not-configured"

        try:
            client = OpenAI(
                api_key=client_key,
                base_url=base_url,
                timeout=60.0,
                max_retries=0,
            )
        except Exception as exc:
            raise AIServiceError(
                f"ساخت کلاینت API ناموفق بود: {exc}"
            ) from exc

        
        self.key = key
        self.base_url = base_url
        self.client = client

        # شناسه مدل NVIDIA به‌صورت پیش‌فرض تنظیم می‌شود؛ نیازی به
        # فراخوانی endpoint فهرست مدل‌ها نیست.
        self.text_model = text_model or "z-ai/glm-5.3-flash"


        logger.info(
            "AI configured | base_url=%s | model=%s",
            self.base_url,
            self.text_model or "not-selected",
        )

    def _discover_model(self) -> str:
        """تلاش برای شناسایی خودکار مدل از endpoint مدل‌ها."""

        if not self.key:
            raise AIServiceError("کلید API تنظیم نشده است.")

        try:
            response = self.client.models.list()

            model_ids = [
                str(item.id)
                for item in response.data
                if getattr(item, "id", None)
            ]

            if "generativelanguage.googleapis.com" in self.base_url:
                model_ids = [
                    item for item in model_ids
                    if "gemini" in item.lower()
                ]

            excluded = (
                "embedding",
                "embed",
                "image",
                "tts",
                "speech",
                "audio",
            )

            model_ids = [
                item for item in model_ids
                if not any(x in item.lower() for x in excluded)
            ]

            if not model_ids:
                raise RuntimeError(
                    "فهرست مدل متنی خالی است."
                )

            flash = [
                item for item in model_ids
                if "flash" in item.lower()
            ]

            selected = flash[0] if flash else model_ids[0]

            logger.info(
                "Automatically detected model: %s",
                selected,
            )

            return selected

        except Exception as exc:
            raise AIServiceError(
                "تشخیص خودکار مدل ناموفق بود. "
                "شناسه مدل را در پنل ادمین به‌صورت دستی وارد کن. "
                f"جزئیات: {exc}"
            ) from exc

    def _extract_text(self, response) -> str:
        if response is None:
            return ""

        choices = getattr(response, "choices", None)
        if not choices:
            return ""

        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)

        if isinstance(content, str):
            return content.strip()

        if isinstance(content, list):
            parts = []

            for item in content:
                if isinstance(item, dict):
                    value = item.get("text")
                else:
                    value = getattr(item, "text", None)

                if value:
                    parts.append(str(value).strip())

            return "\n".join(parts).strip()

        return ""

    def _call(
        self,
        prompt: str,
        temperature: float = 0.8,
        max_output_tokens: int = 2048,
        retries: int = 3,
    ) -> str:
        if not self.key:
            raise AIServiceError(
                "کلید API تنظیم نشده است. از پنل ادمین آن را وارد کن."
            )

        if not self.text_model:
            raise AIServiceError(
                "مدل هوش مصنوعی مشخص نشده است."
            )

        if not prompt or not prompt.strip():
            raise AIServiceError("Prompt خالی است.")

        last_error = None
        retries = max(1, retries)

        for attempt in range(1, retries + 1):
            try:
                logger.info(
                    "AI request | model=%s | attempt=%s/%s",
                    self.text_model,
                    attempt,
                    retries,
                )

                response = self.client.chat.completions.create(
                    model=self.text_model,
                    messages=[
                        {
                            "role": "user",
                            "content": prompt,
                        }
                    ],
                    temperature=temperature,
                    max_tokens=max_output_tokens,
                )

                result = self._extract_text(response)

                if result:
                    return result

                last_error = RuntimeError(
                    "API پاسخ متنی خالی برگرداند."
                )

            except Exception as exc:
                last_error = exc
                error_text = str(exc).lower()

                logger.exception(
                    "AI request failed | model=%s | attempt=%s/%s",
                    self.text_model,
                    attempt,
                    retries,
                )

                retryable = any(
                    marker in error_text
                    for marker in (
                        "429",
                        "500",
                        "502",
                        "503",
                        "504",
                        "timeout",
                        "timed out",
                        "connection",
                        "rate limit",
                    )
                )

                if not retryable:
                    break

            if attempt < retries:
                time.sleep(2 ** (attempt - 1))

        raise AIServiceError(
            "درخواست به سرویس هوش مصنوعی ناموفق بود. "
            f"مدل: {self.text_model} | "
            f"آدرس: {self.base_url} | "
            f"جزئیات: {last_error}"
        ) from last_error

    def test_connection(self):
        result = self._call(
            "Reply with exactly one short word: OK",
            temperature=0,
            max_output_tokens=20,
            retries=2,
        )

        if not result:
            raise AIServiceError("پاسخ API خالی است.")

        return result

    def generate_text(
        self,
        topic: str,
        previous_text: str | None = None,
        research: str | None = None,
        style_instruction: str | None = None,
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
            parts.extend(["", f"دستور سبک:\n{style_instruction.strip()}"])

        if research:
            parts.extend(["", f"اطلاعات تحقیقاتی:\n{research.strip()}"])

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
        topic: str,
        old_text: str,
        instruction: str | None = None,
        previous_text: str | None = None,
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
            parts.extend(["", f"دستور کاربر:\n{instruction}"])

        if previous_text:
            parts.extend(["", f"پست قبلی:\n{previous_text}"])

        parts.append("\nفقط نسخه نهایی را خروجی بده.")

        return self._call(
            "\n".join(parts),
            temperature=0.85,
            max_output_tokens=2048,
        )

    def edit_text(
        self,
        topic: str,
        old_text: str,
        instruction: str,
    ):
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

    def extract_topics(
        self,
        topic: str,
        text: str,
        count: int = 6,
    ):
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
            cleaned = line.strip().lstrip("-•*0123456789. )(").strip()
            if cleaned and cleaned not in topics:
                topics.append(cleaned)

        return topics[:count]

    def create_image_prompt(self, topic: str, text: str):
        prompt = (
            "برای تولید تصویر حرفه‌ای مرتبط با متن زیر یک prompt انگلیسی بنویس.\n\n"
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

    def research_summary(
        self,
        topic: str,
        sources: list[str] | None = None,
    ):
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
        
