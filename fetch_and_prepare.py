import subprocess
import sys

# تثبيت حزمة فقيه الرسمية تلقائياً إن لم تكن مثبتة
subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "faqieh"])

import faqieh

print("=== APIs inside faqieh ===")
for name in dir(faqieh):
    if "Api" in name:
        cls = getattr(faqieh, name)
        methods = [m for m in dir(cls) if not m.startswith("_") and not m.endswith("_with_http_info") and not m.endswith("_without_preload_content")]
        print(f"{name}: {methods}")
