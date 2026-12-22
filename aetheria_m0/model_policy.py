"""A-line language model policy. Offline embeddings are independent of the chat route."""

FLASH = "deepseek-flash"  # Official API ID for DeepSeek V4.1 Flash 1214.


def permitted(binding):
    return binding.get("model") == FLASH and all(binding.get(k, FLASH) == FLASH
                                                 for k in ("review_model", "evolution_model"))
