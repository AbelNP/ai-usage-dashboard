from . import deepseek_provider, poe_provider, typesafe_provider

# 「API 額度」分頁上的服務（順序即卡片順序）
PROVIDERS = {
    "deepseek": deepseek_provider,
    "typesafe": typesafe_provider,
    "poe": poe_provider,
}
